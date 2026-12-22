"""Project records: list them, and remove one (#481).

A record is the ``projects`` row with its sharing (``project_permissions``),
grids, simulations and file rows (``project_files``). Removing it leaves the
files on the server where they are, and keeps the history: the project's jobs
and workflows lose their link to it (``project_id``, and a job's
``simulation_id``, become NULL), as ``delete_user`` does to the rows of a
deleted account.

No id is given out twice (migration f088f3abfc03, #487), but a record can
change under its id (its folder moves). A removal is refused unless the id
still names the record that was chosen (its name, folder and creation time),
and what is kept in memory by project id is told to forget it
(``on_record_removed``).
"""

import logging
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import delete, func, or_, select, update

from shyfem_ui.models.project import Grid, Job, Project, ProjectFile, Simulation
from shyfem_ui.models.user import ProjectPermission, User
from shyfem_ui.models.workflow import Workflow, WorkflowStatus
from shyfem_ui.services.job_queue import JobStatus

logger = logging.getLogger(__name__)

# Not finished: a job or workflow in one of these still writes its project id
# back. The start-up reconcile (jobs N46, workflows L37) turns rows that a
# dead process left in them to FAILED, so a refusal on them clears by itself.
_JOBS_NOT_FINISHED = (JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RUNNING)
_WORKFLOWS_NOT_FINISHED = (WorkflowStatus.PENDING, WorkflowStatus.RUNNING)

_NO_WRITE = {"synchronize_session": False}  # no object of these rows is held


def _label(name: str | None, work_dir: str | None) -> str:
    parts = [repr(name)] if name is not None else []
    if work_dir is not None:
        parts.append(f"at {work_dir}")
    return " ".join(parts) or "the record that was chosen"


def _not_finished_message(name: str, n: int) -> str:
    many = n != 1
    return (
        f"Project {name!r} has {n} job{'s' if many else ''} or workflow{'s' if many else ''} "
        "not finished (pending, queued or running): stop "
        f"{'them' if many else 'it'} or wait for {'them' if many else 'it'} to end. "
        "The record was not removed."
    )


class ProjectRecordService:
    """List the project records and remove one, for the Admin page."""

    def __init__(self, session_factory=None):
        if session_factory is None:
            from shyfem_ui.db.base import get_session_factory

            session_factory = get_session_factory()
        self._session_factory = session_factory
        self._removed_listeners: list[Callable[[int], object]] = []
        self._busy_checks: list[Callable[[int], int]] = []

    def on_record_removed(self, callback: Callable[[int], object]) -> None:
        """Call ``callback(project_id)`` after each committed ``remove_record``.

        For what is kept in memory by project id (the job queue), which would
        otherwise go on naming a record that is gone. Not called for a refused or failed
        removal. A listener that raises is logged; the removal stands and the
        other listeners are still called. Listeners run on the thread that
        calls ``remove_record`` (the Admin page's effect, on the event loop).
        """
        self._removed_listeners.append(callback)

    def on_busy_check(self, check: Callable[[int], int]) -> None:
        """Ask ``check(project_id)`` how many jobs of the project are kept in
        memory not finished, before each removal; any refuses it. The rows in
        the database are checked as well, inside the removal's transaction."""
        self._busy_checks.append(check)

    def _tell_removed_listeners(self, project_id: int) -> None:
        for callback in list(self._removed_listeners):
            try:
                callback(project_id)
            except Exception:
                logger.exception("remove_record: a listener failed for project id %s", project_id)

    @staticmethod
    def _refuse_another_record(
        project,
        expected_name: str | None,
        expected_work_dir: str | None,
        expected_created_at: datetime | None,
    ) -> None:
        """Raise ValueError if ``project`` (a row or a record: id, name,
        work_dir, created_at) is not the record that was chosen."""
        if (expected_name is not None and project.name != expected_name) or (
            expected_work_dir is not None and project.work_dir != expected_work_dir
        ):
            raise ValueError(
                f"Project record id {project.id} is now {_label(project.name, project.work_dir)}, "
                f"not {_label(expected_name, expected_work_dir)}: the list of projects has "
                "changed. Reload the page and try again."
            )
        if expected_created_at is not None and project.created_at != expected_created_at:
            raise ValueError(
                f"Project record id {project.id} is now a newer record named "
                f"{project.name!r} (created {project.created_at:%Y-%m-%d %H:%M:%S}), not the "
                "one that was chosen: the list of projects has changed. Reload the page and "
                "try again."
            )

    @staticmethod
    def _of_project(project_id: int):
        """The jobs of the project: by its id, or by one of its simulations."""
        simulations = select(Simulation.id).where(Simulation.project_id == project_id)
        return or_(Job.project_id == project_id, Job.simulation_id.in_(simulations))

    def _not_finished(self, session, project_id: int) -> int:
        jobs = session.scalar(
            select(func.count())
            .select_from(Job)
            .where(self._of_project(project_id), Job.status.in_(_JOBS_NOT_FINISHED))
        )
        workflows = session.scalar(
            select(func.count())
            .select_from(Workflow)
            .where(
                Workflow.project_id == project_id,
                Workflow.status.in_(_WORKFLOWS_NOT_FINISHED),
            )
        )
        return jobs + workflows

    def list_records(self) -> list[dict]:
        """Every project record, by name: id, name, folder, owner's username
        (None if it has none), creation time."""
        session = self._session_factory()
        try:
            rows = session.execute(
                select(
                    Project.id, Project.name, Project.work_dir, Project.created_at, User.username
                )
                .outerjoin(User, User.id == Project.owner_id)
                .order_by(Project.name, Project.id)
            ).all()
        finally:
            session.close()
        return [
            {"id": i, "name": n, "work_dir": w, "created_at": c, "owner": o}
            for i, n, w, c, o in rows
        ]

    def describe_record(
        self,
        project_id: int,
        *,
        expected_name: str | None = None,
        expected_work_dir: str | None = None,
        expected_created_at: datetime | None = None,
    ) -> dict | None:
        """The record and what a removal would take and keep, or None if no
        record has this id. Raises ValueError if the id names another record
        than the one expected."""
        session = self._session_factory()
        try:
            project = session.get(Project, project_id)
            if project is None:
                return None
            self._refuse_another_record(
                project, expected_name, expected_work_dir, expected_created_at
            )

            def count(model, *where) -> int:
                return session.scalar(select(func.count()).select_from(model).where(*where))

            return {
                "id": project.id,
                "name": project.name,
                "work_dir": project.work_dir,
                "created_at": project.created_at,
                "shared": count(ProjectPermission, ProjectPermission.project_id == project_id),
                "grids": count(Grid, Grid.project_id == project_id),
                "simulations": count(Simulation, Simulation.project_id == project_id),
                "files": count(ProjectFile, ProjectFile.project_id == project_id),
                "jobs": count(Job, self._of_project(project_id)),
                "workflows": count(Workflow, Workflow.project_id == project_id),
                "not_finished": self._not_finished(session, project_id),
            }
        finally:
            session.close()

    def remove_record(
        self,
        project_id: int,
        *,
        expected_name: str,
        expected_work_dir: str,
        expected_created_at: datetime,
    ) -> dict | None:
        """Remove the record ``project_id``: its row, sharing, grids,
        simulations and file rows. Its jobs and workflows are kept without
        the project. Files on disk are not touched.

        Returns what was removed and kept, or None if no record has this id.
        Raises ValueError, changing nothing, if the id names another record
        than the one expected, or while a job or workflow of the project is
        not finished.
        """
        session = self._session_factory()
        try:
            project = session.get(Project, project_id)
            if project is None:
                return None
            self._refuse_another_record(
                project, expected_name, expected_work_dir, expected_created_at
            )
            name, work_dir = project.name, project.work_dir
            for check in list(self._busy_checks):
                try:
                    kept = check(project_id)
                except Exception:
                    logger.exception("remove_record: a busy check failed for project %s", name)
                    raise ValueError(
                        f"Could not tell whether a job of project {name!r} is still running. "
                        "The record was not removed."
                    ) from None
                if kept:
                    raise ValueError(_not_finished_message(name, kept))

            # The first write. SQLite begins the write transaction here, not
            # at the reads above, and lets no other writer in until the
            # commit: a job or workflow of the project saved before this
            # point is seen below, and none can be saved after it.
            shared = session.execute(
                delete(ProjectPermission)
                .where(ProjectPermission.project_id == project_id)
                .execution_options(**_NO_WRITE)
            ).rowcount
            # Read again, now that no other writer gets in: the record may
            # have changed, or gone, since the first read.
            now = session.execute(
                select(Project.id, Project.name, Project.work_dir, Project.created_at).where(
                    Project.id == project_id
                )
            ).one_or_none()
            if now is None:
                session.rollback()
                return None
            self._refuse_another_record(now, expected_name, expected_work_dir, expected_created_at)
            not_finished = self._not_finished(session, project_id)
            if not_finished:
                raise ValueError(_not_finished_message(name, not_finished))

            jobs = session.execute(
                update(Job)
                .where(self._of_project(project_id))
                .values(project_id=None, simulation_id=None)
                .execution_options(**_NO_WRITE)
            ).rowcount
            workflows = session.execute(
                update(Workflow)
                .where(Workflow.project_id == project_id)
                .values(project_id=None)
                .execution_options(**_NO_WRITE)
            ).rowcount
            # A simulation of another project may use one of its grids.
            session.execute(
                update(Simulation)
                .where(
                    Simulation.project_id != project_id,
                    Simulation.grid_id.in_(select(Grid.id).where(Grid.project_id == project_id)),
                )
                .values(grid_id=None)
                .execution_options(**_NO_WRITE)
            )
            files = session.execute(
                delete(ProjectFile)
                .where(ProjectFile.project_id == project_id)
                .execution_options(**_NO_WRITE)
            ).rowcount
            simulations = session.execute(
                delete(Simulation)
                .where(Simulation.project_id == project_id)
                .execution_options(**_NO_WRITE)
            ).rowcount
            grids = session.execute(
                delete(Grid).where(Grid.project_id == project_id).execution_options(**_NO_WRITE)
            ).rowcount
            session.execute(
                delete(Project).where(Project.id == project_id).execution_options(**_NO_WRITE)
            )
            session.commit()
        except ValueError:
            session.rollback()  # a refusal, shown to the administrator; not a fault
            raise
        except Exception:
            session.rollback()
            logger.exception("Database error removing project record %s", project_id)
            raise
        finally:
            session.close()

        logger.info(
            "Removed project record %s (%r at %s): %d shared, %d grids, %d simulations, "
            "%d file rows; %d jobs and %d workflows kept without it",
            project_id,
            name,
            work_dir,
            shared,
            grids,
            simulations,
            files,
            jobs,
            workflows,
        )
        self._tell_removed_listeners(project_id)
        return {
            "id": project_id,
            "name": name,
            "work_dir": work_dir,
            "shared": shared,
            "grids": grids,
            "simulations": simulations,
            "files": files,
            "jobs": jobs,
            "workflows": workflows,
        }
