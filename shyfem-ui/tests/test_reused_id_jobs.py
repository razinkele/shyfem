"""#478: a deleted account's id leaves the jobs the app keeps in memory.

``delete_user`` sets the owner of the account's job rows to NULL; the
local job queue's copy in memory must follow, since SQLite may give a
deleted last id to the next account.
"""

import logging

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from shyfem_ui.db.base import Base
from shyfem_ui.models import project, user, workflow  # noqa: F401  (tables)
from shyfem_ui.services.access_control import job_cancel_denied_reason, job_read_denied_reason
from shyfem_ui.services.auth_service import AuthService
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobInfo, JobStatus


@pytest.fixture
def svc():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return AuthService(session_factory=sessionmaker(bind=engine))


@pytest.fixture
def queue(tmp_path):
    q = LocalJobQueue(shyfem_dir=tmp_path, max_workers=1)
    q._jobs.clear()
    q._history_loaded = True  # nothing to load from the session's database
    return q


def _account(svc, name, role="user"):
    return svc.create_user(name, "pw-12345678", email=f"{name}@example.com", role=role)


def _ended_job(queue, job_id, owner):
    queue._jobs[job_id] = JobInfo(
        id=job_id,
        name=f"a run of user {owner}",
        tool_name="shyfem",
        args=[],
        working_dir="/somewhere",
        status=JobStatus.COMPLETED,
        metadata={"user_id": owner, "project_id": None},
    )


@pytest.mark.asyncio
async def test_a_reused_id_gets_none_of_the_deleted_accounts_jobs(svc, queue):
    svc.on_user_deleted(queue.forget_user)
    _account(svc, "alice")
    bob = _account(svc, "bob")
    _ended_job(queue, "j-bob", bob["id"])
    svc.delete_user(bob["id"])
    carol = _account(svc, "carol")
    assert carol["id"] == bob["id"]  # SQLite gave bob's id to carol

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


def test_create_app_tells_the_job_queue_about_user_deletes(tmp_path):
    from shyfem_ui.app import create_app
    from shyfem_ui.config import Config

    app = create_app(
        Config(
            shyfem_dir=str(tmp_path / "shyfem"),
            work_dir=str(tmp_path / "work"),
            deployment_mode="local",  # server mode bootstraps users into the DB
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
