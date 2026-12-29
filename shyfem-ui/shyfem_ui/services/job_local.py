"""Local multiprocessing job queue implementation."""

import asyncio
import dataclasses
import logging
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path

from shyfem_ui.config import get_config
from shyfem_ui.services.job_detached import (
    ACTIVE_STATUSES,
    SUPERVISOR_STOPPED_ERROR,
    JobFiles,
    finalize_job_row,
    owner_record,
    read_json,
    supervisor_alive,
    worker_alive,
    write_json_atomic,
)
from shyfem_ui.services.job_queue import (
    ORPHANED_ERROR,
    QUEUED_LOST_ERROR,
    JobEvent,
    JobInfo,
    JobQueue,
    JobSpec,
    JobStatus,
    job_identity_metadata,
)
from shyfem_ui.timeutil import utc_to_local, utcnow

logger = logging.getLogger(__name__)


def _cancel_marked(files: JobFiles) -> bool:
    """Whether a worker's cancel left its mark for this job (SVC-7). A mark
    that cannot be checked counts as none, as in the supervisor."""
    try:
        return files.cancel.exists()
    except OSError:
        logger.warning("Could not check the cancel mark", exc_info=True)
        return False


def write_output_line(stdout_fh, line: str) -> None:
    """Append ``line`` (with a trailing newline) to the open stdout file handle
    and flush immediately, so the log viewer sees output as it streams.

    A no-op when ``stdout_fh`` is None — the handle may be None if opening the
    stdout file failed (disk full / permissions), in which case the job still
    runs and this must not raise.
    """
    if stdout_fh:
        stdout_fh.write(line + "\n")
        stdout_fh.flush()


def _snapshot(job: "JobInfo") -> "JobInfo":
    """A copy of ``job`` for callers (R-04).

    The runner updates the queue's own ``JobInfo`` in place. Handing that
    object out made every later read return the same instance, so the Run
    page's compare-before-set compared a job with itself and never showed a
    status or progress change. Callers only read jobs; the copy owns its
    lists and metadata, so a later in-place change cannot reach it.
    """
    return dataclasses.replace(
        job, args=list(job.args), output_files=list(job.output_files), metadata=dict(job.metadata)
    )


def load_job_info(job_id: str) -> "JobInfo | None":
    """The job as its DB row currently records it, or None if it has no row."""
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    with db_session() as db:
        row = db.query(Job).filter(Job.job_uuid == job_id).first()
        return LocalJobQueue._db_row_to_job_info(row) if row is not None else None


def send_completion_notification(notification_service, job: "JobInfo") -> None:
    """Email the job's owner that it ended. Best-effort, never raises.

    Used by the queue and by the detached job supervisor, so a job that ends
    while no web worker runs still sends its email (J-01).
    """
    if notification_service is None:
        return
    try:
        if job.status == JobStatus.CANCELLED:
            # A user-cancelled job is not a failure — sending a
            # "simulation failed" email on a deliberate cancel is wrong.
            return
        user_id = job.metadata.get("user_id")
        user_dict: dict = {}
        if user_id:
            try:
                from shyfem_ui.db.base import db_session
                from shyfem_ui.models.user import User

                with db_session() as db:
                    user = db.query(User).filter_by(id=user_id).first()
                    # Read scalar fields INSIDE the session — after the block
                    # the instance is expired (expire_on_commit) and attribute
                    # access raises DetachedInstanceError, dropping the email.
                    if user:
                        user_dict = {"username": user.username, "email": user.email}
            except Exception:
                logger.debug("Could not look up user %s for notification", user_id, exc_info=True)

        duration = None
        if job.started_at and job.completed_at:
            duration = (job.completed_at - job.started_at).total_seconds()
        job_dict = {
            "name": job.name,
            "duration": duration,
            "working_dir": job.working_dir,
            "stderr": job.error_message or "",
        }
        if job.status == JobStatus.COMPLETED:
            notification_service.notify_job_success(user_dict, job_dict)
        else:
            notification_service.notify_job_failed(user_dict, job_dict)
    except Exception:
        logger.warning("Failed to send completion notification for job %s", job.id, exc_info=True)


class LocalJobQueue(JobQueue):
    """Local job queue using asyncio for concurrent execution.

    Jobs are executed in the same process using asyncio tasks,
    with configurable concurrency limits.  Completed jobs are
    persisted to the database so they survive server restarts.
    """

    MAX_STORED_JOBS = 500
    TEMP_FILE_RETENTION_SECS = 3600  # Clean temp files 1 hour after job completion
    ORPHANED_ERROR = ORPHANED_ERROR
    #: How often a worker looks at a job another live worker queued (SVC-1).
    QUEUED_POLL_SECONDS = 5.0

    def __init__(
        self,
        shyfem_dir: Path | None = None,
        max_workers: int = 4,
        notification_service=None,
    ):
        """Initialize local job queue.

        Args:
            shyfem_dir: Path to SHYFEM installation
            max_workers: Maximum concurrent jobs
            notification_service: Optional NotificationService for job completion emails
        """
        from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper

        self.shyfem_dir = shyfem_dir or Path(__file__).resolve().parents[3]
        self.max_workers = max_workers
        self.notification_service = notification_service
        self.wrapper = ShyfemWrapper(self.shyfem_dir)

        # Job storage (in-memory for active jobs, DB for history)
        self._jobs: OrderedDict[str, JobInfo] = OrderedDict()
        self._tasks: dict[str, asyncio.Task] = {}
        # Jobs a user asked to cancel. A cancelled task whose job is not in
        # here was cancelled by a worker shutdown: its tool keeps running
        # under its supervisor and must not be killed or marked ended (J-01).
        self._user_cancelled: set[str] = set()
        # Jobs found still running under a live supervisor at startup; the
        # first history load starts a watcher for each.
        self._reattach_ids: list[str] = []
        # Jobs another worker, still running, queued and has not started:
        # the first history load watches each until it starts or ends (SVC-1).
        self._queued_ids: list[str] = []
        # Units of work that run to their end whoever cancels their caller
        # (_unit); the loop keeps only weak references to tasks.
        self._units: set[asyncio.Task] = set()

        # Concurrency control (semaphore created lazily)
        self._semaphore: asyncio.Semaphore | None = None
        self._running_count = 0

        # Job history is loaded lazily, NOT here (F51). __init__ may run
        # before any event loop exists (app startup builds the App object
        # before uvicorn/ASGI takes over) or while one is already running
        # (an async test/session constructing a queue directly) -- either
        # way it cannot itself await, so calling the synchronous DB query
        # inline would either be impossible or would block the loop for
        # everyone else. A freshly constructed queue has no live task for
        # any job anyway, so nothing is lost by deferring the read: the
        # first public method that needs self._jobs triggers the load via
        # _ensure_history_loaded(), off the loop via asyncio.to_thread.
        self._history_loaded = False
        self._history_load_lock: asyncio.Lock | None = None

    # ------------------------------------------------------------------
    # Database persistence helpers
    # ------------------------------------------------------------------

    def _load_history_from_db(self) -> list[JobInfo]:
        """Load recent jobs from the database, oldest first.

        Runs off the event loop (via _ensure_history_loaded's
        asyncio.to_thread), on a worker thread. It therefore returns the
        loaded rows rather than writing self._jobs directly: self._jobs
        must only ever be mutated on the event-loop thread (the merge
        happens back in _ensure_history_loaded) -- writing it here too
        would race an unlocked sync reader such as active_job_count
        against this worker thread (RuntimeError: dictionary changed size
        during iteration).

        A freshly constructed queue has no live asyncio task for ANY job by
        definition — so rows persisted in an active status (PENDING/QUEUED/
        RUNNING) are phantoms left behind by a previous process (crash,
        deploy, restart). They are reconciled to FAILED with error
        ``ORPHANED_ERROR`` and the correction is persisted back, so they stop
        being reported "active" forever (which previously inflated /health's
        active_job_count and made them immune to cleanup_old_jobs).
        """
        loaded: list[JobInfo] = []
        try:
            from shyfem_ui.db.base import db_session
            from shyfem_ui.models.project import Job

            reconciled = 0
            finished: list[str] = []
            reattach: list[str] = []
            queued: list[str] = []
            read = False
            try:
                with db_session() as db:
                    rows = (
                        db.query(Job)
                        .order_by(Job.created_at.desc())
                        .limit(self.MAX_STORED_JOBS)
                        .all()
                    )
                    for row in rows:
                        if row.status not in ACTIVE_STATUSES:
                            continue
                        outcome, ending = self._reconcile_active_row(row)
                        if outcome == "running":
                            reattach.append(row.job_uuid)
                        elif outcome == "queued":
                            queued.append(row.job_uuid)
                        elif outcome == "finished":
                            finished.append((row.job_uuid, ending))
                        else:
                            reconciled += 1
                    for row in reversed(rows):  # oldest first so OrderedDict order is correct
                        loaded.append(self._db_row_to_job_info(row))
                    read = True
            except Exception:
                if not read:
                    raise
                # Everything was read; only the commit of the phantom rows'
                # corrections failed (a full disk). They stay active in the
                # DB until the next load corrects them; the jobs to watch and
                # the ends to record must not be lost with them (SVC-4).
                logger.warning(
                    "Could not record the correction of %d phantom job row(s)",
                    reconciled,
                    exc_info=True,
                )
                reconciled = 0
            self._reattach_ids = reattach
            self._queued_ids = queued
            if reconciled:
                logger.warning(
                    "Reconciled %d phantom active job row(s) to FAILED at startup", reconciled
                )
            if reattach:
                logger.info(
                    "Watching %d job(s) still running from a previous worker", len(reattach)
                )
            if queued:
                logger.info(
                    "Watching %d job(s) another running worker queued and has not started",
                    len(queued),
                )
            for job_id, (status, fields) in finished:
                loaded = self._record_found_end(loaded, job_id, status, fields)
        except Exception:
            # DB may not be initialised yet at import time — that's fine
            logger.warning("Could not load job history from DB", exc_info=True)
        return loaded

    def _record_found_end(
        self, loaded: list[JobInfo], job_id: str, status: JobStatus, fields: dict
    ) -> list[JobInfo]:
        """Record the end of a job that ended while no worker watched, and
        return ``loaded`` with the job as it now stands.

        Its supervisor may still be recording the end (it writes the exit
        record first), so the end goes through the same guard and is emailed
        only on a win. Whatever happens, the job must not stay active in
        memory, where no task would ever end it: an end someone else recorded
        is read back, and one nobody could record is kept from the exit
        record until the next load records it.
        """
        try:
            won = finalize_job_row(job_id, status, **fields)
        except Exception:
            logger.warning("Could not record the end of job %s", job_id, exc_info=True)
            won = False
        try:
            fresh = load_job_info(job_id)
        except Exception:
            logger.warning("Could not read back the end of job %s", job_id, exc_info=True)
            fresh = None
        if fresh is None or fresh.status in ACTIVE_STATUSES:
            fresh = next((info for info in loaded if info.id == job_id), None)
            if fresh is None:
                return loaded
            fresh.status = status
            for name, value in fields.items():
                setattr(fresh, name, value)
        if won:
            self._send_completion_notification(fresh)
        return [fresh if info.id == job_id else info for info in loaded]

    def _reconcile_active_row(self, row) -> tuple[str, tuple | None]:
        """Decide what an active row left by an earlier process really is.

        Returns ("running", None) when its supervisor is still alive (the row
        stays active and gets a watcher); ("finished", (status, fields)) when
        the supervisor left an exit record, for the caller to record through
        :func:`finalize_job_row`; ("queued", None) when no supervisor has
        recorded itself and the worker that queued the job still runs, or
        launched it (SVC-1: the row stays active and is watched); and
        ("orphaned", None) otherwise, with the
        row marked FAILED. Before J-01 every active row was orphaned,
        including jobs still running under another worker during a
        restart.txt deploy (J-08).
        """
        files = JobFiles.for_stdout(row.stdout_file) if row.stdout_file else None
        # The owner first: a worker found gone launches nothing after the
        # records below are read (SVC-1).
        owner_alive = files is not None and worker_alive(read_json(files.owner))
        spec = read_json(files.spec) if files else None
        if files and spec:
            exit_record = read_json(files.exit)
            if exit_record is not None:
                from shyfem_ui.job_runner import result_fields

                # Only the output snapshot (and, for shypre, the folder of its
                # grid) comes from the file: where else to look and which tool
                # ran come from the row, because the user can write the job's
                # directory. ``result_fields`` filters ``extra_dirs`` against
                # the row's ``cwd``.
                trusted = {
                    "cwd": row.working_dir,
                    "tool_name": row.job_type,
                    "before_snapshot": spec.get("before_snapshot") or {},
                    "extra_dirs": spec.get("extra_dirs") or [],
                    # Only named in the message, and only as a whole number.
                    "timeout": spec.get("timeout"),
                }
                timed_out = bool(exit_record.get("timed_out"))
                # Only the four arguments every version of ``result_fields``
                # takes: after a rollback the module on disk can be older than
                # this worker. A signal stop's text is applied here, as
                # ``result_fields`` applies it with ``signalled`` (SVC-7).
                fields = result_fields(trusted, files, exit_record.get("return_code"), timed_out)
                if (
                    exit_record.get("signalled")
                    and fields["status"] == JobStatus.FAILED
                    and not timed_out
                ):
                    fields["error_message"] = SUPERVISOR_STOPPED_ERROR
                if exit_record.get("cancelled") or _cancel_marked(files):
                    # Stopped by a cancel whose own record never landed: the
                    # supervisor's record says so, or the worker's mark does
                    # (a SIGTERM that came after the supervisor read its stop
                    # flag leaves the row to the worker that asked).
                    fields["error_message"] = "Job was cancelled"
                    fields["status"] = JobStatus.CANCELLED
                return "finished", (fields.pop("status"), fields)
            pid_record = read_json(files.pid) or {}
            if supervisor_alive(pid_record.get("runner_pid"), row.job_uuid):
                return "running", None
        started = files is not None and read_json(files.pid) is not None
        if files and not started and (owner_alive or spec):
            # No supervisor has recorded itself. While the worker that queued
            # the job runs (a restart.txt deploy keeps the old worker until
            # its sessions end), the job is that worker's: waiting for a free
            # slot, or being launched. Launched by a worker now gone, its
            # supervisor may still be starting. Either way the row stays
            # active and is watched (SVC-1).
            return "queued", None
        ran = started or (files is None and row.status == JobStatus.RUNNING)
        row.status = JobStatus.FAILED
        if ran:
            row.error_message = self.ORPHANED_ERROR
        else:
            # Its worker is gone and it never started (SVC-1).
            row.error_message = QUEUED_LOST_ERROR
        if row.completed_at is None:
            row.completed_at = datetime.now()
        return "orphaned", None

    async def _ensure_history_loaded(self) -> None:
        """Load job history from the DB on first use (F51).

        Every public method that reads/writes self._jobs calls this first.
        The (synchronous) query runs in a worker thread via
        asyncio.to_thread so it never blocks the event loop. Concurrent
        callers serialize on a lock: only one of them actually performs the
        load (a racing caller waits on the lock, then sees the flag already
        set and returns immediately).

        _load_history_from_db only READS the DB and RETURNS the rows -- it
        never touches self._jobs itself, because it runs on a worker
        thread. The merge below runs back on the event-loop thread (after
        the await returns), which is the only thread ever allowed to
        mutate self._jobs: an unlocked sync reader like active_job_count
        iterates self._jobs.values() with no lock, and self._jobs is a
        plain OrderedDict, so a worker thread mutating it concurrently
        could raise "dictionary changed size during iteration".
        self._jobs is guaranteed empty of these rows until this point
        (every writer awaits this method first), so setdefault is just a
        defensive no-clobber, not a real merge.
        """
        if self._history_loaded:
            return
        if self._history_load_lock is None:
            self._history_load_lock = asyncio.Lock()
        async with self._history_load_lock:
            if self._history_loaded:
                return
            loaded = await asyncio.to_thread(self._load_history_from_db)
            for info in loaded:
                self._jobs.setdefault(info.id, info)
            self._history_loaded = True
            reattach, self._reattach_ids = self._reattach_ids, []
            for job_id in reattach:
                if job_id in self._jobs and job_id not in self._tasks:
                    self._track(job_id, asyncio.create_task(self._watch_job(job_id)))
            queued, self._queued_ids = self._queued_ids, []
            for job_id in queued:
                if job_id in self._jobs and job_id not in self._tasks:
                    self._track(job_id, asyncio.create_task(self._watch_queued(job_id)))

    @staticmethod
    def _db_row_to_job_info(row) -> JobInfo:
        """Convert a Job ORM row to a JobInfo dataclass."""
        output_files = getattr(row, "output_files", None)
        if not isinstance(output_files, list):
            # NULL (column added by migration 7e41388e2c8d, never written on
            # older rows) or any non-list value -- never surface it as-is,
            # tolerate as an empty list (N40).
            output_files = []
        return JobInfo(
            id=row.job_uuid,
            name=row.name,
            tool_name=row.job_type,
            args=[],
            working_dir=row.working_dir,
            status=row.status,
            progress=row.progress or 0.0,
            progress_message=row.progress_message or "",
            # created_at is UTC (server default); the other times are local (J-09)
            created_at=utc_to_local(row.created_at),
            queued_at=row.queued_at,
            started_at=row.started_at,
            completed_at=row.completed_at,
            return_code=row.return_code,
            error_message=row.error_message,
            stdout_file=row.stdout_file,
            stderr_file=row.stderr_file,
            output_files=output_files,
            simulation_id=row.simulation_id,
            metadata=job_identity_metadata(row),
        )

    def _persist_job(self, job: JobInfo) -> bool:
        """Write the job's row, if it has none.

        ``job`` is the state its caller decided on, copied on the event loop.
        A row already there was written meanwhile by another record, such as
        a cancel's end: it is left as it is, and False is returned so the
        caller writes through its guarded update instead. Putting ``job`` over
        the row it found would put PENDING or QUEUED back over that end
        (#415). True otherwise, also when the write failed (logged): nothing
        else will write the row. A refused write whose row then cannot be
        looked for raises that error: whether another record wrote the row
        is unknown, and the caller's own rule for a failed write decides.
        """
        from sqlalchemy.exc import IntegrityError

        try:
            from shyfem_ui.db.base import db_session
            from shyfem_ui.models.project import Job

            with db_session() as db:
                if db.query(Job.id).filter(Job.job_uuid == job.id).first() is not None:
                    return False
                db.add(
                    Job(
                        job_uuid=job.id,
                        name=job.name,
                        job_type=job.tool_name,
                        command=" ".join(job.args),
                        working_dir=job.working_dir,
                        simulation_id=job.simulation_id,
                        session_id=job.metadata.get("session_id"),
                        user_id=job.metadata.get("user_id"),
                        project_id=job.metadata.get("project_id"),
                        status=job.status,
                        progress=job.progress,
                        progress_message=job.progress_message,
                        queued_at=job.queued_at,
                        started_at=job.started_at,
                        completed_at=job.completed_at,
                        return_code=job.return_code,
                        error_message=job.error_message,
                        stdout_file=job.stdout_file,
                        stderr_file=job.stderr_file,
                        output_files=list(job.output_files) if job.output_files else [],
                    )
                )
            return True
        except IntegrityError:
            # Another record wrote the row between the look and this write; or
            # the row breaks a key (its project or owner row is gone), and then
            # nothing will write it.
            if load_job_info(job.id) is not None:
                return False
            logger.error("Could not persist job %s to DB", job.id, exc_info=True)
            return True
        except Exception:
            logger.error("Could not persist job %s to DB", job.id, exc_info=True)
            return True

    def _persist_new_job(self, job: JobInfo) -> None:
        """Record this worker as the owner of a new job, then write its row.

        In that order: a worker that loads the history fails an active row
        that was never launched unless its owner runs (SVC-1), so the row
        must not be seen before the record.
        """
        try:
            write_json_atomic(JobFiles.for_stdout(job.stdout_file).owner, owner_record())
        except Exception:
            logger.warning(
                "Could not record this worker as the owner of job %s: another worker"
                " that starts before it runs would end it",
                job.id,
                exc_info=True,
            )
        try:
            self._persist_job(job)
        except Exception:
            logger.error("Could not persist job %s to DB", job.id, exc_info=True)

    def _send_completion_notification(self, job: "JobInfo") -> None:
        """Send email notification for job completion. Skips if not configured."""
        send_completion_notification(self.notification_service, job)

    def _finalize_row(self, job: JobInfo) -> bool:
        """End the job's row unless something else already ended it.

        Returns True if this call recorded the end (and so owns the email).
        A detached job's supervisor usually gets there first; then the row
        already holds the result and the caller reloads it (J-01).

        ``job`` is the end the caller decided on, copied on the event loop
        (``_snapshot``). This runs in a thread: reading the shared job here
        wrote whatever the loop did to it meanwhile, under the caller's name,
        such as the end of a run that finished while a cancel's record waited
        for its thread (#415).
        """

        def end_row() -> bool:
            return finalize_job_row(
                job.id,
                job.status,
                return_code=job.return_code,
                error_message=job.error_message,
                output_files=list(job.output_files or []),
                progress=job.progress,
                completed_at=job.completed_at,
            )

        try:
            if end_row():
                return True
            stored = load_job_info(job.id)
            if stored is None:
                # No row at all (its first write failed): write one now, or
                # end the one another record wrote meanwhile.
                return self._persist_job(job) or end_row()
            if stored.status in ACTIVE_STATUSES:
                # Written between the guarded update and the look: a first
                # write that landed late, from the state it was given then.
                return end_row()
            return False
        except Exception:
            logger.error("Could not record the end of job %s", job.id, exc_info=True)
            # If a supervisor ran this job it will record the end (and email)
            # itself, so claiming the end here could send a second email.
            # With no supervisor, nobody else will: keep the email.
            if job.stdout_file and JobFiles.for_stdout(job.stdout_file).pid.exists():
                return False
            return True

    def _advance_row(self, job: JobInfo, status: JobStatus) -> JobInfo | None:
        """Write ``status`` (QUEUED or RUNNING) unless the row already ended.

        A blind write here used to put RUNNING back over a cancel recorded a
        moment earlier. Returns the end recorded meanwhile if the row had
        already ended, else None: written, or not written for a reason that
        does not stop the run (logged; its end is recorded by CAS).

        ``job`` is the job as the caller has just moved it to ``status``,
        copied on the event loop (``_snapshot``). This runs in a thread: a
        cancel that changed the shared job while the write waited for its
        thread had its CANCELLED written here, as a state, without the end
        time and the message (#403), and the write again after a failed first
        write stored the job as the loop had changed it by then (#415).
        """
        try:
            from shyfem_ui.db.base import db_session
            from shyfem_ui.models.project import Job

            def advance() -> bool:
                with db_session() as db:
                    return bool(
                        db.query(Job)
                        .filter(Job.job_uuid == job.id, Job.status.in_(ACTIVE_STATUSES))
                        .update(
                            {
                                Job.status: status,
                                Job.queued_at: job.queued_at,
                                Job.started_at: job.started_at,
                            },
                            synchronize_session=False,
                        )
                    )

            if advance():
                return None
            stored = load_job_info(job.id)
            if stored is None:
                # Its first write failed: write it now, or advance the row
                # another record wrote meanwhile.
                if self._persist_job(dataclasses.replace(job, status=status)) or advance():
                    return None
                stored = load_job_info(job.id)
            if stored is None or stored.status in ACTIVE_STATUSES:
                return None
            return stored
        except Exception:
            logger.error("Could not record the state of job %s", job.id, exc_info=True)
            return None  # the run itself is fine; the end is recorded by CAS

    def _adopt_row(self, job: JobInfo) -> JobInfo | None:
        """Read the end recorded in the job's row, for the caller to take.

        The caller puts it on the job (``_take_end``) on the event loop, where
        every other change of the job happens; this runs in a thread.

        Only an end someone recorded is returned. A row still active means
        nobody could write the end (this worker's write failed, and the
        supervisor's too, or it has not yet): the job's own end, which this
        worker has just seen, stays, and is what the pages are told. Copying
        the row put RUNNING back on an ended job, with no task to end it
        again (SVC-2). The row is ended by the supervisor, or from its exit
        record when the next worker loads the history.
        """
        try:
            stored = load_job_info(job.id)
        except Exception:
            logger.warning("Could not read back the end of job %s", job.id, exc_info=True)
            return None
        if stored is None:
            return None
        if stored.status in ACTIVE_STATUSES:
            logger.warning("The end of job %s is not recorded yet; keeping its own", job.id)
            return None
        return stored

    async def _take_recorded_end(self, job: JobInfo) -> None:
        """Put the end recorded in the job's row, if any, on ``job``."""
        stored = await asyncio.to_thread(self._adopt_row, job)
        if stored is not None:
            self._take_end(job, stored)

    @staticmethod
    def _take_end(job: JobInfo, stored: JobInfo) -> None:
        """Put the end recorded in ``stored`` (an ended row) on ``job``."""
        for name in ("status", "return_code", "error_message", "output_files", "completed_at"):
            setattr(job, name, getattr(stored, name))
        job.progress = stored.progress or job.progress

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _evict_old_jobs(self) -> None:
        """Remove oldest completed jobs when storage exceeds MAX_STORED_JOBS."""
        if len(self._jobs) <= self.MAX_STORED_JOBS:
            return

        to_remove = []
        for job_id, job in self._jobs.items():
            if not job.is_active:
                to_remove.append(job_id)
            if len(self._jobs) - len(to_remove) <= self.MAX_STORED_JOBS:
                break

        for job_id in to_remove:
            self._jobs.pop(job_id, None)
            self._announced_end.discard(job_id)

    def _track(self, job_id: str, task: asyncio.Task) -> None:
        """Keep ``task`` as the job's task until it ends, however it ends.

        A task that was cancelled at the write of its QUEUED state or at the
        wait for a free slot ended with its entry left in ``_tasks`` (#403):
        ``_execute_job`` and ``_run_to_end`` take the entry out only where a
        job is found cancelled before its start and where a run ends.
        """
        self._tasks[job_id] = task

        def forget(ended: asyncio.Task) -> None:
            if self._tasks.get(job_id) is ended:
                del self._tasks[job_id]

        task.add_done_callback(forget)

    async def _unit(self, work):
        """Await the coroutine ``work``, which runs to its end even if the
        caller is cancelled meanwhile (a closed tab: Shiny cancels a session's
        effects at their await). The caller then gets CancelledError and
        ``work`` goes on; it is kept here, as the loop keeps only weak
        references to tasks."""
        task = asyncio.ensure_future(work)
        self._units.add(task)
        task.add_done_callback(self._units.discard)
        return await asyncio.shield(task)

    def _get_semaphore(self) -> asyncio.Semaphore:
        """Get or create the semaphore (must be called from async context)."""
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.max_workers)
        return self._semaphore

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def submit(self, spec: JobSpec) -> str:
        """Submit a job for execution."""
        await self._ensure_history_loaded()
        self._evict_old_jobs()
        job_id = self.generate_job_id()

        # Create job info
        job_info = JobInfo(
            id=job_id,
            name=spec.name,
            tool_name=spec.tool_name,
            args=spec.args.copy(),
            working_dir=str(spec.working_dir),
            status=JobStatus.PENDING,
            created_at=datetime.now(),
            simulation_id=spec.simulation_id,
            metadata=spec.metadata.copy(),
        )

        # Store MPI settings in metadata
        if spec.mpi_enabled:
            job_info.metadata["mpi_enabled"] = True
            job_info.metadata["mpi_np"] = spec.mpi_np

        # Ensure output directory exists
        output_dir = Path(spec.working_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Setup output files
        job_info.stdout_file = str(output_dir / f"{job_id}.stdout")
        job_info.stderr_file = str(output_dir / f"{job_id}.stderr")

        # Store job in memory and persist to DB (offloaded: this is a
        # synchronous DB write and must not block the event loop, F22).
        self._jobs[job_id] = job_info

        async def record_and_start() -> None:
            await asyncio.to_thread(self._persist_new_job, _snapshot(job_info))
            self._emit(job_info)
            self._track(job_id, asyncio.create_task(self._execute_job(job_id, spec)))

        # One unit (SVC-1): a caller cancelled while the row is written (a
        # closed tab, which Shiny cancels at its await) still leaves a job
        # that its task starts. Cut there, the row and the owner record were
        # written with no task to start the job: it showed PENDING for ever,
        # and other workers left it alone while this worker ran.
        await self._unit(record_and_start())
        return job_id

    def _detached(self, job: JobInfo):
        """How a job's tool is handed to its supervisor (J-01)."""
        from shyfem_ui.services.shyfem_wrapper import DetachedRun

        job_id = job.id
        return DetachedRun(
            job_id=job_id,
            stdout_file=job.stdout_file or "",
            kill_on_cancel=lambda: job_id in self._user_cancelled,
        )

    def _progress_callback(self, job: JobInfo):
        def progress_callback(progress: float, message: str):
            job.progress = progress
            job.progress_message = message
            self._notify_progress(job.id, progress, message)
            self._emit(job, kind="progress", progress=progress, message=message)

        return progress_callback

    #: At most one progress event per job per this many seconds.
    PROGRESS_EVENT_SECONDS = 0.5

    @property
    def supports_events(self) -> bool:
        return True  # every change happens in this process, on the event loop

    @property
    def _announced_end(self) -> set[str]:
        if not hasattr(self, "_announced_end_ids"):
            self._announced_end_ids: set[str] = set()
        return self._announced_end_ids

    @property
    def _last_progress_emit(self) -> dict[str, float]:
        if not hasattr(self, "_last_progress_emit_at"):
            self._last_progress_emit_at: dict[str, float] = {}
        return self._last_progress_emit_at

    def _emit(
        self,
        job: JobInfo,
        previous: JobStatus | None = None,
        *,
        kind: str = "status",
        progress: float = 0.0,
        message: str = "",
    ) -> None:
        """Publish one change of ``job`` to the sessions subscribed to this queue.

        An event follows the in-memory transition, not the database write
        (a failed write is logged; the pages must still learn the job ended).
        A terminal status is published exactly once: by ``cancel()`` when
        the user cancels (with the status that stands after the record), and
        otherwise by the task's end, after it adopted whatever its supervisor
        may have recorded first.
        """
        if kind == "progress":
            now = time.monotonic()
            if now - self._last_progress_emit.get(job.id, 0.0) < self.PROGRESS_EVENT_SECONDS:
                return  # shyfem reports every time step; a page needs a few per second at most
            self._last_progress_emit[job.id] = now
        elif job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            # One terminal event per job, whatever races to announce it; and a
            # transition announced after an await, when the job has meanwhile
            # ended, is not announced again under a stale "previous".
            if job.id in self._announced_end:
                return
            self._announced_end.add(job.id)
            self._last_progress_emit.pop(job.id, None)
        self._notify_event(
            JobEvent(
                job_id=job.id,
                name=job.name,
                status=job.status,
                previous=previous,
                user_id=job.metadata.get("user_id"),
                project_id=job.metadata.get("project_id"),
                kind=kind,
                progress=progress,
                message=message,
            )
        )

    async def _execute_job(self, job_id: str, spec: JobSpec) -> None:
        """Execute a job with concurrency control."""
        job = self._jobs.get(job_id)
        if not job:
            return

        def cancelled_before_start() -> bool:
            if job_id in self._user_cancelled or not job.is_active:
                self._tasks.pop(job_id, None)
                return True
            return False

        if cancelled_before_start():
            return
        # Wait for available slot
        job.status = JobStatus.QUEUED
        job.queued_at = datetime.now()
        # An end found here is not taken: the RUNNING write looks again.
        await asyncio.to_thread(self._advance_row, _snapshot(job), JobStatus.QUEUED)
        self._emit(job, JobStatus.PENDING)
        if cancelled_before_start():
            return

        async with self._get_semaphore():
            if cancelled_before_start():
                return
            # No await between the check above and here, so a cancel cannot
            # slip in: from now on _run_to_end owns the count and the task.
            self._running_count += 1
            job.status = JobStatus.RUNNING
            job.started_at = datetime.now()

            async def run():
                ended = await asyncio.to_thread(
                    self._advance_row, _snapshot(job), JobStatus.RUNNING
                )
                if job_id in self._user_cancelled:
                    # A cancel marked the job while this state was written:
                    # its record and its stop of this task follow. Launching
                    # here started a tool only to kill it, and announced the
                    # cancel before any row held it.
                    return None
                if ended is not None:
                    # Another worker ended the row while the job waited
                    # (SVC-1): a cancel from a worker that watches it, or one
                    # that found no owner record. Nothing is launched, and the
                    # job shows that end, not RUNNING for ever: the end just
                    # read, as a second read could fail.
                    self._take_end(job, ended)
                    self._emit(job, JobStatus.QUEUED)
                    return None
                self._emit(job, JobStatus.QUEUED)
                # The supervisor writes the job's stdout and stderr files
                # itself, so there is no output_callback and nothing is
                # buffered here; the log viewer reads the files.
                solver = spec.metadata.get("solver", "sparskit")
                detached = self._detached(job)
                progress_callback = self._progress_callback(job)
                if spec.tool_name == "shyfem" and spec.mpi_enabled and spec.mpi_np > 1:
                    return await self.wrapper.run_shyfem(
                        spec.args[-1] if spec.args else "",
                        spec.working_dir,
                        mpi_enabled=True,
                        mpi_np=spec.mpi_np,
                        mpirun_path=get_config().mpirun_path,
                        options=spec.args[:-1] if len(spec.args) > 1 else None,
                        solver=solver,
                        progress_callback=progress_callback,
                        capture_stdout=False,
                        detached=detached,
                    )
                if spec.tool_name == "shyfem":
                    # Serial shyfem (may use petsc solver)
                    return await self.wrapper.run_shyfem(
                        spec.args[-1] if spec.args else "",
                        spec.working_dir,
                        solver=solver,
                        progress_callback=progress_callback,
                        capture_stdout=False,
                        detached=detached,
                    )
                return await self.wrapper.run_command(
                    spec.tool_name,
                    spec.args,
                    spec.working_dir,
                    progress_callback,
                    None,
                    capture_stdout=False,
                    detached=detached,
                )

            await self._run_to_end(job, run)

    def _queued_state(self, job: JobInfo, files: JobFiles) -> tuple[str, JobInfo | None]:
        """Where a job another worker queued stands: "gone" (no row),
        "ended", "launched", "waiting" (its worker runs) or "lost"."""
        stored = load_job_info(job.id)
        if stored is None:
            return "gone", None
        if stored.status not in ACTIVE_STATUSES:
            return "ended", stored
        # The owner first: a worker found gone launches nothing after the
        # records below are read.
        owner_alive = worker_alive(read_json(files.owner))
        if read_json(files.pid) is not None or read_json(files.exit) is not None:
            return "launched", stored
        return ("waiting" if owner_alive else "lost"), stored

    async def _watch_queued(self, job_id: str) -> None:
        """Follow a job that another worker queued and has not started (SVC-1).

        The job waits in that worker's memory. When the worker starts it,
        this follows it as a job found running; when the row ends (a cancel,
        the run's end), the job takes that end; when the worker is gone and
        no supervisor has recorded itself, the job ends with
        :data:`QUEUED_LOST_ERROR`. A worker stopping cancels only the watch:
        the job is the other worker's.

        Ending the row here races its worker's launch. A supervisor reads the
        row after it writes its pid record and stops its tool if the row has
        ended; this reads the pid record after the row is ended and stops a
        supervisor it finds. One of the two always sees the other.
        """
        job = self._jobs.get(job_id)
        if not job or not job.stdout_file:
            return
        files = JobFiles.for_stdout(job.stdout_file)
        try:
            while True:
                await asyncio.sleep(self.QUEUED_POLL_SECONDS)
                try:
                    state, stored = await asyncio.to_thread(self._queued_state, job, files)
                except Exception:
                    logger.warning("Could not read the state of job %s", job_id, exc_info=True)
                    continue
                if state == "waiting":
                    continue
                if state != "lost":
                    break
                ended_at = datetime.now()
                try:
                    won = await asyncio.to_thread(
                        finalize_job_row,
                        job_id,
                        JobStatus.FAILED,
                        error_message=QUEUED_LOST_ERROR,
                        completed_at=ended_at,
                    )
                except Exception:
                    # The job stays as it is; the next look tries again.
                    logger.warning("Could not record the end of job %s", job_id, exc_info=True)
                    continue
                if not won:
                    continue  # it ended (or went) meanwhile: the next look takes that
                prior = job.status
                job.status = JobStatus.FAILED
                job.error_message = QUEUED_LOST_ERROR
                job.completed_at = ended_at
                await self.wrapper._stop_supervisor(files, job_id, None)
                self._emit(job, prior)
                return
        except asyncio.CancelledError:
            if job_id in self._user_cancelled:
                # The cancel is in the row already (see cancel()).
                await self.wrapper._stop_supervisor(files, job_id, None)
            raise
        prior = job.status
        if state == "gone":
            return
        if state == "ended":
            self._take_end(job, stored)  # the end just read: a second read could fail
            self._emit(job, prior)
            return
        job.status = stored.status
        job.queued_at = stored.queued_at or job.queued_at
        job.started_at = stored.started_at or job.started_at
        if job.status != prior:
            self._emit(job, prior)
        await self._watch_job(job_id)

    async def _watch_job(self, job_id: str) -> None:
        """Follow a job that was already running when this process started."""
        job = self._jobs.get(job_id)
        if not job or not job.stdout_file:
            return
        self._running_count += 1

        async def run():
            return await self.wrapper.watch_detached(
                job.tool_name,
                job.stdout_file,
                self._detached(job),
                self._progress_callback(job),
                working_dir=job.working_dir,
            )

        await self._run_to_end(job, run)

    async def _run_to_end(self, job: JobInfo, run) -> None:
        """Await ``run()``, then record how the job ended.

        A cancel the user asked for ends the job CANCELLED. Any other
        cancel means this process is stopping: the tool keeps running under
        its supervisor, so the job is neither killed nor marked ended here.
        """
        job_id = job.id
        stopping = False
        prior = job.status
        try:
            result = await run()
            if result is None:
                raise asyncio.CancelledError
            job.return_code = result.return_code
            job.output_files = result.output_files
            job.progress = 1.0
            if result.success:
                job.status = JobStatus.COMPLETED
                # A cancel that marked the job while the run ended left its
                # message: the run's own end has none (#415).
                job.error_message = None
            else:
                job.status = JobStatus.FAILED
                job.error_message = result.failure_text()
        except asyncio.CancelledError:
            if job_id in self._user_cancelled:
                job.status = JobStatus.CANCELLED
                job.error_message = "Job was cancelled"
            else:
                stopping = True
                raise
        except Exception as e:
            job.status = JobStatus.FAILED
            job.error_message = str(e)
        finally:
            self._running_count -= 1
            self._tasks.pop(job_id, None)
            if not stopping:
                job.completed_at = job.completed_at or datetime.now()
                end = _snapshot(job)  # what is written and emailed (#415)
                if await asyncio.to_thread(self._finalize_row, end):
                    if job_id not in self._user_cancelled:
                        self._emit(job, prior)  # the pages first, the email after
                    # Send completion notification (best-effort, never
                    # raises). Offloaded: blocking SMTP I/O, bounded by
                    # smtp_timeout_seconds, must not block the event loop.
                    await asyncio.to_thread(self._send_completion_notification, end)
                else:
                    # The supervisor (or a cancel) recorded the end first.
                    await self._take_recorded_end(job)
                    if job_id not in self._user_cancelled:
                        self._emit(job, prior)  # cancel() announces its own
                self._user_cancelled.discard(job_id)

    async def cancel(self, job_id: str) -> bool:
        """Cancel a running job."""
        await self._ensure_history_loaded()
        job = self._jobs.get(job_id)
        if not job:
            return False

        if not job.is_active:
            return False

        # Record the cancel before the tool is killed: once it dies, its
        # supervisor tries to record a failure, and the first record wins.
        self._user_cancelled.add(job_id)
        prior = job.status
        job.status = JobStatus.CANCELLED
        job.error_message = "Job was cancelled"
        job.completed_at = datetime.now()
        # From the mark on, one unit (#411): a caller cut while the cancel was
        # recorded left the job marked and recorded CANCELLED with its tool
        # running on, its task, mark and slot kept, and no end announced.
        return await self._unit(self._finish_cancel(job, prior, _snapshot(job)))

    async def _finish_cancel(self, job: JobInfo, prior: JobStatus, end: JobInfo) -> bool:
        """Record the cancel ``end``, stop the job's task, announce the end."""
        job_id = job.id
        recorded = await asyncio.to_thread(self._finalize_row, end)

        task = self._tasks.get(job_id)
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                # A stop that raised (a signal the supervisor refused): the
                # tool may still run, and nothing else stops a supervisor past
                # its first look at the row. The cancel is recorded all the
                # same: the mark goes and the end is announced. The answer
                # stays the recorded status, as for a running job's stop,
                # whose errors its run absorbs, and for a stop whose wait
                # runs out: whether a cancel confirms the stop is the open
                # question from #541's review.
                logger.error("Job %s may still run: its stop raised", job_id, exc_info=True)
        self._user_cancelled.discard(job_id)

        if recorded:
            # The row holds the cancel. A tool that ended on its own while it
            # was written had its task put that end on the job in memory (the
            # task's own write then loses and reads the cancel back): the
            # cancel, as written, is what stands.
            self._take_end(job, end)
            job.progress = end.progress  # _take_end keeps a later one over 0.0
        else:
            # It ended on its own just before the cancel landed (or nobody
            # could record the cancel: then CANCELLED stays, see _adopt_row).
            await self._take_recorded_end(job)
        # The one terminal event of this job (its task's end skipped its own),
        # with the status that stands: CANCELLED, or what it ended as.
        self._emit(job, prior)
        # The answer is whether the job ended cancelled, not only whether the
        # record was written: a tool stopped by this cancel, whose end could
        # not be written, was answered "Failed to cancel".
        return job.status == JobStatus.CANCELLED

    async def get_status(self, job_id: str) -> JobInfo | None:
        """Get current status of a job (a snapshot; see :func:`_snapshot`)."""
        await self._ensure_history_loaded()
        job = self._jobs.get(job_id)
        return _snapshot(job) if job is not None else None

    async def list_jobs(
        self,
        status: JobStatus | None = None,
        simulation_id: int | None = None,
        limit: int = 100,
        session_id: str | None = None,
        user_id: int | None = None,
    ) -> list[JobInfo]:
        """List jobs with optional filtering."""
        await self._ensure_history_loaded()
        jobs = list(self._jobs.values())

        # Filter by status
        if status:
            jobs = [j for j in jobs if j.status == status]

        # Filter by simulation
        if simulation_id is not None:
            jobs = [j for j in jobs if j.simulation_id == simulation_id]

        # Filter by session (legacy / non-ownership scoping, e.g. progress polling)
        if session_id is not None:
            jobs = [j for j in jobs if j.metadata.get("session_id") == session_id]

        # Filter by owning user (server-mode per-user isolation, F17)
        if user_id is not None:
            jobs = [j for j in jobs if j.metadata.get("user_id") == user_id]

        # Sort by creation time (newest first)
        jobs.sort(key=lambda j: j.created_at, reverse=True)

        return [_snapshot(j) for j in jobs[:limit]]

    def forget_user(self, user_id: int) -> int:
        """Drop the owner ``user_id`` from the jobs kept in memory.

        As ``delete_user`` has done to their database rows (``Job.user_id``
        becomes NULL), so that no job kept here names an account that is
        gone. See
        ``JobQueue.forget_user``. Called on the event-loop thread, like every
        other change to ``_jobs``.
        """
        changed = 0
        for job in self._jobs.values():
            if job.metadata.get("user_id") == user_id:
                job.metadata["user_id"] = None
                changed += 1
        if changed:
            logger.info("forget_user: %d job(s) of user id %s have no owner now", changed, user_id)
        return changed

    def forget_project(self, project_id: int) -> int:
        """Drop the project ``project_id`` from the jobs kept in memory.

        As ``ProjectRecordService.remove_record`` has done to their database
        rows (``Job.project_id`` becomes NULL), so that no job kept here names
        a record that is gone. See ``JobQueue.forget_project``. Called on the event-loop thread,
        like every other change to ``_jobs``.
        """
        changed = 0
        for job in self._jobs.values():
            if job.metadata.get("project_id") == project_id:
                job.metadata["project_id"] = None
                changed += 1
        if changed:
            logger.info(
                "forget_project: %d job(s) of project id %s have no project now",
                changed,
                project_id,
            )
        return changed

    def active_jobs_of_project(self, project_id: int) -> int:
        """How many jobs of the project ``project_id`` are kept not finished."""
        return sum(
            1
            for job in self._jobs.values()
            if job.is_active and job.metadata.get("project_id") == project_id
        )

    async def get_output(self, job_id: str, stream: str = "stdout", tail: int = 100) -> str:
        """Get job output."""
        await self._ensure_history_loaded()
        job = self._jobs.get(job_id)
        if not job:
            return ""

        file_path = job.stdout_file if stream == "stdout" else job.stderr_file
        if not file_path:
            return ""

        from shyfem_ui.services.file_utils import tail_file

        return tail_file(file_path, tail=tail)

    async def cleanup_old_jobs(self, days: int = 7) -> int:
        """Remove jobs older than N days."""
        await self._ensure_history_loaded()
        # Local cutoff for the in-memory pass and for Job.completed_at, which is
        # persisted from job.completed_at = datetime.now() (naive LOCAL).
        cutoff = datetime.now() - timedelta(days=days)
        # UTC cutoff for Job.created_at, which is populated by
        # server_default=func.now() (SQLite CURRENT_TIMESTAMP = UTC) and never
        # written from Python. Comparing it against a local cutoff prunes the
        # wrong window by the local offset on a non-UTC server.
        utc_cutoff = utcnow() - timedelta(days=days)
        to_remove = []

        for job_id, job in self._jobs.items():
            if job.completed_at and job.completed_at < cutoff:
                to_remove.append(job_id)
            elif job.created_at < cutoff and not job.is_active:
                to_remove.append(job_id)

        # A job can be ended in memory while its row is still active: nobody
        # could write its end, and a later load records it from the exit
        # record. Removing its records and row now would lose that end, so
        # such a job stays. When the rows cannot be read, the eviction goes
        # on as before: a database failure must not stop it.
        if to_remove:
            unrecorded = await asyncio.to_thread(self._ids_with_active_rows, to_remove)
            if unrecorded:
                to_remove = [j for j in to_remove if j not in unrecorded]

        for job_id in to_remove:
            job = self._jobs.pop(job_id, None)
            if job:
                # Clean up the job's log and bookkeeping files
                for path in self._job_file_paths(job.stdout_file, job.stderr_file):
                    try:
                        path.unlink(missing_ok=True)
                    except Exception:
                        # Best-effort cleanup — never fail eviction if a
                        # stale output file can't be removed, but log it.
                        logger.debug("Could not remove job output file %s", path, exc_info=True)

        # Also delete the persisted rows, else the jobs table grows unbounded
        # (eviction from the in-memory dict alone left thousands of stale rows).
        # Offloaded to a thread: both are synchronous DB work (unbounded scan +
        # per-row delete) that would otherwise block the event loop — this is
        # awaited directly from maintenance.py, unlike the sibling cleanups.
        await asyncio.to_thread(self._delete_job_rows, to_remove)

        # Purge OLD rows that are no longer in the in-memory window. The loop
        # above only sees self._jobs (capped at MAX_STORED_JOBS), so once that
        # cap is exceeded the evicted rows were never deleted and the jobs table
        # grew without bound. Delete them directly by timestamp.
        db_purged = await asyncio.to_thread(self._delete_old_db_rows, cutoff, utc_cutoff, to_remove)

        return len(to_remove) + db_purged

    @staticmethod
    def _job_file_paths(stdout_file: str | None, stderr_file: str | None) -> list[Path]:
        """Every file a job leaves: its two logs, in its working directory, and,
        for a detached job, in the server's job state folder, the launch, pid
        and exit records, the cancel mark (SVC-7), the supervisor's own log
        (J-01) and the owner record (SVC-1)."""
        paths = [Path(p) for p in (stdout_file, stderr_file) if p]
        if stdout_file:
            files = JobFiles.for_stdout(stdout_file)
            paths += [
                files.spec,
                files.pid,
                files.exit,
                files.cancel,
                files.runner_log,
                files.owner,
            ]
        return paths

    def _delete_old_db_rows(
        self, cutoff: datetime, utc_cutoff: datetime, exclude: list[str]
    ) -> int:
        """Delete persisted Job rows older than the retention window regardless
        of whether they are still tracked in memory, returning the number
        removed. Each timestamp column is compared against a cutoff in ITS OWN
        zone: ``completed_at`` is naive-LOCAL (persisted from datetime.now()) so
        it uses ``cutoff``, while ``created_at`` is UTC (server_default
        func.now(), never written from Python) so it uses ``utc_cutoff``. Output
        files are unlinked best-effort. Rows in ``exclude`` are skipped (already
        handled by the in-memory pass). Best-effort: a DB failure must not abort
        cleanup."""
        try:
            from sqlalchemy import and_, or_

            from shyfem_ui.db.base import db_session
            from shyfem_ui.models.project import Job

            active = (JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RUNNING)
            old_filter = or_(
                and_(Job.completed_at.isnot(None), Job.completed_at < cutoff),
                and_(Job.created_at < utc_cutoff, Job.status.notin_(active)),
            )
            with db_session() as db:
                query = db.query(Job).filter(old_filter)
                if exclude:
                    query = query.filter(Job.job_uuid.notin_(exclude))
                rows = query.all()
                for row in rows:
                    for path in self._job_file_paths(row.stdout_file, row.stderr_file):
                        try:
                            path.unlink(missing_ok=True)
                        except Exception:
                            logger.debug("Could not remove job output file %s", path, exc_info=True)
                count = len(rows)
                if count:
                    query.delete(synchronize_session=False)
                return count
        except Exception:
            logger.error("DB cleanup of old job rows failed", exc_info=True)
            return 0

    @staticmethod
    def _ids_with_active_rows(job_uuids: list[str]) -> set[str] | None:
        """Those of ``job_uuids`` whose row is still active; None when the
        rows cannot be read."""
        try:
            from shyfem_ui.db.base import db_session
            from shyfem_ui.models.project import Job

            with db_session() as db:
                return {
                    uuid
                    for (uuid,) in db.query(Job.job_uuid).filter(
                        Job.job_uuid.in_(job_uuids), Job.status.in_(ACTIVE_STATUSES)
                    )
                }
        except Exception:
            logger.error("Could not read which old jobs are still active", exc_info=True)
            return None

    def _delete_job_rows(self, job_uuids: list[str]) -> None:
        """Delete persisted Job rows by uuid. Best-effort — a DB failure must
        not abort in-memory eviction."""
        if not job_uuids:
            return
        try:
            from shyfem_ui.db.base import db_session
            from shyfem_ui.models.project import Job

            with db_session() as db:
                db.query(Job).filter(Job.job_uuid.in_(job_uuids)).delete(synchronize_session=False)
        except Exception:
            logger.error("Could not delete %d job row(s) from DB", len(job_uuids), exc_info=True)

    @property
    def active_job_count(self) -> int:
        """Get count of active jobs."""
        return sum(1 for j in self._jobs.values() if j.is_active)
