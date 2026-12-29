"""#415, #411: a record writes what its caller decided; a cancel finishes what it began.

The local queue writes a job's row in a worker thread (``asyncio.to_thread``).
A record that read the shared job there wrote whatever the event loop had done
to the job meanwhile, under its caller's name: a run that ended on its own while
a cancel's record waited for its thread had its end written as the cancel's, and
a job that completed kept the cancel's message. A cancel whose caller was cut (a
closed tab: Shiny cancels a session's effects at their await) while its record
was written left the tool running and announced no end.

Each record is held in its thread by an event, so every order below happens the
same way on every machine. The runs are faked: no supervisor writes a row.
"""

import asyncio
import threading
import time

import pytest

from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobSpec, JobStatus
from shyfem_ui.services.shyfem_wrapper import CommandResult

CANCELLED = (JobStatus.CANCELLED, "Job was cancelled", None)
TERMINAL = (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED)


@pytest.fixture
def db(tmp_path, monkeypatch):
    """A scratch database with the jobs table."""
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


async def _until(predicate, timeout: float = 15.0, step: float = 0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(step)
    raise AssertionError("condition not met in time")


class Hold:
    """Holds the listed calls of one method of a queue in their thread.

    Calls are counted from 0 in the order they reach the method. A held call
    waits for ``let(n)``; the others run at once.
    """

    def __init__(self, queue: LocalJobQueue, name: str, *held: int):
        self._real = getattr(queue, name)
        self._go = {n: threading.Event() for n in held}
        self._lock = threading.Lock()
        self._reached = 0
        self._done: list[threading.Event] = []
        setattr(queue, name, self._call)

    def _call(self, *args, **kwargs):
        with self._lock:
            n = self._reached
            self._done.append(threading.Event())
            self._reached += 1
        try:
            if n in self._go:
                assert self._go[n].wait(30), f"call {n} was never let go"
            return self._real(*args, **kwargs)
        finally:
            self._done[n].set()

    async def reached(self, n: int) -> None:
        await _until(lambda: self._reached > n)

    async def let(self, n: int) -> None:
        self._go[n].set()
        await _until(lambda: self._done[n].is_set())


class Run:
    """A run of the job's tool that ends when the test says so."""

    def __init__(self, queue: LocalJobQueue):
        self.calls = 0
        self.stopped = False  # cancelled before it ended
        self.started = asyncio.Event()
        self._end: asyncio.Future | None = None
        queue.wrapper.run_command = self._run

    async def _run(self, *args, **kwargs):
        self.calls += 1
        self._end = asyncio.get_running_loop().create_future()
        self.started.set()
        try:
            return await self._end
        except asyncio.CancelledError:
            self.stopped = True
            raise

    def end(self, ok: bool) -> None:
        self._end.set_result(
            CommandResult(
                success=ok,
                return_code=0 if ok else 1,
                stdout="",
                stderr="",
                command="shypre",
                working_dir=".",
                reason="" if ok else "boom",
            )
        )


def _queue(tmp_path) -> LocalJobQueue:
    shyfem_dir = tmp_path / "shyfem"
    (shyfem_dir / "bin").mkdir(parents=True, exist_ok=True)
    q = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=1)
    q._history_loaded = True  # fresh DB; nothing to load
    return q


def _spec(tmp_path, **metadata) -> JobSpec:
    return JobSpec(
        name="t", tool_name="shypre", args=[], working_dir=tmp_path / "work", metadata=metadata
    )


class Mails(list):
    """The emails the queue's notification service is asked to send, as
    (status, message): what the real send_completion_notification passes on."""

    def notify_job_success(self, user: dict, job: dict) -> None:
        self.append((JobStatus.COMPLETED, job["stderr"] or None))

    def notify_job_failed(self, user: dict, job: dict) -> None:
        self.append((JobStatus.FAILED, job["stderr"] or None))


def _watch(queue: LocalJobQueue) -> tuple[list, list]:
    """The terminal events the pages are sent, and the emails."""
    events: list[JobStatus] = []
    queue.add_event_callback(
        "test", lambda e: events.append(e.status) if e.status in TERMINAL else None
    )
    queue.notification_service = mails = Mails()
    return events, mails


def _row(job_id: str):
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    with db_session() as s:
        row = s.query(Job).filter(Job.job_uuid == job_id).first()
        return None if row is None else (row.status, row.error_message, row.return_code)


def _memory(queue: LocalJobQueue, job_id: str):
    job = queue._jobs[job_id]
    return (job.status, job.error_message, job.return_code)


def _progress(queue: LocalJobQueue, job_id: str) -> tuple:
    """The progress in the row and in memory."""
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Job

    with db_session() as s:
        row = s.query(Job).filter(Job.job_uuid == job_id).first()
        return (row.progress, queue._jobs[job_id].progress)


async def _running(queue: LocalJobQueue, tmp_path) -> tuple[str, Run, asyncio.Task]:
    run = Run(queue)
    job_id = await queue.submit(_spec(tmp_path))
    await asyncio.wait_for(run.started.wait(), 10)
    return job_id, run, queue._tasks[job_id]


@pytest.mark.asyncio
@pytest.mark.parametrize("ok", [True, False], ids=["completed", "failed"])
async def test_a_cancel_recorded_first_stands_when_the_run_ends_meanwhile(db, tmp_path, ok):
    """Order 2 of #415: the cancel's record waits for its thread, the run ends
    on its own, and the cancel's record lands first. It wrote the run's end
    (COMPLETED with the cancel's message, or FAILED) while memory and the
    event said CANCELLED."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    job_id, run, task = await _running(q, tmp_path)
    records = Hold(q, "_finalize_row", 0, 1)

    cancel = asyncio.create_task(q.cancel(job_id))
    await records.reached(0)  # the cancel's
    run.end(ok)
    await records.reached(1)  # the task's
    await records.let(0)
    await records.let(1)

    assert await cancel is True
    await asyncio.wait({task}, timeout=10)
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    row_progress, memory_progress = _progress(q, job_id)
    assert memory_progress == row_progress  # not the run's 1.0 over a recorded 0.0
    assert events == [JobStatus.CANCELLED]
    assert mails == []


@pytest.mark.asyncio
@pytest.mark.parametrize("ok", [True, False], ids=["completed", "failed"])
async def test_a_run_whose_end_is_recorded_first_keeps_its_own_end(db, tmp_path, ok):
    """Order 3 of #415: as order 2, and the task's own record lands first. The
    job ended as it did, but a completed one kept the cancel's message, in
    the row, in memory and in its email."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    job_id, run, task = await _running(q, tmp_path)
    records = Hold(q, "_finalize_row", 0, 1)

    cancel = asyncio.create_task(q.cancel(job_id))
    await records.reached(0)
    run.end(ok)
    await records.reached(1)
    await records.let(1)
    await records.let(0)

    assert await cancel is False  # it did end on its own
    await asyncio.wait({task}, timeout=10)
    ended = (JobStatus.COMPLETED, None, 0) if ok else (JobStatus.FAILED, "boom", 1)
    assert _row(job_id) == ended
    assert _memory(q, job_id) == ended
    assert events == [ended[0]]
    assert mails == [ended[:2]]


@pytest.mark.asyncio
async def test_a_cancel_during_the_retry_of_a_failed_first_write(db, tmp_path):
    """Order 1 of #415: the row's first write failed, and a cancel lands while
    the QUEUED write, which writes the row again, waits for its thread. That
    write stored the cancel's end and the cancel's record found the row
    ended: cancel() answered False (main now answers from memory)."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    q._persist_new_job = lambda job: None  # the first write fails
    run = Run(q)
    advances = Hold(q, "_advance_row", 0)
    records = Hold(q, "_finalize_row", 0)

    job_id = await q.submit(_spec(tmp_path))
    await advances.reached(0)
    cancel = asyncio.create_task(q.cancel(job_id))
    await records.reached(0)
    await advances.let(0)
    await records.let(0)

    assert await cancel is True
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    assert events == [JobStatus.CANCELLED]
    assert mails == []
    assert run.calls == 0


@pytest.mark.asyncio
async def test_a_write_again_does_not_put_an_active_state_over_an_ended_row(db, tmp_path):
    """The row's first write failed. The QUEUED write found no row and waits to
    write one; the cancel's record writes the end meanwhile. A write that put
    the state its caller decided over whatever row it then found would put
    QUEUED back over the cancel (why #415 asked for more than a snapshot)."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    q._persist_new_job = lambda job: None  # the first write fails
    run = Run(q)
    writes = Hold(q, "_persist_job", 0)

    job_id = await q.submit(_spec(tmp_path))
    await writes.reached(0)  # the QUEUED write's
    assert await q.cancel(job_id) is True  # its record writes the row itself
    await writes.let(0)

    await _until(lambda: job_id not in q._tasks)
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    assert events == [JobStatus.CANCELLED]
    assert mails == []
    assert run.calls == 0


@pytest.mark.asyncio
async def test_a_job_whose_row_cannot_be_written_still_emails_its_end(db, tmp_path):
    """Every write of the job's row breaks its foreign key (its project row is
    gone; #420 point 2 met this). The end's write must not take that failure
    for a row another record wrote: the end is the job's own, and its email
    goes."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    run = Run(q)
    job_id = await q.submit(_spec(tmp_path, project_id=999999))  # no such project
    await asyncio.wait_for(run.started.wait(), 10)
    task = q._tasks[job_id]
    run.end(True)
    await asyncio.wait({task}, timeout=10)

    assert task.done()
    assert _row(job_id) is None
    assert _memory(q, job_id) == (JobStatus.COMPLETED, None, 0)
    assert events == [JobStatus.COMPLETED]
    assert mails == [(JobStatus.COMPLETED, None)]


def test_a_refused_write_whose_row_cannot_be_looked_for_is_not_claimed(
    db, tmp_path, monkeypatch
):
    """The end's write found no row, its insert was refused (IntegrityError),
    and the look for a row another record may have written then failed. The
    write was claimed, and with it the end's email; the error now reaches the
    caller's rule for a failed write: a job whose supervisor started leaves
    the end to it."""
    import shyfem_ui.services.job_local as jl
    from shyfem_ui.services.job_detached import JobFiles

    q = _queue(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    job = jl.JobInfo(
        id="refused",
        name="t",
        tool_name="shypre",
        args=[],
        working_dir=str(work),
        status=JobStatus.COMPLETED,
        stdout_file=str(work / "refused.stdout"),
        metadata={"project_id": 999999},  # no such project: the insert is refused
    )
    assert q._persist_job(job) is True  # refused, and no row: nothing else writes it

    looks = []

    def first_look_only(job_id):
        looks.append(job_id)
        if len(looks) > 1:
            raise OSError("disk I/O error")
        return None

    monkeypatch.setattr(jl, "load_job_info", first_look_only)
    JobFiles.for_stdout(job.stdout_file).pid.write_text("{}")  # its supervisor started
    assert q._finalize_row(job) is False
    assert len(looks) == 2  # the end's look, then the one after the refused insert

    looks.clear()
    looks.append("skip the first")  # every look fails now
    q._persist_new_job(job)  # submit's first write does not raise


@pytest.mark.asyncio
async def test_a_cancel_during_the_first_write(db, tmp_path):
    """A cancel lands while submit's first write waits for its thread: the
    cancel's record writes the row first. The first write must not put
    PENDING back over it."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    run = Run(q)
    firsts = Hold(q, "_persist_new_job", 0)

    submit = asyncio.create_task(q.submit(_spec(tmp_path)))
    await firsts.reached(0)
    (job_id,) = q._jobs
    assert await q.cancel(job_id) is True
    await firsts.let(0)
    assert await submit == job_id

    await _until(lambda: job_id not in q._tasks)
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    assert events == [JobStatus.CANCELLED]
    assert mails == []
    assert run.calls == 0


@pytest.mark.asyncio
async def test_a_cancel_ends_the_row_the_first_write_wrote_meanwhile(db, tmp_path):
    """The cancel's record found no row and waits to write one; submit's first
    write lands meanwhile. The cancel must end that row, not leave it
    PENDING because a row was there when it came to write."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    run = Run(q)
    firsts = Hold(q, "_persist_new_job", 0)
    writes = Hold(q, "_persist_job", 0)  # 0 is the cancel's, 1 the first write's

    submit = asyncio.create_task(q.submit(_spec(tmp_path)))
    await firsts.reached(0)
    (job_id,) = q._jobs
    cancel = asyncio.create_task(q.cancel(job_id))
    await writes.reached(0)
    await firsts.let(0)
    await writes.let(0)

    assert await cancel is True
    assert await submit == job_id
    await _until(lambda: job_id not in q._tasks)
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    assert events == [JobStatus.CANCELLED]
    assert mails == []
    assert run.calls == 0


@pytest.mark.asyncio
async def test_a_cancel_ends_the_row_the_first_write_wrote_before_its_look(
    db, tmp_path, monkeypatch
):
    """The cancel's guarded update found no row; submit's first write lands
    before the cancel looks for the row. The look found an active row and the
    cancel gave up: the row stayed PENDING with no task to end it (found by
    the review of this fix; the first write now writes the state it was
    given, PENDING)."""
    import shyfem_ui.services.job_local as jl

    q = _queue(tmp_path)
    events, mails = _watch(q)
    run = Run(q)
    firsts = Hold(q, "_persist_new_job", 0)

    submit = asyncio.create_task(q.submit(_spec(tmp_path)))
    await firsts.reached(0)
    (job_id,) = q._jobs
    monkeypatch.setattr(jl, "load_job_info", jl.load_job_info)  # restored after the test
    looks = Hold(jl, "load_job_info", 0)  # 0 is the cancel's look
    cancel = asyncio.create_task(q.cancel(job_id))
    await looks.reached(0)
    await firsts.let(0)
    await looks.let(0)

    assert await cancel is True
    assert await submit == job_id
    await _until(lambda: job_id not in q._tasks)
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    assert events == [JobStatus.CANCELLED]
    assert mails == []
    assert run.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("lands", ["before the cancel's record", "after the cancel"])
async def test_a_cancel_during_the_running_write(db, tmp_path, lands):
    """The fourth order of #415 (from the review of #419): a cancel marks the
    job while its RUNNING write waits for its thread. Not run since #416
    passed the state to that write. When that write landed first, the tool
    was launched and then killed, and the cancel was announced before any
    row held it."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    run = Run(q)
    advances = Hold(q, "_advance_row", 1)  # 0 is the QUEUED write
    records = Hold(q, "_finalize_row", 0)

    job_id = await q.submit(_spec(tmp_path))
    task = q._tasks[job_id]
    await advances.reached(1)
    cancel = asyncio.create_task(q.cancel(job_id))
    await records.reached(0)
    if lands == "before the cancel's record":
        await advances.let(1)
        await records.let(0)
    else:
        await records.let(0)
        await _until(cancel.done)
        await advances.let(1)

    assert await cancel is True
    await asyncio.wait({task}, timeout=10)
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    assert events == [JobStatus.CANCELLED]
    assert mails == []
    assert run.calls == 0


@pytest.mark.asyncio
async def test_a_cancel_cut_while_it_records_still_stops_the_tool(db, tmp_path):
    """#411: the caller of cancel() is cut while its record waits for its
    thread. Memory and row said CANCELLED, but the tool ran on to its own end
    and no end was announced; until then the job kept its task, its slot and
    its cancel mark."""
    q = _queue(tmp_path)
    events, mails = _watch(q)
    job_id, run, task = await _running(q, tmp_path)
    records = Hold(q, "_finalize_row", 0)

    cancel = asyncio.create_task(q.cancel(job_id))
    await records.reached(0)
    cancel.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancel
    await records.let(0)

    await _until(lambda: run.stopped, timeout=5)
    await _until(lambda: events and job_id not in q._user_cancelled, timeout=5)
    assert task.done()
    assert job_id not in q._tasks
    assert q._running_count == 0
    assert _row(job_id) == CANCELLED
    assert _memory(q, job_id) == CANCELLED
    assert events == [JobStatus.CANCELLED]
    assert mails == []
