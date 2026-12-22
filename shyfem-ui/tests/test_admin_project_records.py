"""#481: the Admin page removes a project record.

Two refusals of #477 depend on project records: Create User, while a
record's folder is inside the new name's home, and Delete (with a home to
move), while a record's folder holds ``<users root>/.deleted``. No page
removed a record, so both could only be cleared by editing the database.

The Admin page's Projects tab now removes a record: the project row, its
sharing, grids, simulations and file rows. Jobs and workflows keep their
history without the project. The files on the server are not touched.

The database here is built by the migrations, with the engine of
``db.base`` (foreign keys on, as in production): ``jobs.project_id`` has no
ON DELETE, so a job still pointing at the record would stop the delete, and
``workflows.project_id`` has no foreign key, so one would silently dangle.
The ``projects`` table has no AUTOINCREMENT: the id of a removed last record
is given to the next one, so what is kept in memory by project id must
forget it.
"""

import asyncio
import uuid
from datetime import datetime

import pytest
from sqlalchemy import event, text

from shyfem_ui.models.project import Grid, Job, Project, ProjectFile, Simulation
from shyfem_ui.models.user import ProjectPermission
from shyfem_ui.models.workflow import Workflow, WorkflowStatus
from shyfem_ui.services.auth_service import AuthService
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobInfo, JobStatus
from shyfem_ui.services.project_records import ProjectRecordService
from tests.test_db_fk import _fresh_engine
from tests.test_deleted_user_home import _add, _audit_lines, _fill


@pytest.fixture()
def db(tmp_path, monkeypatch):
    return _fresh_engine(tmp_path, monkeypatch).get_session_factory()


@pytest.fixture()
def svc(db):
    return AuthService(session_factory=db)


@pytest.fixture()
def records(db):
    return ProjectRecordService(session_factory=db)


@pytest.fixture()
def root(tmp_path):
    users = tmp_path / "users"
    users.mkdir()
    return users


@pytest.fixture()
def queue(tmp_path):
    q = LocalJobQueue(shyfem_dir=tmp_path, max_workers=1)
    q._jobs.clear()
    q._history_loaded = True  # nothing to load from the session's database
    return q


def _job(db, *, project_id=None, simulation_id=None, status=JobStatus.COMPLETED) -> int:
    with db() as s:
        job = Job(
            job_uuid=str(uuid.uuid4()),
            name="a run",
            job_type="shyfem",
            command="shyfem case.str",
            working_dir="/somewhere",
            status=status,
            project_id=project_id,
            simulation_id=simulation_id,
        )
        s.add(job)
        s.commit()
        return job.id


def _workflow(db, project_id, status=WorkflowStatus.COMPLETED) -> int:
    with db() as s:
        wf = Workflow(
            name="a workflow", template="t", status=status, steps=[], project_id=project_id
        )
        s.add(wf)
        s.commit()
        return wf.id


def _project(db, name, folder, owner_id=None, shared_with=()) -> dict:
    """A record with a grid, a simulation, a file row, a finished job and a
    finished workflow, shared with ``shared_with``."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "case.str").write_text("kept")
    with db() as s:
        p = Project(name=name, work_dir=str(folder), owner_id=owner_id)
        s.add(p)
        s.flush()
        grid = Grid(project_id=p.id, name="g")
        s.add(grid)
        s.flush()
        sim = Simulation(project_id=p.id, grid_id=grid.id, name="s")
        s.add(sim)
        s.add(
            ProjectFile(project_id=p.id, filename="case.str", rel_path="case.str", file_type="str")
        )
        for uid in shared_with:
            s.add(ProjectPermission(project_id=p.id, user_id=uid, role="viewer"))
        s.commit()
        made = {"id": p.id, "name": name, "work_dir": str(folder), "sim": sim.id, "grid": grid.id}
        made["created_at"] = p.created_at
    made["job"] = _job(db, project_id=made["id"], simulation_id=made["sim"])
    made["workflow"] = _workflow(db, made["id"])
    return made


def _remove(records, p, **override):
    expected = {
        "expected_name": p["name"],
        "expected_work_dir": p["work_dir"],
        "expected_created_at": p["created_at"],
    }
    expected.update(override)
    return records.remove_record(p["id"], **expected)


def _count(db, sql, **params) -> int:
    with db() as s:
        return s.execute(text(sql), params).scalar_one()


def _left(db, pid) -> dict:
    return {
        table: _count(db, f"SELECT count(*) FROM {table} WHERE project_id = :p", p=pid)
        for table in ("project_permissions", "project_files", "simulations", "grids")
    } | {"projects": _count(db, "SELECT count(*) FROM projects WHERE id = :p", p=pid)}


GONE = {"project_permissions": 0, "project_files": 0, "simulations": 0, "grids": 0, "projects": 0}


# -- the database the tests run on is production's ---------------------------


def test_the_foreign_keys_are_on(db):
    assert _count(db, "PRAGMA foreign_keys") == 1


def test_a_removed_last_project_id_is_given_to_the_next_project(db, records, tmp_path):
    _project(db, "a", tmp_path / "a")
    b = _project(db, "b", tmp_path / "b")
    _remove(records, b)
    assert _project(db, "c", tmp_path / "c")["id"] == b["id"]


# -- the service ---------------------------------------------------------------


def test_remove_takes_the_record_and_its_rows_and_keeps_the_history(db, svc, records, root):
    bob = _add(svc, root)
    p = _project(db, "lagoon", root / "bob" / "lagoon", owner_id=bob["id"], shared_with=[bob["id"]])
    other = _project(db, "other", root / "bob" / "other", owner_id=bob["id"])

    removed = _remove(records, p)

    assert removed["name"] == "lagoon"
    counts = ("shared", "grids", "simulations", "files", "jobs", "workflows")
    assert {k: removed[k] for k in counts} == dict.fromkeys(counts, 1)
    assert _left(db, p["id"]) == GONE
    assert _left(db, other["id"])["projects"] == 1 and _left(db, other["id"])["grids"] == 1
    with db() as s:
        job = s.get(Job, p["job"])
        assert (job.project_id, job.simulation_id) == (None, None)  # kept, without the project
        assert s.get(Workflow, p["workflow"]).project_id is None
        assert s.get(Job, other["job"]).project_id == other["id"]
    assert (root / "bob" / "lagoon" / "case.str").read_text() == "kept"  # files stay
    assert [u["username"] for u in svc.list_users()] == ["bob"]


def test_remove_of_an_id_nobody_has_changes_nothing(db, records, tmp_path):
    p = _project(db, "lagoon", tmp_path / "lagoon")
    assert (
        records.remove_record(
            p["id"] + 1,
            expected_name="x",
            expected_work_dir="/x",
            expected_created_at=p["created_at"],
        )
        is None
    )
    assert _left(db, p["id"])["projects"] == 1


def test_a_simulation_of_another_project_on_its_grid_keeps_its_row(db, records, tmp_path):
    p = _project(db, "lagoon", tmp_path / "lagoon")
    other = _project(db, "other", tmp_path / "other")
    with db() as s:
        s.get(Simulation, other["sim"]).grid_id = p["grid"]
        s.commit()
    _remove(records, p)
    with db() as s:
        sim = s.get(Simulation, other["sim"])
        assert sim is not None and sim.grid_id is None


@pytest.mark.parametrize("status", [JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RUNNING])
@pytest.mark.parametrize("link", ["project", "simulation"])
def test_remove_is_refused_while_a_job_of_the_project_is_not_finished(
    db, records, tmp_path, status, link
):
    p = _project(db, "lagoon", tmp_path / "lagoon")
    if link == "project":
        job = _job(db, project_id=p["id"], status=status)
    else:
        job = _job(db, simulation_id=p["sim"], status=status)
    with pytest.raises(ValueError, match="not finished.*was not removed"):
        _remove(records, p)
    assert _left(db, p["id"])["projects"] == 1
    with db() as s:
        assert s.get(Job, job).status == status
        assert s.get(Job, p["job"]).project_id == p["id"]


@pytest.mark.parametrize("status", [WorkflowStatus.PENDING, WorkflowStatus.RUNNING])
def test_remove_is_refused_while_a_workflow_of_the_project_is_not_finished(
    db, records, tmp_path, status
):
    p = _project(db, "lagoon", tmp_path / "lagoon")
    _workflow(db, p["id"], status=status)
    with pytest.raises(ValueError, match="not finished.*was not removed"):
        _remove(records, p)
    assert _left(db, p["id"])["projects"] == 1


def test_remove_is_refused_while_the_queue_runs_a_job_of_the_project(db, records, tmp_path):
    p = _project(db, "lagoon", tmp_path / "lagoon")
    asked = []
    records.on_busy_check(lambda pid: asked.append(pid) or 1)
    with pytest.raises(ValueError, match="not finished.*was not removed"):
        _remove(records, p)
    assert asked == [p["id"]]
    assert _left(db, p["id"])["projects"] == 1


def test_a_job_saved_just_before_the_first_write_is_seen(db, records, tmp_path):
    """The check runs after the remove's first write, in its transaction: SQLite
    lets no other writer in from then on, so a job saved before it is seen."""
    p = _project(db, "lagoon", tmp_path / "lagoon")
    engine = db.kw["bind"]
    started = []

    def before(conn, cursor, statement, params, context, executemany):
        if started or not statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            return
        started.append(statement)
        _job(db, project_id=p["id"], status=JobStatus.RUNNING)  # another session's job

    event.listen(engine, "before_cursor_execute", before)
    try:
        with pytest.raises(ValueError, match="not finished"):
            _remove(records, p)
    finally:
        event.remove(engine, "before_cursor_execute", before)
    assert started  # the hook ran, at the remove's first write
    assert _left(db, p["id"])["projects"] == 1
    assert _count(db, "SELECT count(*) FROM jobs WHERE project_id = :p", p=p["id"]) == 2


@pytest.mark.parametrize("change", ["renamed", "moved", "removed"])
def test_a_change_just_before_the_first_write_is_seen(db, records, tmp_path, change):
    """The record is read again inside the write transaction: a change that
    another session commits between the first read and the first write is
    seen, and nothing is removed."""
    p = _project(db, "lagoon", tmp_path / "lagoon")
    engine = db.kw["bind"]
    started = []

    def before(conn, cursor, statement, params, context, executemany):
        if started or not statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            return
        started.append(statement)
        with db() as s:  # another session
            if change == "removed":
                s.execute(
                    text("DELETE FROM project_permissions WHERE project_id = :p"), {"p": p["id"]}
                )
                s.execute(text("UPDATE jobs SET project_id = NULL, simulation_id = NULL"))
                s.execute(text("DELETE FROM project_files WHERE project_id = :p"), {"p": p["id"]})
                s.execute(text("DELETE FROM simulations WHERE project_id = :p"), {"p": p["id"]})
                s.execute(text("DELETE FROM grids WHERE project_id = :p"), {"p": p["id"]})
                s.execute(text("DELETE FROM projects WHERE id = :p"), {"p": p["id"]})
            else:
                column = "name" if change == "renamed" else "work_dir"
                s.execute(
                    text(f"UPDATE projects SET {column} = :v WHERE id = :p"),
                    {"v": "elsewhere", "p": p["id"]},
                )
            s.commit()

    event.listen(engine, "before_cursor_execute", before)
    try:
        if change == "removed":
            assert _remove(records, p) is None
        else:
            with pytest.raises(ValueError, match="Reload the page"):
                _remove(records, p)
    finally:
        event.remove(engine, "before_cursor_execute", before)
    assert started
    if change != "removed":
        assert _left(db, p["id"])["projects"] == 1 and _left(db, p["id"])["grids"] == 1
        with db() as s:
            assert s.get(Job, p["job"]).project_id == p["id"]


def test_remove_is_refused_when_the_id_names_another_record(db, records, tmp_path):
    p = _project(db, "lagoon", tmp_path / "lagoon")
    with pytest.raises(ValueError, match="is now 'lagoon'.*not 'delta'.*Reload the page"):
        _remove(records, p, expected_name="delta")
    with pytest.raises(ValueError, match="is now 'lagoon'.*Reload the page"):
        _remove(records, p, expected_work_dir=str(tmp_path / "elsewhere"))
    with pytest.raises(ValueError, match="newer record named 'lagoon'"):
        _remove(records, p, expected_created_at=datetime(2001, 1, 1))
    assert _left(db, p["id"])["projects"] == 1


def test_describe_counts_what_a_remove_takes_and_keeps(db, svc, records, root):
    bob = _add(svc, root)
    p = _project(db, "lagoon", root / "bob" / "lagoon", shared_with=[bob["id"]])
    shown = records.describe_record(
        p["id"],
        expected_name="lagoon",
        expected_work_dir=p["work_dir"],
        expected_created_at=p["created_at"],
    )
    assert {
        k: shown[k] for k in ("shared", "grids", "simulations", "files", "jobs", "workflows")
    } == {"shared": 1, "grids": 1, "simulations": 1, "files": 1, "jobs": 1, "workflows": 1}
    with pytest.raises(ValueError, match="not 'delta'"):
        records.describe_record(p["id"], expected_name="delta")
    assert records.describe_record(p["id"] + 1) is None


def test_list_records_names_the_owner(db, svc, records, root):
    bob = _add(svc, root)
    _project(db, "lagoon", root / "bob" / "lagoon", owner_id=bob["id"])
    _project(db, "loose", root / "loose")
    rows = records.list_records()
    assert [(r["name"], r["owner"]) for r in rows] == [("lagoon", "bob"), ("loose", None)]
    assert all({"id", "work_dir", "created_at"} <= set(r) for r in rows)


def test_listeners_hear_a_committed_remove_only(db, records, tmp_path, caplog):
    p = _project(db, "lagoon", tmp_path / "lagoon")
    heard = []

    def broken(pid):
        raise RuntimeError("queue gone")

    records.on_record_removed(broken)
    records.on_record_removed(heard.append)
    with pytest.raises(ValueError):
        _remove(records, p, expected_name="delta")
    assert heard == []
    _remove(records, p)
    assert heard == [p["id"]]
    assert "queue gone" in caplog.text
    assert _left(db, p["id"]) == GONE


def test_a_removed_projects_writes_are_refused(db, svc, records, root):
    from shyfem_ui.services.access_control import editor_denied_reason

    bob = _add(svc, root)
    p = _project(db, "lagoon", root / "bob" / "lagoon", owner_id=bob["id"])
    user = {"id": bob["id"], "username": "bob", "role": "user"}
    assert editor_denied_reason(p["id"], user, is_server_mode=True, session_factory=db) is None
    _remove(records, p)
    assert editor_denied_reason(p["id"], user, is_server_mode=True, session_factory=db)


# -- the jobs kept in memory ---------------------------------------------------


def _kept(queue, job_id, project_id, status=JobStatus.COMPLETED):
    queue._jobs[job_id] = JobInfo(
        id=job_id,
        name="a run",
        tool_name="shyfem",
        args=[],
        working_dir="/somewhere",
        status=status,
        metadata={"user_id": 1, "project_id": project_id},
    )


def test_forget_project_drops_the_id_from_the_jobs_kept(queue):
    _kept(queue, "a", 7)
    _kept(queue, "b", 7)
    _kept(queue, "c", 8)
    assert queue.forget_project(7) == 2
    assert [queue._jobs[j].metadata["project_id"] for j in "abc"] == [None, None, 8]
    assert queue.forget_project(7) == 0


@pytest.mark.parametrize(
    "status, busy",
    [
        (JobStatus.PENDING, 1),
        (JobStatus.QUEUED, 1),
        (JobStatus.RUNNING, 1),
        (JobStatus.COMPLETED, 0),
        (JobStatus.FAILED, 0),
    ],
)
def test_the_queue_counts_the_jobs_of_a_project_not_finished(queue, status, busy):
    _kept(queue, "a", 7, status)
    _kept(queue, "b", 8, JobStatus.RUNNING)
    assert queue.active_jobs_of_project(7) == busy


def test_a_reused_project_id_gets_none_of_the_removed_projects_jobs(db, records, queue, tmp_path):
    _project(db, "a", tmp_path / "a")
    b = _project(db, "b", tmp_path / "b")
    _kept(queue, "old", b["id"])
    records.on_record_removed(queue.forget_project)
    records.on_busy_check(queue.active_jobs_of_project)
    _remove(records, b)
    assert _project(db, "c", tmp_path / "c")["id"] == b["id"]
    assert queue._jobs["old"].metadata["project_id"] is None


@pytest.mark.parametrize("mode", ["local", "server"])
def test_create_app_wires_the_job_queue_to_project_removals(tmp_path, monkeypatch, mode):
    import shyfem_ui.config as cfg
    from shyfem_ui.app import create_app
    from shyfem_ui.config import Config

    monkeypatch.setattr(AuthService, "ensure_admin", lambda self, *a, **k: None)
    monkeypatch.setattr(cfg, "_config", None)
    app = create_app(
        Config(
            shyfem_dir=str(tmp_path / "shyfem"),
            work_dir=str(tmp_path / "work"),
            deployment_mode=mode,
            default_admin_password="wiring-test-only-1234",
        )
    )
    layer = app
    while not hasattr(layer, "server"):
        layer = layer.app  # through the middleware
    server = layer.server
    cells = dict(zip(server.__code__.co_freevars, server.__closure__, strict=True))
    project_records = cells["project_records"].cell_contents
    job_queue = cells["job_queue"].cell_contents
    assert job_queue.forget_project in project_records._removed_listeners
    assert job_queue.active_jobs_of_project in project_records._busy_checks


# -- the Admin page --------------------------------------------------------------


def _buttons(pid) -> list[str]:
    return [
        f"remove_project_{pid}",
        f"confirm_remove_project_{pid}",
        "confirm_create_user",
        "delete_user_2",
        "confirm_delete_2",
    ]


def _page(svc, records, root, tmp_path, monkeypatch, pid, active=None, **inputs):
    from shyfem_ui.config import Config
    from shyfem_ui.pages import admin
    from shyfem_ui.services.audit_service import AuditService
    from tests.test_page_choice_checks import _Page

    config = Config(
        _env_file=None,
        work_dir=str(tmp_path / "work"),
        user_data_root=str(root),
        deployment_mode="local",
    )
    page = _Page("a", monkeypatch)
    page.audit = AuditService(session_factory=svc._session_factory)
    page.start(
        admin.admin_server,
        _buttons(pid),
        inputs,
        config,
        svc,
        audit_service=page.audit,
        current_user=lambda: {"id": 1, "username": "boss", "role": "admin"},
        project_records=records,
        active_project=active,
    )
    return page


async def _open(page):
    from shiny import reactive

    send = getattr(page.session, "_output_flush", None) or page.session._flush
    for _ in range(20):
        await reactive.flush()
        await send()
        await asyncio.sleep(0.01)


def _modals(page, seen, kind) -> list[dict]:
    return [m for m in page.sent[seen:] if m.get("modal", {}).get("type") == kind]


def _modal_shown(page, seen) -> bool:
    return bool(_modals(page, seen, "show"))


def _modal_html(page, seen) -> str:
    import json

    return json.dumps(_modals(page, seen, "show"))


@pytest.mark.asyncio
async def test_a_list_that_cannot_be_read_is_reported_not_raised(
    db, svc, records, root, tmp_path, monkeypatch
):
    def broken():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(records, "list_records", broken)
    page = _page(svc, records, root, tmp_path, monkeypatch, 1)
    unhandled = []
    real = page.session._unhandled_error

    async def record(e):
        unhandled.append(e)
        await real(e)

    monkeypatch.setattr(page.session, "_unhandled_error", record)
    await _open(page)
    assert unhandled == []
    assert any("Could not read the project records" in n for n in page.notes)


@pytest.mark.asyncio
async def test_the_page_removes_a_record_after_its_dialog(
    db, svc, records, root, tmp_path, monkeypatch
):
    p = _project(db, "lagoon", root / "lagoon")
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"])
    await _open(page)
    seen = len(page.sent)
    await page.click(f"remove_project_{p['id']}")
    assert _modal_shown(page, seen)
    html = _modal_html(page, seen)
    assert "lagoon" in html and p["work_dir"] in html and "stay" in html
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, p["id"]) == GONE
    assert any("lagoon" in n and "removed" in n for n in page.notes)
    assert ("remove_project", f"target=lagoon, folder={p['work_dir']}") in [
        (a, d) for _, a, d in _audit_lines(page)
    ]


@pytest.mark.asyncio
async def test_the_confirm_needs_its_dialog_and_works_once(
    db, svc, records, root, tmp_path, monkeypatch
):
    p = _project(db, "lagoon", root / "lagoon")
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"])
    await _open(page)
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, p["id"])["projects"] == 1
    assert any("Choose Remove" in n for n in page.notes)
    await page.click(f"remove_project_{p['id']}")
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, p["id"]) == GONE
    q = _project(db, "next", root / "next")  # the same id, given out again
    assert q["id"] == p["id"]
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, q["id"])["projects"] == 1
    assert sum("Choose Remove" in n for n in page.notes) == 2  # not tried on "next"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["another", "newer"])
async def test_the_dialog_does_not_open_for_another_record(
    db, svc, records, root, tmp_path, monkeypatch, change
):
    _project(db, "first", root / "first")
    p = _project(db, "lagoon", root / "lagoon")
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"])
    await _open(page)
    _remove(records, p)  # another admin's session
    q = _project(db, "delta" if change == "another" else "lagoon", root / "lagoon")
    assert q["id"] == p["id"]
    if change == "newer":
        with db() as s:
            s.execute(
                text("UPDATE projects SET created_at = :t WHERE id = :p"),
                {"t": datetime(2030, 1, 1), "p": q["id"]},
            )
            s.commit()
    seen = len(page.sent)
    await page.click(f"remove_project_{p['id']}")
    assert not _modal_shown(page, seen)
    assert any("Reload the page" in n for n in page.notes)
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, q["id"])["projects"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["another", "newer"])
async def test_the_confirm_is_refused_if_the_id_names_another_record_by_then(
    db, svc, records, root, tmp_path, monkeypatch, change
):
    _project(db, "first", root / "first")
    p = _project(db, "lagoon", root / "lagoon")
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"])
    await _open(page)
    await page.click(f"remove_project_{p['id']}")  # the dialog names lagoon
    _remove(records, p)  # another admin's session, while the dialog is open
    q = _project(db, "delta" if change == "another" else "lagoon", root / "lagoon")
    assert q["id"] == p["id"]
    if change == "newer":  # same name and folder: only the creation time tells
        with db() as s:
            s.execute(
                text("UPDATE projects SET created_at = :t WHERE id = :p"),
                {"t": datetime(2030, 1, 1), "p": q["id"]},
            )
            s.commit()
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, q["id"])["projects"] == 1
    assert any("Reload the page" in n for n in page.notes)


@pytest.mark.asyncio
async def test_a_record_gone_since_the_page_opened_is_reported(
    db, svc, records, root, tmp_path, monkeypatch
):
    p = _project(db, "lagoon", root / "lagoon")
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"])
    await _open(page)
    await page.click(f"remove_project_{p['id']}")
    _remove(records, p)  # another admin's session, while the dialog is open
    await page.click(f"confirm_remove_project_{p['id']}")
    assert any("no longer exists" in n for n in page.notes)
    assert not [a for _, a, _d in _audit_lines(page) if a == "remove_project"]


@pytest.mark.asyncio
async def test_a_busy_record_is_refused_and_the_dialog_stays(
    db, svc, records, root, tmp_path, monkeypatch
):
    p = _project(db, "lagoon", root / "lagoon")
    job = _job(db, project_id=p["id"], status=JobStatus.RUNNING)
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"])
    await _open(page)
    await page.click(f"remove_project_{p['id']}")
    seen = len(page.sent)
    await page.click(f"confirm_remove_project_{p['id']}")
    assert any("not finished" in n for n in page.notes)
    assert not _modals(page, seen, "remove")
    assert _left(db, p["id"])["projects"] == 1
    with db() as s:  # the job ends
        s.get(Job, job).status = JobStatus.COMPLETED
        s.commit()
    await page.click(f"confirm_remove_project_{p['id']}")  # the same dialog, again
    assert _left(db, p["id"]) == GONE


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["the removed one", "another"])
async def test_this_sessions_active_project_is_cleared_if_it_is_removed(
    db, svc, records, root, tmp_path, monkeypatch, which
):
    from shiny import reactive

    p = _project(db, "lagoon", root / "lagoon")
    other = _project(db, "other", root / "other")
    chosen = p if which == "the removed one" else other
    active = reactive.value(
        {"id": chosen["id"], "name": chosen["name"], "work_dir": chosen["work_dir"]}
    )
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"], active=active)
    await _open(page)
    await page.click(f"remove_project_{p['id']}")
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, p["id"]) == GONE
    with reactive.isolate():
        now = active.get()
    assert (now is None) if chosen is p else (now["id"] == other["id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before the dialog", "in the dialog"])
async def test_an_admin_demoted_while_the_page_is_open_cannot_remove(
    db, svc, records, root, tmp_path, monkeypatch, when
):
    """Each click asks who the session's user is now (server mode)."""
    from shyfem_ui.config import Config
    from shyfem_ui.pages import admin
    from tests.test_page_choice_checks import _Page

    p = _project(db, "lagoon", root / "lagoon")
    who = {"id": 1, "username": "boss", "role": "admin"}
    page = _Page("a", monkeypatch)
    page.start(
        admin.admin_server,
        _buttons(p["id"]),
        {},
        Config(
            _env_file=None,
            work_dir=str(tmp_path / "w"),
            user_data_root=str(root),
            deployment_mode="server",
            default_admin_password="test-only-1234567",
        ),
        svc,
        current_user=lambda: dict(who),
        project_records=records,
    )
    await _open(page)  # as an administrator: the rows and their handlers
    if when == "in the dialog":
        await page.click(f"remove_project_{p['id']}")
    who["role"] = "user"
    if when == "before the dialog":
        seen = len(page.sent)
        await page.click(f"remove_project_{p['id']}")
        assert not _modal_shown(page, seen)
    await page.click(f"confirm_remove_project_{p['id']}")
    assert _left(db, p["id"])["projects"] == 1
    assert any("Administrator access required" in n for n in page.notes)


# -- #477's two refusals, cleared from the page --------------------------------


def test_the_refusals_point_to_the_projects_tab(db, svc, records, root):
    bob = _add(svc, root)
    _fill(root / "bob")
    _project(db, "old", root / "carol" / "old")
    _project(db, "aside", root / ".deleted")
    with pytest.raises(ValueError) as made:
        svc.create_user("carol", "Str0ng-pass-word!", email="c@example.com", user_data_root=root)
    with pytest.raises(ValueError) as deleted:
        svc.delete_user(bob["id"], root)
    for exc in (made, deleted):
        msg = str(exc.value)
        assert "Admin page, Projects tab" in msg
        assert "no page does that yet" not in msg and "Point the record elsewhere" not in msg


@pytest.mark.asyncio
async def test_create_user_works_once_the_record_in_its_home_is_removed(
    db, svc, records, root, tmp_path, monkeypatch
):
    import shutil

    # The record's folder is gone (the files went elsewhere), the record is
    # left: it alone stops Create User. A record whose folder still has
    # files leaves a home that has content, which stops it anyway.
    p = _project(db, "old", root / "carol" / "old")
    shutil.rmtree(root / "carol")
    page = _page(
        svc,
        records,
        root,
        tmp_path,
        monkeypatch,
        p["id"],
        new_username="carol",
        new_password="Str0ng-pass-word!",
        new_role="user",
        new_display_name="",
        new_email="carol@example.com",
    )
    await _open(page)
    await page.click("confirm_create_user")
    assert "carol" not in [u["username"] for u in svc.list_users()]
    await page.click(f"remove_project_{p['id']}")
    await page.click(f"confirm_remove_project_{p['id']}")
    await page.click("confirm_create_user")
    assert "carol" in [u["username"] for u in svc.list_users()]


@pytest.mark.asyncio
async def test_delete_works_once_the_record_holding_deleted_is_removed(
    db, svc, records, root, tmp_path, monkeypatch
):
    _add(svc, root, "boss", role="admin")
    bob = _add(svc, root)
    assert bob["id"] == 2  # _buttons registers delete_user_2
    _fill(root / "bob")
    p = _project(db, "aside", root / ".deleted")
    page = _page(svc, records, root, tmp_path, monkeypatch, p["id"])
    await _open(page)
    await page.click("delete_user_2")
    await page.click("confirm_delete_2")
    assert "bob" in [u["username"] for u in svc.list_users()]
    await page.click(f"remove_project_{p['id']}")
    await page.click(f"confirm_remove_project_{p['id']}")
    await page.click("delete_user_2")
    await page.click("confirm_delete_2")
    assert "bob" not in [u["username"] for u in svc.list_users()]
    assert not (root / "bob").exists() or not any((root / "bob").iterdir())
