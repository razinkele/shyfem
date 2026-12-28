"""SVC-1: a queued job belongs to the worker that queued it.

A job waiting for a free slot exists only in its worker's memory: no
supervisor, no launch record. A worker that loaded the history marked every
such row FAILED "orphaned at server restart", also while its worker was
alive (a restart.txt deploy runs the old worker until its sessions end),
and the old worker then showed the job RUNNING for ever. The worker that
queues a job now records itself as its owner (pid and process start time,
in the server-only state directory). A worker that loads the history leaves
a live owner's queued job alone and watches it: it follows the job when the
owner starts it, takes the end the owner records, and ends the job with a
message that says what happened when the owner is gone before starting it.
"""

import asyncio
import os
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest

from shyfem_ui.services.job_detached import JobFiles, read_json, write_json_atomic
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import QUEUED_LOST_ERROR, JobSpec, JobStatus


@pytest.fixture
def db(tmp_path, monkeypatch):
    """A scratch database that the supervisor subprocess also sees."""
    import shyfem_ui.config as cfg
    import shyfem_ui.db.base as dbb

    monkeypatch.setenv("SHYFEM_UI_DATABASE_URL", f"sqlite:///{tmp_path / 'jobs.db'}")
    monkeypatch.setattr(cfg, "_config", None)
    monkeypatch.setattr(dbb, "_engine", None)
    monkeypatch.setattr(dbb, "_SessionLocal", None)
    dbb.init_db()
    yield
    monkeypatch.setattr(dbb, "_engine", None)
    monkeypatch.setattr(dbb, "_SessionLocal", None)
    monkeypatch.setattr(cfg, "_config", None)


@pytest.fixture
def shyfem_dir(tmp_path):
    d = tmp_path / "shyfem"
    (d / "bin").mkdir(parents=True)
    return d


@pytest.fixture
def children():
    """Processes a test starts as stand-ins for other workers."""
    started: list[subprocess.Popen] = []
    yield started
    for p in started:
        if p.poll() is None:
            p.kill()
        p.wait()


def _tool(shyfem_dir: Path, body: str, name: str = "shypre") -> None:
    exe = shyfem_dir / "bin" / name
    exe.write_text("#!/bin/bash\n" + body)
    exe.chmod(0o755)


def _owner_queue(shyfem_dir: Path) -> LocalJobQueue:
    q = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=1)
    q._history_loaded = True  # fresh DB; nothing to load
    return q


def _next_worker(shyfem_dir: Path) -> LocalJobQueue:
    """A worker started later: it loads the history on first use."""
    q = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=1)
    q.QUEUED_POLL_SECONDS = 0.05
    return q


def _spec(work: Path, tool: str = "shypre") -> JobSpec:
    return JobSpec(name="svc1", tool_name=tool, args=[], working_dir=work)


def _row(job_id: str):
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    with db_session() as s:
        row = s.query(Job).filter(Job.job_uuid == job_id).first()
        return None if row is None else {"status": row.status, "error": row.error_message}


async def _until(predicate, timeout: float = 15.0, step: float = 0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        await asyncio.sleep(step)
    raise AssertionError("condition not met in time")


def _start_ticks(pid: int) -> int:
    text = Path(f"/proc/{pid}/stat").read_text()
    return int(text[text.rindex(")") + 2 :].split()[19])


def _queued_row(tmp_path: Path, owner: dict | None, status=JobStatus.QUEUED) -> str:
    """An active row with no launch record, as a worker leaves it while the
    job waits for a slot; ``owner`` is its owner record (None: none)."""
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    job_id = f"svc1-{time.monotonic_ns()}"
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    stdout = work / f"{job_id}.stdout"
    with db_session() as s:
        s.add(
            Job(
                job_uuid=job_id,
                name="svc1",
                job_type="shypre",
                command="shypre",
                working_dir=str(work),
                status=status,
                stdout_file=str(stdout),
                stderr_file=str(work / f"{job_id}.stderr"),
                created_at=datetime.now(),
            )
        )
    if owner is not None:
        write_json_atomic(JobFiles.for_stdout(stdout).owner, owner)
    return job_id


def _hold_first_slot(shyfem_dir: Path, tmp_path: Path) -> Path:
    """A tool that runs until the returned file exists."""
    gate = tmp_path / "go"
    _tool(shyfem_dir, f'while [ ! -e "{gate}" ]; do sleep 0.02; done\necho done\n')
    return gate


# --- the owner record and its liveness ------------------------------------


def test_a_queued_job_records_its_worker_before_its_row_is_visible(db, shyfem_dir, tmp_path):
    """Another worker that reads the row must find the owner record already:
    written after the row, the job would look ownerless for a moment."""
    seen = {}
    owner = _owner_queue(shyfem_dir)
    later = _next_worker(shyfem_dir)
    real = owner._persist_job

    def persist_then_look(job):
        real(job)
        if job.id not in seen:
            seen[job.id] = later._load_history_from_db()

    owner._persist_job = persist_then_look
    _tool(shyfem_dir, "echo hi\n")

    async def go():
        job_id = await owner.submit(_spec(tmp_path / "work"))
        await _until(lambda: not owner._jobs[job_id].is_active)
        return job_id

    job_id = asyncio.run(go())
    loaded = {j.id: j for j in seen[job_id]}
    assert loaded[job_id].status == JobStatus.PENDING  # left alone, not failed
    record = read_json(JobFiles.for_stdout(owner._jobs[job_id].stdout_file).owner)
    assert record == {"pid": os.getpid(), "start": _start_ticks(os.getpid())}


def test_liveness_of_an_owner(children):
    from shyfem_ui.services.job_detached import worker_alive

    live = subprocess.Popen(["sleep", "30"])
    children.append(live)
    record = {"pid": live.pid, "start": _start_ticks(live.pid)}
    assert worker_alive(record)
    # the same pid with another start time: the pid was reused
    assert not worker_alive({"pid": live.pid, "start": record["start"] + 1})
    for bad in (None, {}, {"pid": live.pid}, {"pid": "1", "start": 1}, {"pid": 0, "start": 1}):
        assert not worker_alive(bad)
    # killed but not yet reaped: a zombie, whose /proc entry is still there
    live.send_signal(signal.SIGKILL)
    deadline = time.monotonic() + 5
    while "Z" not in Path(f"/proc/{live.pid}/stat").read_text().split(")")[-1][:3]:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert not worker_alive(record)
    live.wait()
    assert not worker_alive(record)


# --- a worker that loads the history ---------------------------------------


@pytest.mark.asyncio
async def test_a_live_workers_queued_job_is_left_alone(db, shyfem_dir, tmp_path):
    owner = _owner_queue(shyfem_dir)
    gate = _hold_first_slot(shyfem_dir, tmp_path)
    first = await owner.submit(_spec(tmp_path / "work"))
    queued = await owner.submit(_spec(tmp_path / "work"))
    await _until(lambda: owner._jobs[queued].status == JobStatus.QUEUED)

    later = _next_worker(shyfem_dir)
    jobs = {j.id: j for j in await later.list_jobs()}
    assert jobs[queued].status == JobStatus.QUEUED
    assert _row(queued)["status"] == JobStatus.QUEUED

    gate.touch()  # the owner starts the queued job; the later worker follows it
    await _until(lambda: _row(first)["status"] == JobStatus.COMPLETED)
    await _until(lambda: later._jobs[queued].status == JobStatus.COMPLETED)
    await _until(lambda: owner._jobs[queued].status == JobStatus.COMPLETED)
    assert _row(queued)["status"] == JobStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [JobStatus.PENDING, JobStatus.QUEUED])
@pytest.mark.parametrize("owner", ["none", "reaped", "other start"])
async def test_a_gone_workers_queued_job_fails_with_a_clear_message(
    db, shyfem_dir, tmp_path, children, status, owner
):
    if owner == "none":
        record = None  # a worker of a version before the owner record
    else:
        child = subprocess.Popen(["sleep", "30"])
        children.append(child)
        record = {"pid": child.pid, "start": _start_ticks(child.pid)}
        if owner == "reaped":
            child.kill()
            child.wait()
        else:
            record = {"pid": os.getpid(), "start": _start_ticks(os.getpid()) - 1}
    job_id = _queued_row(tmp_path, record, status)
    later = _next_worker(shyfem_dir)
    jobs = {j.id: j for j in await later.list_jobs()}
    assert jobs[job_id].status == JobStatus.FAILED
    assert jobs[job_id].error_message == QUEUED_LOST_ERROR
    assert _row(job_id) == {"status": JobStatus.FAILED, "error": QUEUED_LOST_ERROR}


@pytest.mark.asyncio
async def test_a_left_alone_job_fails_when_its_worker_goes(db, shyfem_dir, tmp_path, children):
    child = subprocess.Popen(["sleep", "30"])
    children.append(child)
    job_id = _queued_row(tmp_path, {"pid": child.pid, "start": _start_ticks(child.pid)})
    later = _next_worker(shyfem_dir)
    ended = asyncio.Event()
    later.add_event_callback(
        "t", lambda e: e.job_id == job_id and e.status == JobStatus.FAILED and ended.set()
    )
    jobs = {j.id: j for j in await later.list_jobs()}
    assert jobs[job_id].status == JobStatus.QUEUED
    await asyncio.sleep(0.3)
    assert _row(job_id)["status"] == JobStatus.QUEUED  # its worker is still there

    child.kill()
    child.wait()
    await asyncio.wait_for(ended.wait(), 5)
    assert later._jobs[job_id].status == JobStatus.FAILED
    assert later._jobs[job_id].error_message == QUEUED_LOST_ERROR
    assert _row(job_id) == {"status": JobStatus.FAILED, "error": QUEUED_LOST_ERROR}


@pytest.mark.asyncio
async def test_a_left_alone_job_takes_the_end_its_owner_records(db, shyfem_dir, tmp_path):
    owner = _owner_queue(shyfem_dir)
    gate = _hold_first_slot(shyfem_dir, tmp_path)
    first = await owner.submit(_spec(tmp_path / "work"))
    queued = await owner.submit(_spec(tmp_path / "work"))
    await _until(lambda: owner._jobs[queued].status == JobStatus.QUEUED)
    later = _next_worker(shyfem_dir)
    await later.list_jobs()

    assert await owner.cancel(queued)
    await _until(lambda: later._jobs[queued].status == JobStatus.CANCELLED)
    assert later._jobs[queued].error_message == "Job was cancelled"
    gate.touch()
    await _until(lambda: _row(first)["status"] == JobStatus.COMPLETED)


@pytest.mark.asyncio
async def test_a_cancel_from_another_worker_reaches_the_owner(db, shyfem_dir, tmp_path):
    """The later worker cancels a job it left alone; the owner, when the slot
    frees, finds the row ended and takes it, instead of showing the job
    RUNNING with nothing to end it."""
    owner = _owner_queue(shyfem_dir)
    gate = _hold_first_slot(shyfem_dir, tmp_path)
    first = await owner.submit(_spec(tmp_path / "work"))
    queued = await owner.submit(_spec(tmp_path / "work"))
    await _until(lambda: owner._jobs[queued].status == JobStatus.QUEUED)
    later = _next_worker(shyfem_dir)
    await later.list_jobs()

    assert await later.cancel(queued)
    assert _row(queued)["status"] == JobStatus.CANCELLED
    gate.touch()
    await _until(lambda: _row(first)["status"] == JobStatus.COMPLETED)
    await _until(lambda: not owner._jobs[queued].is_active)
    assert owner._jobs[queued].status == JobStatus.CANCELLED
    assert queued not in owner._tasks
    assert not JobFiles.for_stdout(owner._jobs[queued].stdout_file).spec.exists()  # never launched


@pytest.mark.asyncio
async def test_the_owner_takes_an_end_another_worker_recorded(db, shyfem_dir, tmp_path):
    """Whatever ended the row while the job waited (a worker of a version
    without the owner record failed it), the owner does not start the job
    and shows the row's end."""
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    owner = _owner_queue(shyfem_dir)
    gate = _hold_first_slot(shyfem_dir, tmp_path)
    first = await owner.submit(_spec(tmp_path / "work"))
    queued = await owner.submit(_spec(tmp_path / "work"))
    await _until(lambda: owner._jobs[queued].status == JobStatus.QUEUED)
    with db_session() as s:
        row = s.query(Job).filter(Job.job_uuid == queued).first()
        row.status = JobStatus.FAILED
        row.error_message = "orphaned at server restart"
        row.completed_at = datetime.now()

    gate.touch()
    await _until(lambda: _row(first)["status"] == JobStatus.COMPLETED)
    await _until(lambda: not owner._jobs[queued].is_active)
    assert owner._jobs[queued].status == JobStatus.FAILED
    assert owner._jobs[queued].error_message == "orphaned at server restart"
    assert not JobFiles.for_stdout(owner._jobs[queued].stdout_file).spec.exists()


def test_the_owner_record_goes_with_the_job_files(tmp_path):
    files = JobFiles.for_stdout(tmp_path / "x.stdout")
    assert files.owner in files.all()
