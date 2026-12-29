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

from shyfem_ui.services.job_detached import ACTIVE_STATUSES, JobFiles, read_json, write_json_atomic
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


@pytest.fixture
def gates(shyfem_dir, tmp_path):
    """The tool of the n-th job runs until ``go.<n>`` exists in the returned
    folder, and writes its process id to ``pid.<n>`` (jobs run one at a
    time). Every gate is opened after the test, so no tool is left behind."""
    d = tmp_path / "gates"
    d.mkdir()
    _tool(
        shyfem_dir,
        f'd="{d}"; n=0; while [ -e "$d/started.$n" ]; do n=$((n+1)); done\n'
        ': > "$d/started.$n"; echo $$ > "$d/pid.$n"\n'
        'while [ ! -e "$d/go.$n" ]; do sleep 0.02; done\necho done\n',
    )
    yield d
    for n in range(10):
        (d / f"go.{n}").touch()


def _pid(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def _running(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] not in "ZXx"
    except OSError:
        return False


def _spy_stops(queue: LocalJobQueue) -> list[str]:
    """The jobs whose supervisor ``queue`` asks to stop. The supervisor also
    stops its tool itself when it finds the row ended, and which of the two
    acts first depends on timing: the list pins the worker's part."""
    stops: list[str] = []
    real = queue.wrapper._stop_supervisor

    async def stop(files, job_id, runner):
        stops.append(job_id)
        await real(files, job_id, runner)

    queue.wrapper._stop_supervisor = stop
    return stops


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
async def test_a_live_workers_queued_job_is_left_alone(db, shyfem_dir, tmp_path, gates):
    owner = _owner_queue(shyfem_dir)
    first = await owner.submit(_spec(tmp_path / "work"))
    queued = await owner.submit(_spec(tmp_path / "work"))
    await _until(lambda: _row(queued)["status"] == JobStatus.QUEUED)  # written after memory

    later = _next_worker(shyfem_dir)
    jobs = {j.id: j for j in await later.list_jobs()}
    assert jobs[queued].status == JobStatus.QUEUED
    assert _row(queued)["status"] == JobStatus.QUEUED

    (gates / "go.0").touch()  # the owner starts the queued job; the later worker follows it
    await _until(lambda: _row(first)["status"] == JobStatus.COMPLETED)
    await _until(lambda: later._jobs[queued].status == JobStatus.RUNNING)
    assert _row(queued)["status"] == JobStatus.RUNNING
    (gates / "go.1").touch()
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
    await _until(lambda: _row(queued)["status"] == JobStatus.QUEUED)  # written after memory
    later = _next_worker(shyfem_dir)
    await later.list_jobs()
    # The watcher takes the end it read; a second read, failing, would
    # leave the job queued with nothing watching it.
    later._adopt_row = lambda job: None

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
    await _until(lambda: _row(queued)["status"] == JobStatus.QUEUED)  # written after memory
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
    await _until(lambda: _row(queued)["status"] == JobStatus.QUEUED)  # written after memory
    with db_session() as s:
        row = s.query(Job).filter(Job.job_uuid == queued).first()
        row.status = JobStatus.FAILED
        row.error_message = "orphaned at server restart"
        row.completed_at = datetime.now()
    # The owner takes the end it read; a second read, failing, would leave
    # the job RUNNING with nothing to end it.
    owner._adopt_row = lambda job: None

    gate.touch()
    await _until(lambda: _row(first)["status"] == JobStatus.COMPLETED)
    await _until(lambda: not owner._jobs[queued].is_active)
    assert owner._jobs[queued].status == JobStatus.FAILED
    assert owner._jobs[queued].error_message == "orphaned at server restart"
    assert not JobFiles.for_stdout(owner._jobs[queued].stdout_file).spec.exists()


def test_the_owner_record_goes_with_the_job_files(tmp_path):
    files = JobFiles.for_stdout(tmp_path / "x.stdout")
    assert files.owner in files.all()
    # The clean-up of old jobs removes the files of this list: every job
    # file must be in it, or one is left behind for every job ever run.
    listed = LocalJobQueue._job_file_paths(str(files.stdout), str(files.stderr))
    assert set(files.all()) <= set(listed)


@pytest.mark.asyncio
async def test_a_cancel_from_another_worker_stops_a_job_its_owner_started(
    db, shyfem_dir, tmp_path, gates
):
    """The owner starts the job before the watching worker looks again; a
    cancel there must still stop the tool, not only end the row."""
    owner = _owner_queue(shyfem_dir)
    await owner.submit(_spec(tmp_path / "work"))
    queued = await owner.submit(_spec(tmp_path / "work"))
    await _until(lambda: _row(queued)["status"] == JobStatus.QUEUED)  # written after memory
    later = _next_worker(shyfem_dir)
    later.QUEUED_POLL_SECONDS = 600  # it does not look again during the test
    await later.list_jobs()

    (gates / "go.0").touch()
    tool = await _until(lambda: _pid(gates / "pid.1"))
    await _until(lambda: read_json(JobFiles.for_stdout(owner._jobs[queued].stdout_file).pid))
    assert later._jobs[queued].status == JobStatus.QUEUED  # it has not seen the start
    stops = _spy_stops(later)
    ends = []
    terminal = (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED)
    owner.add_event_callback(
        "ends",
        lambda e: e.job_id == queued and e.status in terminal and ends.append(e.status),
    )

    assert await later.cancel(queued)
    assert stops == [queued]
    await _until(lambda: not _running(tool))
    # The owner's run ends failed (its tool was killed), and the job shows
    # FAILED there until the owner's end write has lost to the cancel in the
    # row and the owner has taken that end. Read as soon as the job was no
    # longer active, it could still say FAILED (1 run in 20). The owner
    # announces the end it took, after that write.
    await _until(lambda: ends)
    assert ends == [JobStatus.CANCELLED]
    assert owner._jobs[queued].status == JobStatus.CANCELLED
    assert _row(queued)["status"] == JobStatus.CANCELLED


@pytest.mark.asyncio
async def test_a_job_found_lost_as_its_supervisor_starts_is_stopped(
    db, shyfem_dir, tmp_path, gates
):
    """The watching worker found no supervisor and the owner gone, and ends
    the row; a supervisor that recorded itself meanwhile (and so read the row
    while it was still active) is stopped, as the row says the job never
    started."""
    owner = _owner_queue(shyfem_dir)
    queued = await owner.submit(_spec(tmp_path / "work"))
    tool = await _until(lambda: _pid(gates / "pid.0"))
    await _until(lambda: read_json(JobFiles.for_stdout(owner._jobs[queued].stdout_file).pid))

    later = _next_worker(shyfem_dir)
    later.QUEUED_POLL_SECONDS = 600
    later._history_loaded = True  # it found the job before the start
    later._jobs[queued] = _copy(owner._jobs[queued])
    later._queued_state = lambda job, files: ("lost", None)  # its last look, before the start
    later.QUEUED_POLL_SECONDS = 0.05
    stops = _spy_stops(later)
    task = asyncio.create_task(later._watch_queued(queued))
    await asyncio.wait_for(task, 15)

    assert stops == [queued]
    await _until(lambda: not _running(tool))
    assert _row(queued) == {"status": JobStatus.FAILED, "error": QUEUED_LOST_ERROR}
    await _until(lambda: not owner._jobs[queued].is_active)
    assert owner._jobs[queued].status == JobStatus.FAILED


@pytest.mark.asyncio
async def test_a_job_launched_by_a_gone_worker_is_watched_before_it_fails(
    db, shyfem_dir, tmp_path, children
):
    """A launch record without a supervisor's: its supervisor may still be
    starting, so the row is not ended at load but by the watch."""
    child = subprocess.Popen(["sleep", "30"])
    children.append(child)
    record = {"pid": child.pid, "start": _start_ticks(child.pid)}
    child.kill()
    child.wait()
    job_id = _queued_row(tmp_path, record, JobStatus.RUNNING)
    stdout = tmp_path / "work" / f"{job_id}.stdout"
    write_json_atomic(JobFiles.for_stdout(stdout).spec, {"job_id": job_id})
    later = _next_worker(shyfem_dir)
    later.QUEUED_POLL_SECONDS = 0.3
    jobs = {j.id: j for j in await later.list_jobs()}
    assert jobs[job_id].status == JobStatus.RUNNING
    assert _row(job_id)["status"] == JobStatus.RUNNING
    await _until(lambda: _row(job_id)["status"] == JobStatus.FAILED)
    assert _row(job_id)["error"] == QUEUED_LOST_ERROR


def _copy(job):
    import dataclasses

    return dataclasses.replace(job)


@pytest.mark.asyncio
async def test_a_submit_cancelled_while_its_row_is_written_still_starts_the_job(
    db, shyfem_dir, tmp_path
):
    """A closed tab cancels its effect at the await: cut between the row (with
    its owner record) and the task, the job was never started, showed
    PENDING for ever, and other workers left it alone while this one ran."""
    import threading

    owner = _owner_queue(shyfem_dir)
    _tool(shyfem_dir, "echo hi\n")
    entered, release = threading.Event(), threading.Event()
    real = owner._persist_new_job

    def held(job):
        entered.set()
        release.wait(10)
        real(job)

    owner._persist_new_job = held
    submit = asyncio.create_task(owner.submit(_spec(tmp_path / "work")))
    await _until(entered.is_set)
    submit.cancel()
    with pytest.raises(asyncio.CancelledError):
        await submit
    release.set()

    (job_id,) = owner._jobs
    await _until(lambda: (_row(job_id) or {}).get("status") == JobStatus.COMPLETED)
    await _until(lambda: owner._jobs[job_id].status == JobStatus.COMPLETED)


@pytest.mark.asyncio
async def test_a_lost_job_whose_end_cannot_be_written_is_tried_again(
    db, shyfem_dir, tmp_path, children, monkeypatch
):
    """A failed write of the end leaves the job as it was, and the next look
    writes it: taken for an end, it left the row active with nobody watching."""
    import shyfem_ui.services.job_local as jl

    child = subprocess.Popen(["sleep", "30"])
    children.append(child)
    job_id = _queued_row(tmp_path, {"pid": child.pid, "start": _start_ticks(child.pid)})
    real = jl.finalize_job_row
    failed: list[str] = []

    def flaky(jid, status, **fields):
        if jid == job_id and not failed:
            failed.append(jid)
            raise RuntimeError("database is locked")
        return real(jid, status, **fields)

    monkeypatch.setattr(jl, "finalize_job_row", flaky)
    later = _next_worker(shyfem_dir)
    await later.list_jobs()
    child.kill()
    child.wait()

    await _until(lambda: _row(job_id)["status"] == JobStatus.FAILED)
    assert failed == [job_id]
    assert _row(job_id)["error"] == QUEUED_LOST_ERROR
    await _until(lambda: later._jobs[job_id].status == JobStatus.FAILED)
    assert later._jobs[job_id].error_message == QUEUED_LOST_ERROR


@pytest.mark.asyncio
async def test_a_cancel_whose_stop_raises_still_announces_the_end(db, shyfem_dir, tmp_path):
    """The stop of a watched job raised (a signal its supervisor refused). The
    cancel is in the row; cancel() raised with the stop, kept the job's cancel
    mark and announced no end. The mark goes and the end is announced; the
    answer is the recorded status, as for a running job whose stop fails."""
    me = {"pid": os.getpid(), "start": _start_ticks(os.getpid())}
    queued = _queued_row(tmp_path, me)
    later = _next_worker(shyfem_dir)
    later.QUEUED_POLL_SECONDS = 600  # it does not look again during the test
    await later.list_jobs()
    assert queued in later._tasks  # watched
    ends = []
    later.add_event_callback(
        "t", lambda e: e.status in ACTIVE_STATUSES or ends.append(e.status)
    )

    async def refused(files, job_id, runner):
        raise PermissionError("Operation not permitted")

    later.wrapper._stop_supervisor = refused

    assert await later.cancel(queued) is True
    assert ends == [JobStatus.CANCELLED]
    assert queued not in later._user_cancelled
    assert queued not in later._tasks
    assert later._jobs[queued].status == JobStatus.CANCELLED
    assert _row(queued) == {"status": JobStatus.CANCELLED, "error": "Job was cancelled"}
