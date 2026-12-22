"""#478: a deleted account's id leaves the jobs the app keeps in memory.

``delete_user`` sets the owner of the account's job rows to NULL; the
local job queue's copy in memory must follow, since SQLite may give a
deleted last id to the next account.
"""

import asyncio
import logging
from datetime import datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from shyfem_ui.db.base import Base
from shyfem_ui.models import project, user, workflow  # noqa: F401  (tables)
from shyfem_ui.services.access_control import job_cancel_denied_reason, job_read_denied_reason
from shyfem_ui.services.auth_service import AuthService
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobInfo, JobStatus
from shyfem_ui.services.workflow import WorkflowEngine


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)


@pytest.fixture
def svc(db):
    return AuthService(session_factory=db)


@pytest.fixture
def queue(tmp_path):
    q = LocalJobQueue(shyfem_dir=tmp_path, max_workers=1)
    q._jobs.clear()
    q._history_loaded = True  # nothing to load from the session's database
    return q


def _give_out_again(svc, uid):
    """Make the next account get ``uid``, as SQLite still does once for an id
    deleted before migration dc4f049e0a19 (#478): the case these tests keep."""
    db = svc._session_factory()
    try:
        db.execute(text("UPDATE sqlite_sequence SET seq = :s WHERE name = 'users'"), {"s": uid - 1})
        db.commit()
    finally:
        db.close()


def _account(svc, name, role="user"):
    return svc.create_user(name, "pw-12345678", email=f"{name}@example.com", role=role)


def _ended_job(queue, job_id, owner, status=JobStatus.COMPLETED):
    queue._jobs[job_id] = JobInfo(
        id=job_id,
        name=f"a run of user {owner}",
        tool_name="shyfem",
        args=[],
        working_dir="/somewhere",
        status=status,
        metadata={"user_id": owner, "project_id": None},
    )


@pytest.mark.asyncio
async def test_a_reused_id_gets_none_of_the_deleted_accounts_jobs(svc, queue):
    svc.on_user_deleted(queue.forget_user)
    _account(svc, "alice")
    bob = _account(svc, "bob")
    _ended_job(queue, "j-bob", bob["id"])
    svc.delete_user(bob["id"])
    _give_out_again(svc, bob["id"])
    carol = _account(svc, "carol")
    assert carol["id"] == bob["id"]

    assert await queue.list_jobs(user_id=carol["id"]) == []
    job = await queue.get_status("j-bob")
    assert job.metadata["user_id"] is None  # as the database row has it
    for check in (job_read_denied_reason, job_cancel_denied_reason):
        assert check(
            job_user_id=job.metadata["user_id"],
            job_project_id=job.metadata["project_id"],
            user=carol,
            is_server_mode=True,
        ), check.__name__


@pytest.mark.asyncio
async def test_only_the_deleted_accounts_jobs_lose_their_owner(svc, queue):
    svc.on_user_deleted(queue.forget_user)
    alice = _account(svc, "alice")
    bob = _account(svc, "bob")
    _ended_job(queue, "j-alice", alice["id"])
    _ended_job(queue, "j-bob", bob["id"])
    svc.delete_user(bob["id"])
    assert [j.id for j in await queue.list_jobs(user_id=alice["id"])] == ["j-alice"]
    assert (await queue.get_status("j-bob")).metadata["user_id"] is None


@pytest.mark.parametrize("status", [JobStatus.QUEUED, JobStatus.RUNNING])
def test_forget_user_clears_jobs_still_running_too(queue, status):
    # A delete is refused only for work active in the account's home; a run
    # in a project elsewhere goes on, and its owner must go as well.
    _ended_job(queue, "live", 7, status=status)
    assert queue.forget_user(7) == 1
    assert queue._jobs["live"].metadata["user_id"] is None


def test_forget_user_counts_what_it_changed(queue):
    _ended_job(queue, "a", 7)
    _ended_job(queue, "b", 7)
    _ended_job(queue, "c", 8)
    assert queue.forget_user(7) == 2
    assert queue.forget_user(7) == 0
    assert queue._jobs["c"].metadata["user_id"] == 8


def test_listeners_hear_a_committed_delete_with_its_id(svc):
    heard = []
    svc.on_user_deleted(heard.append)
    _account(svc, "alice", role="admin")
    bob = _account(svc, "bob")
    svc.delete_user(bob["id"])
    assert heard == [bob["id"]]


def test_listeners_hear_nothing_when_no_account_is_deleted(svc):
    heard = []
    svc.on_user_deleted(heard.append)
    boss = _account(svc, "boss", role="admin")
    with pytest.raises(ValueError):
        svc.delete_user(boss["id"])  # the last administrator stays
    assert svc.delete_user(12345) is None  # nobody has this id
    with pytest.raises(ValueError):
        svc.delete_user(boss["id"], expected_username="someone else")
    assert heard == []


def test_listeners_hear_nothing_when_the_commit_fails(svc, monkeypatch):
    from sqlalchemy.orm import Session

    heard = []
    svc.on_user_deleted(heard.append)
    _account(svc, "alice", role="admin")
    bob = _account(svc, "bob")

    def fail(self):
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", fail)
        with pytest.raises(RuntimeError, match="disk full"):
            svc.delete_user(bob["id"])
    assert heard == []
    assert sorted(u["username"] for u in svc.list_users()) == ["alice", "bob"]


def test_a_failing_listener_does_not_undo_the_delete(svc, caplog):
    heard = []

    def broken(user_id):
        raise RuntimeError("queue gone")

    svc.on_user_deleted(broken)
    svc.on_user_deleted(heard.append)  # the next listener is still told
    _account(svc, "alice", role="admin")
    bob = _account(svc, "bob")
    with caplog.at_level(logging.ERROR):
        gone = svc.delete_user(bob["id"])
    assert gone is not None and gone.username == "bob"
    assert [u["username"] for u in svc.list_users()] == ["alice"]
    assert heard == [bob["id"]]
    assert "queue gone" in caplog.text


@pytest.mark.parametrize("mode", ["local", "server"])
def test_create_app_tells_the_job_queue_about_user_deletes(tmp_path, monkeypatch, mode):
    import shyfem_ui.config as cfg
    from shyfem_ui.app import create_app
    from shyfem_ui.config import Config

    # Server mode needs an administrator password; no account is written to
    # the session's database for it. create_app sets the global config: put
    # the previous one back afterwards, so later tests keep their mode.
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
    auth_service = cells["auth_service"].cell_contents
    job_queue = cells["job_queue"].cell_contents
    assert job_queue.forget_user in auth_service._delete_listeners


class _StepQueue:
    """Records what each workflow step job is submitted with; steps end on demand."""

    def __init__(self):
        self.jobs: dict[str, JobInfo] = {}

    async def submit(self, spec):
        job_id = f"job-{len(self.jobs) + 1}"
        self.jobs[job_id] = JobInfo(
            id=job_id,
            name=spec.name,
            tool_name=spec.tool_name,
            args=spec.args,
            working_dir=str(spec.working_dir),
            status=JobStatus.RUNNING,
            created_at=datetime.now(),
            metadata=dict(spec.metadata or {}),
        )
        return job_id

    async def get_status(self, job_id):
        return self.jobs.get(job_id)

    async def cancel(self, job_id):
        return False

    def forget_user(self, user_id):
        return 0


async def _until(pred, timeout=5.0):
    for _ in range(int(timeout / 0.01)):
        if pred():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


@pytest.mark.asyncio
async def test_a_workflow_step_started_after_the_delete_has_no_owner(
    db, svc, tmp_path, monkeypatch
):
    # The workflow driver loaded its owner once, at the start, and gave it to
    # every later step job, also after the account was deleted.
    orig_wait = WorkflowEngine._wait_for_job

    async def fast_wait(self, job_id, poll_interval=2.0):
        return await orig_wait(self, job_id, poll_interval=0.01)

    monkeypatch.setattr(WorkflowEngine, "_wait_for_job", fast_wait)
    (tmp_path / "t.grd").write_text("grid\n")
    (tmp_path / "t.str").write_text("$title\nt\nrun\nt\n$end\n")
    _account(svc, "alice")
    bob = _account(svc, "bob")
    steps = _StepQueue()
    engine = WorkflowEngine(steps, session_factory=db)
    wf_id = await engine.create_workflow(
        "full_simulation",
        working_dir=tmp_path,  # not in a users root: the delete does not wait for it
        params={"input_str": str(tmp_path / "t.str")},
        user_id=bob["id"],
    )
    await _until(lambda: "job-1" in steps.jobs)
    assert steps.jobs["job-1"].metadata.get("user_id") == bob["id"]

    assert svc.delete_user(bob["id"]) is not None
    steps.jobs["job-1"].status = JobStatus.COMPLETED
    await _until(lambda: "job-2" in steps.jobs)
    assert steps.jobs["job-2"].metadata.get("user_id") is None
    engine._polling_tasks[wf_id].cancel()
