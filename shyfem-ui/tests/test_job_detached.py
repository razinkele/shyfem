"""J-01: a local job outlives the web worker that started it.

Shiny Server stops an idle worker 5 s after its last connection. uvicorn's
shutdown cancels every asyncio task, and before J-01 the job's task then
killed the tool's process group and recorded "Job was cancelled". These tests
run a real supervisor (``python -m shyfem_ui.job_runner``) and a fake tool
script against a scratch database, and check:

- a cancel that the user did not ask for (a worker stopping) leaves the tool
  running and the row active;
- the supervisor ends the row itself when nobody is watching;
- a user's cancel still kills the tool and ends the job CANCELLED;
- a new worker re-attaches to a live supervisor, or reports the end from the
  exit record, instead of marking the job orphaned.
"""

import asyncio
import os
import signal
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from shyfem_ui.services.job_detached import (
    ACTIVE_STATUSES,
    JobFiles,
    read_json,
    write_json_atomic,
)
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobSpec, JobStatus


@pytest.fixture
def db(tmp_path, monkeypatch):
    """A scratch database that the supervisor subprocess also sees: it
    inherits SHYFEM_UI_DATABASE_URL from this process's environment."""
    import shyfem_ui.config as cfg
    import shyfem_ui.db.base as dbb

    monkeypatch.setenv("SHYFEM_UI_DATABASE_URL", f"sqlite:///{tmp_path / 'jobs.db'}")
    monkeypatch.setattr(cfg, "_config", None)
    monkeypatch.setattr(dbb, "_engine", None)
    monkeypatch.setattr(dbb, "_SessionLocal", None)
    dbb.init_db()
    yield
    # Leave the next test a fresh engine/config again.
    monkeypatch.setattr(dbb, "_engine", None)
    monkeypatch.setattr(dbb, "_SessionLocal", None)
    monkeypatch.setattr(cfg, "_config", None)


@pytest.fixture
def shyfem_dir(tmp_path):
    d = tmp_path / "shyfem"
    (d / "bin").mkdir(parents=True)
    return d


@pytest.fixture
def groups():
    """Process groups started by a test; any still alive are killed after it."""
    started: list[int] = []
    yield started
    for pgid in started:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass


@pytest.fixture
def supervisors(monkeypatch, groups):
    """The handle of every supervisor the wrapper starts in the test, in the
    order started; each is also recorded in ``groups`` (it leads its own
    session, so its pid is its group)."""
    started: list[asyncio.subprocess.Process] = []
    real = asyncio.create_subprocess_exec

    async def recording(*args, **kwargs):
        proc = await real(*args, **kwargs)
        if "shyfem_ui.job_runner" in args:
            started.append(proc)
            groups.append(proc.pid)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", recording)
    return started


def _group_running(pgid: int) -> bool:
    """Whether a process of group ``pgid`` still runs (a zombie does not)."""
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue  # gone meanwhile
        if int(fields[2]) == pgid and fields[0] not in ("Z", "X", "x"):
            return True
    return False


async def _no_tool_left(queue: LocalJobQueue, job_id: str, supervisors, groups) -> None:
    """After a cancel: every supervisor the test started ends, and the tool
    group it recorded no longer runs (#417).

    A supervisor writes its pid record, which names the tool's group, right
    after it starts the tool, and kills that group if the write fails; the
    record is kept after the end. So once the supervisor has ended, a tool it
    started is named there, however late the tool itself got going. Before,
    the test waited a fixed second for the tool's own pid file: a tool that
    wrote it later was not looked at. Both waits here fail when their time
    is up; zero supervisors is a result, not a failure (a cancel can land
    before the launch).
    """
    stdout_file = queue._jobs[job_id].stdout_file
    record = None
    try:
        for runner in supervisors:
            await asyncio.wait_for(runner.wait(), timeout=15)
    finally:
        # Also when a supervisor did not end: its tool leads a session of
        # its own, which the clean-up of ``groups`` must reach.
        record = read_json(JobFiles.for_stdout(stdout_file).pid) if stdout_file else None
        if record:
            groups.append(record["pgid"])
    if record:
        await _until(lambda: not _group_running(record["pgid"]), timeout=5)


def _tool(shyfem_dir: Path, body: str, name: str = "shypre") -> None:
    exe = shyfem_dir / "bin" / name
    exe.write_text("#!/bin/bash\n" + body)
    exe.chmod(0o755)


def _queue(shyfem_dir: Path) -> LocalJobQueue:
    q = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=2)
    q._history_loaded = True  # fresh DB; nothing to load
    return q


def _spec(work: Path, tool: str = "shypre") -> JobSpec:
    return JobSpec(name="j01", tool_name=tool, args=[], working_dir=work)


def _row(job_id: str):
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    with db_session() as s:
        row = s.query(Job).filter(Job.job_uuid == job_id).first()
        return (
            None
            if row is None
            else {
                "status": row.status,
                "return_code": row.return_code,
                "error_message": row.error_message,
                "output_files": row.output_files,
                "completed_at": row.completed_at,
            }
        )


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie (Z) and a process its reaper is releasing (X; x on kernels
    # 2.6.33 to 3.13) still answer kill(0); they are not running. X follows Z,
    # so a check that knows only Z flips back to True for a moment (#511).
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] not in ("Z", "X", "x")
    except OSError:
        return False


async def _until(predicate, timeout: float = 15.0, step: float = 0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        await asyncio.sleep(step)
    raise AssertionError("condition not met in time")


async def _ended_row(job_id: str):
    """The job's row, once its status is one a job ends with.

    The row is written after the job ended in memory, by the queue (in a
    thread) or by the supervisor. A test that waits for the end in memory
    and reads the row at once can find it still RUNNING (#403).
    """
    return await _until(lambda: (r := _row(job_id)) and r["status"] not in ACTIVE_STATUSES and r)


async def _end_what_is_left(queue: LocalJobQueue) -> list[str]:
    """Clean-up of a test that holds a write or the slots: a body that failed
    before its cancel leaves a job that would go on to run its tool. Returns
    the jobs it had to end: none, where the test's own cancel did its work."""
    left = [job.id for job in queue._jobs.values() if job.is_active]
    for job_id in left:
        await queue.cancel(job_id)
    return left


def _read_pid(path: Path):
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    return int(text) if text else None


async def _stop_watching(queue: LocalJobQueue, job_id: str) -> None:
    """What a worker shutdown does to a job's task: cancel it, with no
    user cancel recorded."""
    task = queue._tasks[job_id]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_worker_shutdown_leaves_the_tool_running(db, shyfem_dir, tmp_path, groups):
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nwhile true; do echo tick; sleep 0.1; done\n")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    pid = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(pid))

    await _stop_watching(queue, job_id)
    await asyncio.sleep(1.0)

    assert _alive(pid), "a worker stopping must not kill the job's tool"
    assert _row(job_id)["status"] == JobStatus.RUNNING
    # The tool keeps writing its log with no worker reading a pipe.
    stdout = Path(queue._jobs[job_id].stdout_file)
    size = stdout.stat().st_size
    await asyncio.sleep(0.5)
    assert stdout.stat().st_size > size


@pytest.mark.asyncio
async def test_job_ends_with_no_worker_watching(db, shyfem_dir, tmp_path, groups):
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 1\necho made > out.bas\necho done\n")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    pid = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(pid))
    await _stop_watching(queue, job_id)

    row = await _until(lambda: (r := _row(job_id)) and r["status"] != JobStatus.RUNNING and r)
    assert row["status"] == JobStatus.COMPLETED
    assert row["return_code"] == 0
    assert [Path(p).name for p in row["output_files"]] == ["out.bas"]


@pytest.mark.asyncio
async def test_user_cancel_kills_the_tool(db, shyfem_dir, tmp_path, groups):
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 60\n")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    pid = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(pid))

    assert await queue.cancel(job_id) is True

    await _until(lambda: not _alive(pid), timeout=5)
    await asyncio.sleep(1.0)  # let the supervisor try (and fail) to record a failure
    row = _row(job_id)
    assert row["status"] == JobStatus.CANCELLED
    assert row["error_message"] == "Job was cancelled"


@pytest.mark.asyncio
async def test_failure_keeps_the_end_of_stderr(db, shyfem_dir, tmp_path):
    _tool(
        shyfem_dir,
        "for i in $(seq 1 200); do echo 'warning: something minor' >&2; done\n"
        "echo 'STOP error stop handle_basin_read: no bas or grd file' >&2\nexit 2\n",
    )
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j)

    assert job.status == JobStatus.FAILED
    assert job.return_code == 2
    assert job.error_message.rstrip().endswith("no bas or grd file")
    assert (await _ended_row(job_id))["status"] == JobStatus.FAILED


@pytest.mark.asyncio
async def test_new_worker_watches_a_job_still_running(db, shyfem_dir, tmp_path, groups):
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 2\necho done\n")
    first = _queue(shyfem_dir)
    job_id = await first.submit(_spec(tmp_path / "work"))
    pid = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(pid))
    await _stop_watching(first, job_id)

    second = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=2)  # loads history
    job = await second.get_status(job_id)
    assert job.status == JobStatus.RUNNING, "a live job must not be reported orphaned"
    assert job_id in second._tasks, "the new worker must watch it"

    job = await _until(lambda: (j := second._jobs[job_id]) and not j.is_active and j)
    assert job.status == JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_new_worker_reports_an_end_nobody_recorded(db, shyfem_dir, tmp_path):
    """The supervisor wrote its exit record but died before ending the row."""
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    work = tmp_path / "work"
    work.mkdir()
    job_id = "11111111-2222-3333-4444-555555555555"
    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    files.stdout.write_text("done\n")
    (work / "out.bas").write_text("x")
    write_json_atomic(
        files.spec,
        {
            "job_id": job_id,
            "cmd": ["shypre"],
            "cwd": str(work),
            "stdout_file": str(files.stdout),
            "tool_name": "shypre",
            "before_snapshot": {},
        },
    )
    write_json_atomic(files.pid, {"runner_pid": 999999999, "pgid": 999999999})
    write_json_atomic(files.exit, {"return_code": 0, "timed_out": False})
    with db_session() as s:
        s.add(
            Job(
                job_uuid=job_id,
                name="j",
                job_type="shypre",
                working_dir=str(work),
                status=JobStatus.RUNNING,
                stdout_file=str(files.stdout),
            )
        )

    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2)
    job = await queue.get_status(job_id)

    assert job.status == JobStatus.COMPLETED
    assert [Path(p).name for p in job.output_files] == ["out.bas"]
    assert _row(job_id)["status"] == JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_exit_record_and_pid_record_are_written(db, shyfem_dir, tmp_path):
    _tool(shyfem_dir, "echo hi\nexit 0\n")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    await _until(lambda: not queue._jobs[job_id].is_active)

    files = JobFiles.for_stdout(queue._jobs[job_id].stdout_file)
    assert read_json(files.exit)["return_code"] == 0
    assert read_json(files.pid)["runner_pid"] > 0
    assert files.stdout.read_text() == "hi\n"
    # The launch record holds only what the run adds, never this process's
    # environment: it sits in a directory the user can read.
    spec = read_json(files.spec)
    assert set(spec["env"]) == {"SHYFEMDIR"}


@pytest.mark.asyncio
async def test_cancel_after_a_restart_kills_the_tool(db, shyfem_dir, tmp_path, groups):
    """A user can still cancel a job the new worker only re-attached to."""
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 60\n")
    first = _queue(shyfem_dir)
    job_id = await first.submit(_spec(tmp_path / "work"))
    pid = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(pid))
    await _stop_watching(first, job_id)

    second = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=2)
    assert (await second.get_status(job_id)).status == JobStatus.RUNNING
    assert await second.cancel(job_id) is True

    await _until(lambda: not _alive(pid), timeout=5)
    assert _row(job_id)["status"] == JobStatus.CANCELLED


def test_job_file_names_cannot_be_uploaded():
    """A user must not plant or replace a job's log or bookkeeping files."""
    from shyfem_ui.services.file_service import _JOB_FILE_NAME

    job_id = "3b4a2e1a-1494-4d4c-b387-29ecfade0502"
    for suffix in ("stdout", "stderr", "job", "pid", "exit"):
        assert _JOB_FILE_NAME.match(f"{job_id}.{suffix}")
    for ok in ("run.pid", "results.job", f"{job_id}.str", "wind.fem"):
        assert not _JOB_FILE_NAME.match(ok)


@pytest.mark.asyncio
async def test_cancel_ignores_an_edited_pid_file(db, shyfem_dir, tmp_path, groups):
    """The pid file sits in a directory the user can write. Pointing it at
    another process must not make a cancel signal that process."""
    import subprocess

    bystander = subprocess.Popen(["sleep", "60"], start_new_session=True)
    groups.append(bystander.pid)
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 60\n")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    pid = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(pid))
    files = JobFiles.for_stdout(queue._jobs[job_id].stdout_file)
    await _until(lambda: files.pid.exists())
    write_json_atomic(files.pid, {"runner_pid": bystander.pid, "pgid": bystander.pid})

    assert await queue.cancel(job_id) is True

    await _until(lambda: not _alive(pid), timeout=5)
    assert bystander.poll() is None, "a cancel must not signal a process named in the file"
    bystander.kill()


@pytest.mark.asyncio
async def test_records_the_server_acts_on_are_not_in_the_job_dir(db, shyfem_dir, tmp_path):
    """Only the two logs go where the user can write; the launch, pid and
    exit records live in the server-only state directory."""
    from shyfem_ui.config import get_config

    _tool(shyfem_dir, "echo hi\n")
    queue = _queue(shyfem_dir)
    work = tmp_path / "work"
    job_id = await queue.submit(_spec(work))
    await _until(lambda: not queue._jobs[job_id].is_active)

    assert sorted(p.name for p in work.iterdir()) == [f"{job_id}.stderr", f"{job_id}.stdout"]
    state = Path(get_config().job_state_dir)
    assert {p.name for p in state.iterdir()} >= {f"{job_id}.job", f"{job_id}.pid", f"{job_id}.exit"}
    assert oct(state.stat().st_mode & 0o777) == oct(0o700)


def test_liveness_needs_the_exact_supervisor_command_line(tmp_path):
    """A process that merely mentions the job id and module is not it."""
    import subprocess

    from shyfem_ui.services.job_detached import supervisor_alive

    job_id = "3b4a2e1a-1494-4d4c-b387-29ecfade0502"
    impostor = subprocess.Popen(
        ["sleep", "30", "-m", f"shyfem_ui.job_runner{job_id}"],
        stderr=subprocess.DEVNULL,
    )
    try:
        assert not supervisor_alive(impostor.pid, job_id)
    finally:
        impostor.kill()
        impostor.wait()


@pytest.mark.asyncio
@pytest.mark.parametrize("delay", [0, 0.001, 0.003, 0.01, 0.05])
async def test_cancel_right_after_submit_is_clean(
    db, shyfem_dir, tmp_path, groups, supervisors, delay
):
    """A cancel landing while the queued/running state is being written must
    end the job CANCELLED everywhere and leave no slot or task behind."""
    _tool(shyfem_dir, "sleep 60\n")  # a started tool is found by its supervisor's record
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    if delay:
        await asyncio.sleep(delay)
    assert await queue.cancel(job_id) is True
    await _no_tool_left(queue, job_id, supervisors, groups)

    assert queue._jobs[job_id].status == JobStatus.CANCELLED
    assert _row(job_id)["status"] == JobStatus.CANCELLED
    assert queue._running_count == 0
    assert job_id not in queue._tasks


@pytest.mark.asyncio
async def test_cancel_during_the_first_status_write_leaves_no_task(db, shyfem_dir, tmp_path):
    """#403: the cancel lands while the job's task waits for the write of its
    QUEUED state. The write is held in its thread until the cancel has
    returned, so the order does not depend on how busy the machine is (the
    test above met it now and then)."""
    _tool(shyfem_dir, "sleep 60\n")
    queue = _queue(shyfem_dir)
    in_write, release, written = threading.Event(), threading.Event(), threading.Event()
    advance_row = queue._advance_row

    def held_advance_row(job, status):
        in_write.set()
        release.wait(30)
        try:
            return advance_row(job, status)
        finally:
            written.set()

    queue._advance_row = held_advance_row
    try:
        job_id = await queue.submit(_spec(tmp_path / "work"))
        await _until(in_write.is_set)
        assert await queue.cancel(job_id) is True
        tasks_after_cancel = dict(queue._tasks)
    finally:
        release.set()
        left = await _end_what_is_left(queue)
    await _until(written.is_set)  # the held write is over: the row is final

    assert left == []  # the cancel above ended the job, not the clean-up
    assert job_id not in tasks_after_cancel
    assert queue._jobs[job_id].status == JobStatus.CANCELLED
    assert _row(job_id)["status"] == JobStatus.CANCELLED
    assert queue._running_count == 0
    assert job_id not in queue._tasks


@pytest.mark.asyncio
@pytest.mark.parametrize("held", [JobStatus.QUEUED, JobStatus.RUNNING])
async def test_a_status_write_that_lands_during_a_cancel_does_not_record_it(
    db, shyfem_dir, tmp_path, groups, supervisors, held
):
    """#403: the write of the job's QUEUED or RUNNING state reaches the row
    after the cancel has changed the job in memory and before the cancel's
    own record. The write read the job's state in its thread, CANCELLED by
    then, and so recorded the cancel itself, without the end time and the
    message; the cancel then found the row ended, answered False ("Failed
    to cancel job" on the page) and took the empty fields back into memory.
    Both records are held in their threads, so their order does not depend
    on how busy the machine is. This pins what ``_advance_row`` writes; a
    caller that read the job's state inside the thread would pass it."""
    _tool(shyfem_dir, "sleep 60\n")
    queue = _queue(shyfem_dir)
    ends = []
    queue.add_event_callback("t403", lambda e: e.status in ACTIVE_STATUSES or ends.append(e.status))
    in_write, cancelled_in_memory, written = (threading.Event() for _ in range(3))
    advance_row, finalize_row = queue._advance_row, queue._finalize_row

    def late_advance_row(job, status):
        if status is not held:
            return advance_row(job, status)
        in_write.set()
        cancelled_in_memory.wait(30)
        try:
            return advance_row(job, status)
        finally:
            written.set()

    def finalize_row_after_the_write(job):
        cancelled_in_memory.set()  # cancel() calls this after it changed the job
        written.wait(30)
        return finalize_row(job)

    queue._advance_row = late_advance_row
    queue._finalize_row = finalize_row_after_the_write
    try:
        job_id = await queue.submit(_spec(tmp_path / "work"))
        await _until(in_write.is_set)
        cancelled = await queue.cancel(job_id)
    finally:
        cancelled_in_memory.set()
        written.set()
        left = await _end_what_is_left(queue)
    await _no_tool_left(queue, job_id, supervisors, groups)

    job, row = queue._jobs[job_id], _row(job_id)
    ended = (JobStatus.CANCELLED, "Job was cancelled")
    assert left == []  # the cancel above ended the job, not the clean-up
    assert cancelled is True
    assert (job.status, job.error_message) == ended
    assert (row["status"], row["error_message"]) == ended
    assert job.completed_at is not None and row["completed_at"] is not None
    assert ends == [JobStatus.CANCELLED]  # one event for the end
    assert queue._running_count == 0
    assert job_id not in queue._tasks
    # A task that launches nothing for a job marked cancelled ends on its
    # own, and can leave _tasks before the cancel looks for it: its slot is
    # freed when its own record returns, a moment after cancel(). The fixed
    # wait this test had covered that; this waits for it, up to 5 s.
    await _until(lambda: queue._get_semaphore()._value == queue.max_workers, timeout=5)


@pytest.mark.asyncio
async def test_cancel_while_waiting_for_a_slot_leaves_no_task(db, shyfem_dir, tmp_path):
    """#403: every slot is taken, so the job's task waits for one when the
    cancel lands. This is a job a user cancels while it is queued behind
    the running ones."""
    _tool(shyfem_dir, "sleep 60\n")
    queue = _queue(shyfem_dir)
    slots = queue._get_semaphore()
    for _ in range(queue.max_workers):
        await slots.acquire()
    queued = asyncio.Event()
    queue.add_event_callback("t403", lambda e: e.status == JobStatus.QUEUED and queued.set())
    try:
        job_id = await queue.submit(_spec(tmp_path / "work"))
        # QUEUED is announced after the first status write and right before
        # the wait for a slot, with no await between the two: when this test
        # runs again, the task is waiting for its slot.
        await asyncio.wait_for(queued.wait(), 15)
        assert slots.locked()
        assert await queue.cancel(job_id) is True
        tasks_after_cancel = dict(queue._tasks)
    finally:
        for _ in range(queue.max_workers):
            slots.release()
        left = await _end_what_is_left(queue)

    assert left == []  # the cancel above ended the job, not the clean-up
    assert job_id not in tasks_after_cancel
    assert queue._jobs[job_id].status == JobStatus.CANCELLED
    assert _row(job_id)["status"] == JobStatus.CANCELLED
    assert queue._running_count == 0
    assert slots._value == queue.max_workers  # the cancelled wait took no slot with it


@pytest.mark.asyncio
async def test_the_end_of_a_task_forgets_only_its_own_entry(shyfem_dir):
    """The entry of a job goes when the task that holds it ends. An earlier
    task of the same job that ends later must not take a newer task's entry
    with it; and a coroutine that was waiting for the task when it ended,
    as cancel() is, finds the entry gone when it runs again."""
    queue = _queue(shyfem_dir)
    end_first, end_second = asyncio.Event(), asyncio.Event()
    first = asyncio.create_task(end_first.wait())
    second = asyncio.create_task(end_second.wait())
    queue._track("job", first)
    queue._track("job", second)

    end_first.set()
    await first
    assert queue._tasks.get("job") is second

    end_second.set()
    await second
    assert "job" not in queue._tasks


def _active_row_with_exit(tmp_path, exit_record):
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    work = tmp_path / "work"
    work.mkdir()
    job_id = "21111111-2222-3333-4444-555555555555"
    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    # The state folder is one per test session and the job id is fixed: a
    # cancel mark another test left would make this job a cancel, as a stale
    # mark is cleared at a real launch.
    files.cancel.unlink(missing_ok=True)
    files.stdout.write_text("x\n")
    write_json_atomic(files.spec, {"job_id": job_id, "before_snapshot": {}})
    write_json_atomic(files.exit, exit_record)
    with db_session() as s:
        s.add(
            Job(
                job_uuid=job_id,
                name="j",
                job_type="shypre",
                working_dir=str(work),
                status=JobStatus.RUNNING,
                stdout_file=str(files.stdout),
            )
        )
    return job_id, files


@pytest.mark.asyncio
async def test_new_worker_records_a_cancel_the_supervisor_saw(db, tmp_path):
    """The supervisor was cancelled but the cancel's own record never landed:
    the job is CANCELLED, not FAILED with a failure email."""
    job_id, _ = _active_row_with_exit(
        tmp_path, {"return_code": -15, "timed_out": False, "cancelled": True}
    )
    notifier = MagicMock()
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=notifier)
    job = await queue.get_status(job_id)
    assert job.status == JobStatus.CANCELLED
    assert _row(job_id)["status"] == JobStatus.CANCELLED
    notifier.notify_job_failed.assert_not_called()


@pytest.mark.asyncio
async def test_new_worker_does_not_email_when_the_supervisor_recorded_first(db, tmp_path):
    """Exit record present, but the supervisor ended the row in the meantime:
    the new worker must not record it again or email."""
    from shyfem_ui.services.job_detached import finalize_job_row

    job_id, _ = _active_row_with_exit(tmp_path, {"return_code": 0, "timed_out": False})
    real_reconcile = LocalJobQueue._reconcile_active_row

    def reconcile_then_supervisor_wins(self, row):
        outcome = real_reconcile(self, row)
        assert finalize_job_row(row.job_uuid, JobStatus.COMPLETED, return_code=0)
        return outcome

    notifier = MagicMock()
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=notifier)
    queue._reconcile_active_row = reconcile_then_supervisor_wins.__get__(queue)
    await queue.get_status(job_id)
    notifier.notify_job_success.assert_not_called()
    notifier.notify_job_failed.assert_not_called()


@pytest.mark.asyncio
async def test_reattach_reads_only_the_end_of_a_big_log(db, tmp_path):
    """Re-attaching must not parse a whole long log on the event loop."""
    from shyfem_ui.services.shyfem_wrapper import DetachedRun, ShyfemWrapper

    job_id, files = _active_row_with_exit(tmp_path, {"return_code": 0, "timed_out": False})
    line = b" 2009-01-01::00:05:00  300.00  300  1 /  1152  0.087 %\n"
    files.stdout.write_bytes(line * 400_000)  # ~22 MB
    seen = []
    wrapper = ShyfemWrapper(tmp_path)
    start = time.monotonic()
    await wrapper.watch_detached(
        "shyfem",
        files.stdout,
        DetachedRun(job_id=job_id, stdout_file=str(files.stdout), kill_on_cancel=lambda: False),
        lambda p, m: seen.append(m),
        working_dir=files.stdout.parent,
    )
    assert time.monotonic() - start < 1.0


@pytest.mark.asyncio
async def test_the_supervisors_own_output_stays_out_of_the_jobs_stderr(
    db, shyfem_dir, tmp_path, monkeypatch
):
    """The job's .stderr is the tool's alone. The supervisor used to write
    its own stderr there too, so a warning it printed while recording the
    end (here a ResourceWarning at interpreter exit) landed after the tool's
    fatal line, and the error message lost that line whenever the queue read
    the tail late (the flaky test_failure_keeps_the_end_of_stderr on CI)."""
    monkeypatch.setenv("PYTHONWARNINGS", "always")  # the supervisor inherits it
    _tool(shyfem_dir, "echo 'STOP error stop handle_basin_read: no bas or grd file' >&2\nexit 2\n")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work"))
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j)
    files = JobFiles.for_stdout(job.stdout_file)
    runner = (read_json(files.pid) or {}).get("runner_pid")
    if runner:
        await _until(lambda: not _alive(runner), timeout=10)
    text = files.stderr.read_text()
    assert text.rstrip().endswith("no bas or grd file"), text[-300:]
    assert "Warning" not in text, text[-300:]
    assert files.runner_log.exists()  # the supervisor writes there instead


# --- exit codes the tool lists as OK (#342) -------------------------------

_SHYPARTS_NOTE = (
    "echo ' conectivity errors in domains:            2           0'\n"
    "echo ' (errors can be ignored)'\n"
)


def test_exit_ok_is_the_one_rule_for_a_listed_exit_code():
    from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper, exit_ok

    assert exit_ok("shyparts", 0) and exit_ok("shyparts", 9)
    assert not exit_ok("shyparts", 7) and not exit_ok("shyparts", 1)
    assert not exit_ok("shypre", 9) and exit_ok("shypre", 0)
    assert not exit_ok("shypre", None) and not exit_ok("shyparts", None)
    assert not exit_ok("not_a_tool", 9) and exit_ok("not_a_tool", 0)
    # It reads the wrapper's table, not a copy of it.
    for tool, codes in ShyfemWrapper.OK_EXIT_CODES.items():
        assert all(exit_ok(tool, c) for c in codes)


@pytest.mark.asyncio
async def test_a_watched_shyparts_job_ends_completed_on_exit_9(db, shyfem_dir, tmp_path):
    _tool(shyfem_dir, _SHYPARTS_NOTE + "echo parted > partition.4.txt\nexit 9\n", "shyparts")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work", "shyparts"))
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j)

    assert job.status == JobStatus.COMPLETED
    assert job.return_code == 9
    assert not job.error_message
    row = await _ended_row(job_id)
    assert row["status"] == JobStatus.COMPLETED
    assert row["return_code"] == 9
    assert [Path(p).name for p in row["output_files"]] == ["partition.4.txt"]


@pytest.mark.asyncio
async def test_shyparts_exit_9_ends_completed_with_no_worker_watching(
    db, shyfem_dir, tmp_path, groups
):
    pidfile = tmp_path / "tool.pid"
    _tool(
        shyfem_dir,
        f"echo $$ > '{pidfile}'\nsleep 1\n"
        + _SHYPARTS_NOTE
        + "echo parted > partition.4.txt\nexit 9\n",
        "shyparts",
    )
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work", "shyparts"))
    pid = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(pid))
    await _stop_watching(queue, job_id)

    row = await _until(lambda: (r := _row(job_id)) and r["status"] != JobStatus.RUNNING and r)
    assert row["status"] == JobStatus.COMPLETED
    assert row["return_code"] == 9
    assert not row["error_message"]


@pytest.mark.asyncio
async def test_shyparts_exit_9_with_a_fatal_stop_still_fails(db, shyfem_dir, tmp_path):
    """Guard (passes before and after): judging with 0 still reads the output."""
    _tool(
        shyfem_dir,
        _SHYPARTS_NOTE + "echo 'STOP error stop x' >&2\nexit 9\n",
        "shyparts",
    )
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work", "shyparts"))
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j)

    assert job.status == JobStatus.FAILED
    assert job.return_code == 9
    assert (await _ended_row(job_id))["status"] == JobStatus.FAILED


@pytest.mark.asyncio
async def test_another_tool_exiting_9_still_fails(db, shyfem_dir, tmp_path):
    """Guard (passes before and after): only shyparts lists 9."""
    _tool(shyfem_dir, _SHYPARTS_NOTE + "exit 9\n", "shypre")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(tmp_path / "work", "shypre"))
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j)

    assert job.status == JobStatus.FAILED
    assert job.return_code == 9
    assert (await _ended_row(job_id))["status"] == JobStatus.FAILED


# --- TOOL-2: the tool limit on the supervisor path -------------------------


def _limit_tool_runs(monkeypatch, seconds):
    import shyfem_ui.config as cfg

    # Both set, "none" for off, so that a .env cannot change them; the
    # supervisor inherits this environment.
    monkeypatch.setenv("SHYFEM_UI_COMMAND_TIMEOUT_SECONDS", "none")
    monkeypatch.setenv("SHYFEM_UI_TOOL_TIMEOUT_SECONDS", str(seconds))
    monkeypatch.setattr(cfg, "_config", None)


@pytest.mark.asyncio
async def test_a_tool_job_is_stopped_at_the_tool_limit(
    db, shyfem_dir, tmp_path, monkeypatch, groups
):
    _limit_tool_runs(monkeypatch, 1)
    work = tmp_path / "work"
    _tool(shyfem_dir, f'echo $$ > "{tmp_path}/tool.pid"\nexec sleep 30\n', name="shybas")
    queue = _queue(shyfem_dir)
    job_id = await queue.submit(_spec(work, "shybas"))
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j, timeout=15)

    assert job.status == JobStatus.FAILED
    assert "timed out" in (job.error_message or "").lower()
    assert read_json(JobFiles.for_stdout(job.stdout_file).spec)["timeout"] == 1
    pid = int((tmp_path / "tool.pid").read_text())
    groups.append(pid)
    assert not _alive(pid)
    row = await _ended_row(job_id)
    assert row["status"] == JobStatus.FAILED
    assert "timed out after 1s" in row["error_message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("solver, exe", [("sparskit", "shyfem"), ("petsc", "shyfem-petsc")])
async def test_a_model_job_has_no_tool_limit(
    db, shyfem_dir, tmp_path, monkeypatch, groups, solver, exe
):
    _limit_tool_runs(monkeypatch, 1)
    _tool(shyfem_dir, "sleep 2\necho done\nexit 0\n", name=exe)
    queue = _queue(shyfem_dir)
    spec = JobSpec(
        name="model",
        tool_name="shyfem",
        args=["run.str"],
        working_dir=tmp_path / "work",
        metadata={"solver": solver},
    )
    job_id = await queue.submit(spec)
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j, timeout=20)

    assert read_json(JobFiles.for_stdout(job.stdout_file).spec)["timeout"] is None
    assert "timed out" not in (job.error_message or "").lower()
    assert job.return_code == 0
    row = await _ended_row(job_id)
    assert "timed out" not in (row["error_message"] or "").lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("limit, shown", [(3600, "timed out after 3600s"), (None, "timed out")])
async def test_new_worker_reports_a_timeout_nobody_recorded(db, tmp_path, limit, shown):
    """The supervisor stopped a tool at its limit, wrote its exit record and
    died before ending the row: the new worker's message has no 'None'."""
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    work = tmp_path / "work"
    work.mkdir()
    job_id = "11111111-2222-3333-4444-666666666666"
    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    files.stdout.write_text("")
    spec = {
        "job_id": job_id,
        "cmd": ["shybas"],
        "cwd": str(work),
        "stdout_file": str(files.stdout),
        "tool_name": "shybas",
        "before_snapshot": {},
    }
    if limit is not None:
        spec["timeout"] = limit
    write_json_atomic(files.spec, spec)
    write_json_atomic(files.pid, {"runner_pid": 999999999, "pgid": 999999999})
    write_json_atomic(files.exit, {"return_code": -15, "timed_out": True})
    with db_session() as s:
        s.add(
            Job(
                job_uuid=job_id,
                name="j",
                job_type="shybas",
                working_dir=str(work),
                status=JobStatus.RUNNING,
                stdout_file=str(files.stdout),
            )
        )

    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2)
    job = await queue.get_status(job_id)

    assert job.status == JobStatus.FAILED
    assert shown in job.error_message
    assert "None" not in job.error_message


# --- a record the supervisor or the worker cannot write (SVC-2/3/4 of the
# 2026-12-15 review). The failures are injected where the write happens; each
# test checks that the injection fired. ---------------------------------------


def _row_for(job_id: str, work: Path, status=JobStatus.RUNNING) -> None:
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    work.mkdir(parents=True, exist_ok=True)
    with db_session() as s:
        s.add(
            Job(
                job_uuid=job_id,
                name=job_id,
                job_type="shypre",
                command="",
                working_dir=str(work),
                status=status,
            )
        )


@pytest.fixture
def runner(monkeypatch, groups):
    """``job_runner`` run in this process, as probe3 of the review did: its
    SIGTERM handler and cancel flag are put back after the test, and every
    tool group it starts is recorded in ``groups`` (killed after the test)."""
    import subprocess

    import shyfem_ui.job_runner as jr

    monkeypatch.setattr(jr, "_stop_requested", False)
    handler = signal.getsignal(signal.SIGTERM)
    real_popen = subprocess.Popen

    class Popen(real_popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            groups.append(self.pid)  # start_new_session: pid is the group id

    monkeypatch.setattr(jr.subprocess, "Popen", Popen)
    yield jr
    signal.signal(signal.SIGTERM, handler)


def _run_supervisor(jr, monkeypatch, job_id: str, work: Path, script: str, cmd=None) -> int:
    import io
    import json

    spec = {
        "job_id": job_id,
        "cmd": cmd or ["/bin/sh", "-c", script],
        "cwd": str(work),
        "stdout_file": str(work / f"{job_id}.stdout"),
        "tool_name": "shypre",
        "timeout": None,
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(spec)))
    return jr.main(["job_runner", job_id])


def _failing_write(jr, monkeypatch, suffix: str, wait_for: Path | None = None) -> list[str]:
    """write_json_atomic raises ENOSPC for the record ending in ``suffix``,
    after ``wait_for`` exists if given (so the tool has started its own
    children by then)."""
    import errno

    fired: list[str] = []
    real = jr.write_json_atomic

    def write(path, data):
        if str(path).endswith(suffix):
            deadline = time.monotonic() + 10
            while wait_for is not None and not wait_for.exists():
                assert time.monotonic() < deadline, f"{wait_for} never appeared"
                time.sleep(0.02)
            fired.append(str(path))
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return real(path, data)

    monkeypatch.setattr(jr, "write_json_atomic", write)
    return fired


def test_a_failed_pid_record_stops_the_tool_before_the_supervisor_ends(
    db, tmp_path, monkeypatch, runner, groups
):
    """SVC-3: the tool was started, then the pid record could not be written;
    the supervisor recorded FAILED and returned while the tool ran on in its
    own group, watched by nobody and beyond any cancel."""
    work = tmp_path / "work"
    _row_for("svc3-pid", work)
    child = work / "child.pid"
    fired = _failing_write(runner, monkeypatch, ".pid", wait_for=child)
    marker = work / "finished"

    # The tool's work runs in a child of the group leader, as mpirun's ranks
    # do: killing the leader alone would leave it running.
    script = f"(sleep 2; : > {marker}) & echo $! > {child}; wait"
    rc = _run_supervisor(runner, monkeypatch, "svc3-pid", work, script)

    assert fired, "the pid record write did not fail"
    assert rc == 1
    assert groups and not _alive(groups[0]), "the tool outlived its supervisor"
    time.sleep(2.5)
    assert not marker.exists(), "a member of the tool's group ran on"
    assert not _alive(_read_pid(child))
    row = _row("svc3-pid")
    assert row["status"] == JobStatus.FAILED
    assert "No space left on device" in row["error_message"]
    assert fired[0] not in row["error_message"]  # a server path stays in the log


def test_a_failed_exit_record_still_records_the_real_end(db, tmp_path, monkeypatch, runner):
    """SVC-3: the tool ended well, but the exit record (for a later worker)
    could not be written: the run was recorded 'Job runner failed'."""
    work = tmp_path / "work"
    _row_for("svc3-exit", work)
    fired = _failing_write(runner, monkeypatch, ".exit")

    rc = _run_supervisor(runner, monkeypatch, "svc3-exit", work, "echo done; exit 0")

    assert fired, "the exit record write did not fail"
    assert rc == 0
    row = _row("svc3-exit")
    assert row["status"] == JobStatus.COMPLETED, row
    assert row["return_code"] == 0


def test_a_failed_end_record_is_left_for_a_worker_not_called_a_runner_failure(
    db, tmp_path, monkeypatch, runner
):
    """SVC-3: recording the end in the database failed once (locked, full).
    That is not 'the job could not be run': the row stays active for a worker
    to end from the exit record, which is on disk."""
    from sqlalchemy.exc import OperationalError

    work = tmp_path / "work"
    _row_for("svc3-row", work)
    calls = []
    real = runner.finalize_job_row

    def finalize(*args, **kwargs):
        calls.append(args[1])
        if len(calls) == 1:
            raise OperationalError("UPDATE jobs", {}, Exception("database is locked"))
        return real(*args, **kwargs)

    monkeypatch.setattr(runner, "finalize_job_row", finalize)

    rc = _run_supervisor(runner, monkeypatch, "svc3-row", work, "echo done; exit 0")

    assert calls[:1] == [JobStatus.COMPLETED], "the end record was not attempted"
    assert rc == 0
    assert _row("svc3-row")["status"] == JobStatus.RUNNING  # no 'Job runner failed'
    files = JobFiles.for_stdout(work / "svc3-row.stdout")
    assert read_json(files.exit)["return_code"] == 0


@pytest.mark.parametrize("where", ["result_fields", "finalize_job_row"])
def test_a_fault_recording_the_end_is_still_a_runner_failure(
    db, tmp_path, monkeypatch, runner, where
):
    """Only a database error of the end's write is left for a worker. A fault
    of this process (reading the results, or a non-database error in the
    write) is still recorded: a row left RUNNING with no error would be read
    the same way by every later worker."""
    work = tmp_path / "work"
    _row_for("svc3-fault", work)
    real = getattr(runner, where)
    calls = []

    def broken(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError("cannot record the results")
        return real(*args, **kwargs)

    monkeypatch.setattr(runner, where, broken)

    rc = _run_supervisor(runner, monkeypatch, "svc3-fault", work, "exit 0")

    assert calls, "the fault was not injected"
    assert rc == 1
    row = _row("svc3-fault")
    assert row["status"] == JobStatus.FAILED
    assert row["error_message"] == "Job runner failed: cannot record the results"


def test_a_missing_tool_is_still_named_in_the_error(db, tmp_path, monkeypatch, runner):
    """Only the names of the job's own records (in the server's state folder)
    are kept out of the error; a missing program is named."""
    work = tmp_path / "work"
    _row_for("svc3-tool", work)
    tool = str(tmp_path / "no_such_tool")

    rc = _run_supervisor(runner, monkeypatch, "svc3-tool", work, "", cmd=[tool])

    assert rc == 1
    assert tool in _row("svc3-tool")["error_message"]


_TERMINAL = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}


def _no_row_writes(monkeypatch, tmp_path) -> list:
    """Neither the supervisor nor this worker can write the job's end: the
    supervisor (started after this) gets a database it cannot open, and this
    worker's end writes raise. Returns the worker's attempts."""
    from sqlalchemy.exc import OperationalError

    import shyfem_ui.services.job_local as jl

    monkeypatch.setenv("SHYFEM_UI_DATABASE_URL", f"sqlite:///{tmp_path / 'gone' / 'x.db'}")
    attempts = []

    def full(job_id, status, **kwargs):
        attempts.append(status)
        raise OperationalError("UPDATE jobs", {}, Exception("database or disk is full"))

    monkeypatch.setattr(jl, "finalize_job_row", full)
    return attempts


def _events(queue: LocalJobQueue) -> list:
    seen = []
    queue.add_event_callback("t", lambda e: e.kind == "status" and seen.append(e.status))
    return seen


@pytest.mark.asyncio
async def test_an_end_nobody_could_record_is_not_put_back_to_running(
    db, shyfem_dir, tmp_path, monkeypatch, groups
):
    """SVC-2: the run ended, but neither the supervisor nor the worker could
    write the end. The worker read the row back (still RUNNING) and put
    RUNNING on a job it had just seen end: no task, no end event, counted
    active until the worker restarted."""
    _tool(shyfem_dir, "echo ok\nexit 0\n")
    queue = _queue(shyfem_dir)
    events = _events(queue)
    attempts = _no_row_writes(monkeypatch, tmp_path)

    job_id = await queue.submit(_spec(tmp_path / "work"))
    # The end event follows the failed write and the read-back of the row.
    await _until(lambda: attempts and [s for s in events if s in _TERMINAL])

    assert attempts == [JobStatus.COMPLETED], "the worker's end write did not fail"
    assert _row(job_id)["status"] in ACTIVE_STATUSES  # nobody recorded it
    job = queue._jobs[job_id]
    assert job.status == JobStatus.COMPLETED
    assert queue.active_job_count == 0
    assert [s for s in events if s in _TERMINAL] == [JobStatus.COMPLETED]


@pytest.mark.asyncio
async def test_a_cancel_nobody_could_record_still_reports_the_cancel(
    db, shyfem_dir, tmp_path, monkeypatch, groups
):
    """SVC-2: the user's cancel stopped the tool, but its end could not be
    written; cancel() answered False ("Failed to cancel") and the job stayed
    RUNNING in memory."""
    pid_file = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > {pid_file}\nsleep 30\n")
    queue = _queue(shyfem_dir)
    events = _events(queue)
    attempts = _no_row_writes(monkeypatch, tmp_path)

    job_id = await queue.submit(_spec(tmp_path / "work"))
    tool = await _until(lambda: _read_pid(pid_file))
    groups.append(tool)

    assert await queue.cancel(job_id) is True
    assert attempts and set(attempts) == {JobStatus.CANCELLED}
    await _until(lambda: not _alive(tool), timeout=10)
    job = queue._jobs[job_id]
    assert job.status == JobStatus.CANCELLED
    assert job_id not in queue._tasks
    assert queue.active_job_count == 0
    assert [s for s in events if s in _TERMINAL] == [JobStatus.CANCELLED]


@pytest.mark.asyncio
async def test_a_failed_orphan_commit_still_watches_the_running_job(
    db, shyfem_dir, tmp_path, monkeypatch, groups
):
    """SVC-4: the first history load corrects a phantom row and commits the
    correction. When that commit failed, the list of jobs to watch was
    dropped: a job still running under its supervisor got no watcher, and
    the worker showed it RUNNING for good after it ended."""
    from sqlalchemy.orm import Session

    pid_file = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > {pid_file}\nsleep 3\necho ok\nexit 0\n")
    first = _queue(shyfem_dir)
    job_id = await first.submit(_spec(tmp_path / "work"))
    groups.append(await _until(lambda: _read_pid(pid_file)))
    files = JobFiles.for_stdout(first._jobs[job_id].stdout_file)
    await _until(lambda: read_json(files.pid))
    await _stop_watching(first, job_id)  # that worker stops; the tool runs on
    _row_for("phantom", tmp_path / "gone")  # left active by an older process

    fired = []
    real_commit = Session.commit

    def commit(self):
        if not fired:
            fired.append(True)
            raise OSError(28, "No space left on device")
        return real_commit(self)

    monkeypatch.setattr(Session, "commit", commit)
    second = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=2)
    await second._ensure_history_loaded()

    assert fired, "the history load's commit did not fail"
    assert job_id in second._tasks, "the running job got no watcher"
    job = await _until(lambda: (j := second._jobs[job_id]) and not j.is_active and j)
    assert job.status == JobStatus.COMPLETED
    assert second.active_job_count == 0
    assert _row("phantom")["status"] in ACTIVE_STATUSES  # its correction waits


@pytest.mark.asyncio
async def test_an_end_found_at_load_that_cannot_be_recorded_still_ends_in_memory(
    db, tmp_path, monkeypatch
):
    """SVC-4 (the same load): a job that ended while no worker watched is
    recorded from its exit record. When that write failed, the load stopped
    and the job stayed active in memory, with no task to end it."""
    from sqlalchemy.exc import OperationalError

    import shyfem_ui.services.job_local as jl

    job_id, _ = _active_row_with_exit(tmp_path, {"return_code": 0, "timed_out": False})
    attempts = []

    def full(job_id_, status, **kwargs):
        attempts.append(status)
        raise OperationalError("UPDATE jobs", {}, Exception("database or disk is full"))

    monkeypatch.setattr(jl, "finalize_job_row", full)
    notifier = MagicMock()
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=notifier)
    job = await queue.get_status(job_id)

    assert attempts == [JobStatus.COMPLETED], "the end write did not fail"
    notifier.notify_job_success.assert_not_called()  # the load that records it emails
    assert job.status == JobStatus.COMPLETED
    assert job.return_code == 0
    assert queue.active_job_count == 0
    assert _row(job_id)["status"] in ACTIVE_STATUSES  # the next load records it


@pytest.mark.asyncio
async def test_an_end_the_supervisor_recorded_during_the_load_is_read_back(db, tmp_path):
    """The load lost the race for the end to the supervisor and kept the row
    as it had read it, RUNNING, with no task to end it."""
    from shyfem_ui.services.job_detached import finalize_job_row

    job_id, _ = _active_row_with_exit(tmp_path, {"return_code": 0, "timed_out": False})
    real_reconcile = LocalJobQueue._reconcile_active_row

    def reconcile_then_supervisor_wins(self, row):
        outcome = real_reconcile(self, row)
        assert finalize_job_row(row.job_uuid, JobStatus.COMPLETED, return_code=0)
        return outcome

    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2)
    queue._reconcile_active_row = reconcile_then_supervisor_wins.__get__(queue)
    job = await queue.get_status(job_id)

    assert job.status == JobStatus.COMPLETED
    assert queue.active_job_count == 0


@pytest.mark.asyncio
async def test_a_failed_orphan_commit_still_records_an_end_found_at_load(db, tmp_path, monkeypatch):
    """SVC-4: the commit of the phantom rows' correction fails, in the same
    load that finds a job ended while no worker watched: that end is still
    recorded and emailed; only the correction waits for the next load."""
    from sqlalchemy.orm import Session

    job_id, _ = _active_row_with_exit(tmp_path, {"return_code": 0, "timed_out": False})
    _row_for("phantom", tmp_path / "gone")  # left active by an older process
    fired = []
    real_commit = Session.commit

    def commit(self):
        if not fired:
            fired.append(True)
            raise OSError(28, "No space left on device")
        return real_commit(self)

    monkeypatch.setattr(Session, "commit", commit)
    notifier = MagicMock()
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=notifier)
    job = await queue.get_status(job_id)

    assert fired, "the history load's commit did not fail"
    assert _row("phantom")["status"] in ACTIVE_STATUSES  # it was the correction's commit
    assert job.status == JobStatus.COMPLETED
    assert _row(job_id)["status"] == JobStatus.COMPLETED
    notifier.notify_job_success.assert_called_once()


@pytest.mark.asyncio
async def test_an_end_recorded_at_load_but_not_read_back_ends_and_is_emailed(
    db, tmp_path, monkeypatch
):
    """The load writes an end it found, then cannot read the row back: the
    job ends in memory from the exit record, and the load that wrote the end
    sends its one email."""
    from sqlalchemy.exc import OperationalError

    import shyfem_ui.services.job_local as jl

    job_id, _ = _active_row_with_exit(tmp_path, {"return_code": 0, "timed_out": False})
    real_load = jl.load_job_info
    fired = []

    def load(jid):
        if jid == job_id and not fired:
            fired.append(jid)
            raise OperationalError("SELECT jobs", {}, Exception("database is locked"))
        return real_load(jid)

    monkeypatch.setattr(jl, "load_job_info", load)
    notifier = MagicMock()
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=notifier)
    job = await queue.get_status(job_id)

    assert fired, "the read-back did not fail"
    assert job.status == JobStatus.COMPLETED
    assert job.return_code == 0
    assert queue.active_job_count == 0
    assert _row(job_id)["status"] == JobStatus.COMPLETED
    notifier.notify_job_success.assert_called_once()


def test_an_unusable_state_folder_is_not_named_in_the_error(db, tmp_path, monkeypatch, runner):
    """The server's job state folder cannot be made: the error gives the
    reason, not the folder (the user cannot see it)."""
    import shyfem_ui.config as cfg

    blocker = tmp_path / "blocker"
    blocker.write_text("")
    state = blocker / "job_state"
    monkeypatch.setenv("SHYFEM_UI_JOB_STATE_DIR", str(state))
    monkeypatch.setattr(cfg, "_config", None)
    work = tmp_path / "work"
    _row_for("svc3-state", work)

    rc = _run_supervisor(runner, monkeypatch, "svc3-state", work, "exit 0")

    assert rc == 1
    message = _row("svc3-state")["error_message"]
    assert message.startswith("Job runner failed: "), message
    assert str(blocker) not in message


# --- from the CodeRabbit review of #541: regressions of the first version ---


@pytest.mark.asyncio
async def test_a_cancel_recorded_while_the_tool_ends_on_its_own_stands(
    db, shyfem_dir, tmp_path, groups
):
    """The cancel's record wins, and meanwhile the tool ends on its own: the
    job's task puts COMPLETED on the job in memory before cancel() resumes.
    cancel() then answered False ("Failed to cancel job") and announced
    COMPLETED, while the row holds the cancel. Both writes are held in their
    threads, so the order does not depend on the machine's load."""
    release = tmp_path / "release"
    pid_file = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > {pid_file}\nwhile [ ! -e {release} ]; do sleep 0.05; done\n")
    queue = _queue(shyfem_dir)
    events = _events(queue)
    finalize_row, adopt_row = queue._finalize_row, queue._adopt_row
    cancel_returned, adopted = threading.Event(), threading.Event()
    calls = []

    def held_finalize_row(job):
        calls.append(job.status)
        if len(calls) == 1:  # the cancel's record
            won = finalize_row(job)
            release.touch()  # the tool ends on its own now
            deadline = time.monotonic() + 30
            while job.id in queue._tasks and time.monotonic() < deadline:
                time.sleep(0.02)  # until its task has seen the end
            return won
        cancel_returned.wait(30)  # the task's own record, after cancel() returned
        return finalize_row(job)

    def adopt_and_tell(job):
        try:
            return adopt_row(job)
        finally:
            adopted.set()

    queue._finalize_row = held_finalize_row
    queue._adopt_row = adopt_and_tell
    try:
        job_id = await queue.submit(_spec(tmp_path / "work"))
        groups.append(await _until(lambda: _read_pid(pid_file)))
        cancelled = await queue.cancel(job_id)
    finally:
        cancel_returned.set()
        release.touch()
    await _until(adopted.is_set)

    assert calls[:1] == [JobStatus.CANCELLED] and len(calls) == 2
    assert cancelled is True
    assert _row(job_id)["status"] == JobStatus.CANCELLED
    job = queue._jobs[job_id]
    assert (job.status, job.error_message) == (JobStatus.CANCELLED, "Job was cancelled")
    assert [s for s in events if s in _TERMINAL] == [JobStatus.CANCELLED]
    assert job_id not in queue._tasks and queue.active_job_count == 0


def test_a_path_that_cannot_be_judged_still_records_the_failure(db, tmp_path, monkeypatch, runner):
    """Judging the failing path raised (Path.resolve raises RuntimeError on a
    symlink loop up to Python 3.12): the row was left RUNNING, with no error."""
    work = tmp_path / "work"
    _row_for("svc3-loop", work)
    tool = tmp_path / "loop" / "tool"
    real_resolve = Path.resolve
    judged = []

    def resolve(self, *args, **kwargs):
        if "loop" in self.parts:
            judged.append(self)
            raise RuntimeError(f"Symlink loop from {self}")
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)

    rc = _run_supervisor(runner, monkeypatch, "svc3-loop", work, "", cmd=[str(tool)])

    assert judged, "the path was not judged"
    assert rc == 1
    row = _row("svc3-loop")
    assert row["status"] == JobStatus.FAILED
    assert row["error_message"] == "Job runner failed: No such file or directory"


@pytest.mark.asyncio
async def test_retention_keeps_a_job_whose_end_is_not_recorded(db, tmp_path, monkeypatch):
    """An old job ended while nobody watched, and its end cannot be written:
    it is ended in memory only. The retention pass removed its exit record
    and its row, so no later load could record the end."""
    from datetime import datetime, timedelta

    from sqlalchemy.exc import OperationalError

    import shyfem_ui.services.job_local as jl
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    job_id, files = _active_row_with_exit(tmp_path, {"return_code": 0, "timed_out": False})
    with db_session() as s:
        s.query(Job).filter(Job.job_uuid == job_id).update(
            {Job.created_at: datetime.now() - timedelta(days=10)}
        )
    real = jl.finalize_job_row
    attempts = []

    def full(*args, **kwargs):
        attempts.append(args[1])
        raise OperationalError("UPDATE jobs", {}, Exception("database or disk is full"))

    monkeypatch.setattr(jl, "finalize_job_row", full)
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2)
    assert (await queue.get_status(job_id)).status == JobStatus.COMPLETED
    assert attempts, "the end write did not fail"

    await queue.cleanup_old_jobs(days=7)

    assert job_id in queue._jobs
    assert files.exit.exists() and files.stdout.exists()
    assert _row(job_id)["status"] in ACTIVE_STATUSES
    monkeypatch.setattr(jl, "finalize_job_row", real)  # the disk has room again
    later = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2)
    assert (await later.get_status(job_id)).status == JobStatus.COMPLETED
    assert _row(job_id)["status"] == JobStatus.COMPLETED
