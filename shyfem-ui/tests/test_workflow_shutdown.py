"""SVC-5 (2026-12-15 review): a server that stopped was recorded as a user's
cancel of the workflow it drove.

A workflow is driven by an asyncio task. When the server process stops, its
event loop cancels every task: the step job's watcher then leaves the tool
running (its supervisor records the end), but the driver took the cancel for a
user's, wrote CANCELLED (with no message) and ended. Nobody had cancelled
anything, and the later steps were never started.

A user's Cancel Workflow commits CANCELLED to the row before it awaits
anything, so the driver now takes a cancel for a user's only when the row says
so. On any other cancel it records the stop at once: FAILED, with a message
naming the step, and lets the cancel go on.
"""

import asyncio
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

import shyfem_ui.services.workflow as wfm
from shyfem_ui.db.base import Base
from shyfem_ui.models import project as _p  # noqa: F401 -- register models
from shyfem_ui.models import user as _u  # noqa: F401 -- register models
from shyfem_ui.models import workflow as _wf_model  # noqa: F401 -- register models
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobInfo, JobStatus
from shyfem_ui.services.workflow import (
    SERVER_STOPPED_ERROR,
    StepJobNotStopped,
    WorkflowEngine,
    WorkflowStatus,
    WorkflowStep,
)

from .test_job_detached import _row, _tool, db  # noqa: F401

TWO_STEPS = {
    "name": "Two steps",
    "description": "",
    "steps": [
        WorkflowStep(name="one", tool_name="shybas", args_template=["a.bas"]),
        WorkflowStep(name="two", tool_name="shybas", args_template=["b.bas"]),
    ],
}
STOPPED_IN_ONE = SERVER_STOPPED_ERROR.format(step="one")


@pytest.fixture
def two_steps(monkeypatch):
    monkeypatch.setitem(wfm.WORKFLOW_TEMPLATES, "two_steps", TWO_STEPS)


def _wait_sync(predicate, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def test_a_stopped_server_records_the_workflow_stopped_at_once(
    db, tmp_path, two_steps  # noqa: F811
):
    """The real stop: ``asyncio.run`` returns while step one runs and cancels
    every task left, the driver and the job's watcher, as a stopping server
    process's loop does."""
    shyfem_dir = tmp_path / "shyfem"
    (shyfem_dir / "bin").mkdir(parents=True)
    _tool(shyfem_dir, 'echo "$1" >> started.txt\nsleep 2\n', name="shybas")
    work = tmp_path / "work"
    work.mkdir()
    started = work / "started.txt"

    async def server():
        queue = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=2)
        queue._history_loaded = True  # fresh DB; nothing to load
        engine = WorkflowEngine(job_queue=queue)
        wf_id = await engine.create_workflow("two_steps", working_dir=str(work))
        while not started.exists():
            await asyncio.sleep(0.05)
        return engine, wf_id

    engine, wf_id = asyncio.run(server())

    wf = engine.get_workflow(wf_id)
    assert (wf.status, wf.error_message) == (WorkflowStatus.FAILED, STOPPED_IN_ONE)
    assert wf.completed_at is not None
    job_id = wf.step_job_ids["one"]
    assert _row(job_id)["status"] == JobStatus.RUNNING  # the step's job goes on
    assert engine._polling_tasks == {}

    _wait_sync(lambda: (r := _row(job_id)) and r["status"] == JobStatus.COMPLETED)
    assert WorkflowEngine.reconcile_orphaned_workflows() == 0  # nothing left active
    wf = engine.get_workflow(wf_id)
    assert (wf.status, wf.error_message) == (WorkflowStatus.FAILED, STOPPED_IN_ONE)
    assert started.read_text().split() == ["a.bas"]  # step two never started


# --- the driver's cancel, with a queue whose step job never ends ------------


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield lambda: session
    session.close()


def _held_queue(
    cancel_delay: float = 0.0,
    cancel_error: Exception | None = None,
    ends_during_cancel: bool = False,
):
    """A queue whose step jobs stay RUNNING until cancelled. Its ``cancel``
    marks ``queue.cancelling``, waits ``cancel_delay``, then raises
    ``cancel_error`` or cancels the job. With ``ends_during_cancel`` the job
    completes as the cancel starts, so the cancel finds it ended."""
    jobs: dict[str, JobInfo] = {}

    class Queue:
        cancelling = False

        async def submit(self, spec):
            job_id = f"job-{len(jobs) + 1}"
            jobs[job_id] = JobInfo(
                id=job_id,
                name=spec.name,
                tool_name=spec.tool_name,
                args=spec.args,
                working_dir=str(spec.working_dir),
                status=JobStatus.RUNNING,
                metadata=spec.metadata.copy(),
            )
            return job_id

        async def get_status(self, job_id):
            return jobs.get(job_id)

        async def cancel(self, job_id):
            self.cancelling = True
            if ends_during_cancel:
                jobs[job_id].status = JobStatus.COMPLETED
                jobs[job_id].return_code = 0
            await asyncio.sleep(cancel_delay)
            if cancel_error is not None:
                raise cancel_error
            if jobs[job_id].is_active:
                jobs[job_id].status = JobStatus.CANCELLED
            return True

    queue = Queue()
    queue.jobs = jobs
    return queue


async def _started(session_factory, tmp_path, queue=None):
    queue = queue or _held_queue()
    engine = WorkflowEngine(queue, session_factory=session_factory)
    wf_id = await engine.create_workflow("two_steps", working_dir=tmp_path)
    task = engine._polling_tasks[wf_id]
    while "job-1" not in queue.jobs:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)  # the driver is now waiting for the step job
    return engine, wf_id, task, queue


@pytest.mark.asyncio
async def test_a_cancel_by_the_user_still_ends_the_workflow_cancelled(
    session_factory, tmp_path, two_steps
):
    engine, wf_id, task, queue = await _started(session_factory, tmp_path)
    seen: list[WorkflowStatus] = []
    engine.add_status_callback("t", lambda wf: seen.append(wf.status))

    assert await engine.cancel_workflow(wf_id)
    await asyncio.wait([task], timeout=5)

    assert task.done() and not task.cancelled() and task.exception() is None
    wf = engine.get_workflow(wf_id)
    assert wf.status == WorkflowStatus.CANCELLED
    assert wf.completed_at is not None
    assert seen[-1] == WorkflowStatus.CANCELLED  # the driver's last save told the page
    assert queue.jobs["job-1"].status == JobStatus.CANCELLED
    assert "job-2" not in queue.jobs


@pytest.mark.asyncio
async def test_any_other_cancel_of_the_driver_records_a_stop(session_factory, tmp_path, two_steps):
    engine, wf_id, task, queue = await _started(session_factory, tmp_path)

    task.cancel()  # what a stopping server process's loop does
    await asyncio.wait([task], timeout=5)

    assert task.cancelled()
    wf = engine.get_workflow(wf_id)
    assert (wf.status, wf.error_message) == (WorkflowStatus.FAILED, STOPPED_IN_ONE)
    assert wf.completed_at is not None
    assert wf_id not in engine._polling_tasks
    assert queue.jobs["job-1"].status == JobStatus.RUNNING  # the step job goes on
    assert "job-2" not in queue.jobs


@pytest.mark.asyncio
async def test_a_database_that_fails_at_the_stop_leaves_the_row_for_a_later_start(
    session_factory, tmp_path, two_steps
):
    engine, wf_id, task, _queue = await _started(session_factory, tmp_path)
    broken = {"on": False}

    def factory():
        if broken["on"]:
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return session_factory()

    engine._session_factory = factory
    broken["on"] = True

    task.cancel()
    await asyncio.wait([task], timeout=5)

    assert task.cancelled()  # the cancel goes on, not the database error
    broken["on"] = False
    assert engine.get_workflow(wf_id).status == WorkflowStatus.RUNNING


def test_a_stop_during_cancel_workflow_still_ends_it_cancelled(
    session_factory, tmp_path, two_steps
):
    """The server stops while Cancel Workflow waits for the step job's cancel:
    the workflow was already recorded CANCELLED, so it stays so."""
    queue = _held_queue(cancel_delay=5)

    async def server():
        engine, wf_id, _task, _q = await _started(session_factory, tmp_path, queue)
        asyncio.ensure_future(asyncio.shield(engine.cancel_workflow(wf_id)))
        while not queue.cancelling:
            await asyncio.sleep(0.01)
        return engine, wf_id

    engine, wf_id = asyncio.run(server())

    wf = engine.get_workflow(wf_id)
    assert (wf.status, wf.error_message) == (WorkflowStatus.CANCELLED, None)
    assert wf.completed_at is not None
    assert "job-2" not in queue.jobs


@pytest.mark.asyncio
async def test_a_failed_job_cancel_still_ends_the_workflow_and_its_driver(
    session_factory, tmp_path, two_steps
):
    queue = _held_queue(cancel_error=RuntimeError("queue unreachable"))
    engine, wf_id, task, _q = await _started(session_factory, tmp_path, queue)

    with pytest.raises(StepJobNotStopped) as raised:
        await engine.cancel_workflow(wf_id)
    await asyncio.wait([task], timeout=5)

    # What the Run page shows: the workflow is cancelled, the job is not.
    assert str(raised.value) == (
        "The workflow was cancelled, but stopping its running step's job failed "
        "(queue unreachable); the job may still be running. Cancel it from the job list."
    )
    assert isinstance(raised.value.__cause__, RuntimeError)
    assert task.done()
    assert engine.get_workflow(wf_id).status == WorkflowStatus.CANCELLED
    assert queue.jobs["job-1"].status == JobStatus.RUNNING  # the job's cancel failed


def test_an_error_with_no_text_is_named_by_its_type():
    assert "failed (TimeoutError);" in str(StepJobNotStopped(TimeoutError()))


def test_the_run_page_shows_why_a_cancel_left_the_job_running():
    """The page's Cancel Workflow handler shows StepJobNotStopped's own text,
    and catches it before its generic "Cancel failed" handler."""
    import ast
    import inspect

    from shyfem_ui.pages import run

    tree = ast.parse(inspect.getsource(run))
    handler = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_cancel_workflow"
    )
    tries = [
        n
        for n in ast.walk(handler)
        if isinstance(n, ast.Try) and any("cancel_workflow" in ast.unparse(b) for b in n.body)
    ]
    assert len(tries) == 1
    caught = [ast.unparse(h.type) for h in tries[0].handlers]
    assert caught[:2] == ["StepJobNotStopped", "Exception"]
    assert "ui.notification_show(str(e)" in ast.unparse(tries[0].handlers[0])


@pytest.mark.asyncio
async def test_a_user_cancel_whose_row_the_driver_cannot_read_has_no_stop_message(
    session_factory, tmp_path, two_steps, monkeypatch
):
    engine, wf_id, task, _queue = await _started(session_factory, tmp_path)
    monkeypatch.setattr(engine, "_cancelled_by_user", lambda _wf_id: False)  # the read failed

    assert await engine.cancel_workflow(wf_id)
    await asyncio.wait([task], timeout=5)

    wf = engine.get_workflow(wf_id)
    assert (wf.status, wf.error_message) == (WorkflowStatus.CANCELLED, None)


@pytest.mark.asyncio
async def test_the_stop_message_never_reaches_a_cancelled_row(
    session_factory, tmp_path, two_steps, monkeypatch
):
    """As above, and no save after the stop's own succeeds: the stop message
    is dropped in the save that keeps CANCELLED, not by a later one."""
    engine, wf_id, task, _queue = await _started(session_factory, tmp_path)
    monkeypatch.setattr(engine, "_cancelled_by_user", lambda _wf_id: False)  # the read failed
    real_save = engine._save_instance
    stop_saves = []

    def save(wf, **kwargs):
        if wf.status == WorkflowStatus.FAILED or stop_saves:
            stop_saves.append(wf.status)
            if len(stop_saves) > 1:
                raise OperationalError("UPDATE", {}, Exception("database is locked"))
        return real_save(wf, **kwargs)

    monkeypatch.setattr(engine, "_save_instance", save)

    assert await engine.cancel_workflow(wf_id)
    await asyncio.wait([task], timeout=5)

    wf = engine.get_workflow(wf_id)
    assert (wf.status, wf.error_message) == (WorkflowStatus.CANCELLED, None)
    assert stop_saves == [WorkflowStatus.FAILED]


@pytest.mark.asyncio
async def test_a_step_that_ends_during_cancel_workflow_starts_no_next_step(
    session_factory, tmp_path, two_steps, monkeypatch
):
    """The step's job completes while Cancel Workflow waits for its cancel:
    the driver sees it end, and must not start the next step."""
    orig_wait = WorkflowEngine._wait_for_job

    async def fast_wait(self, job_id, poll_interval=2.0):
        return await orig_wait(self, job_id, poll_interval=0.01)

    monkeypatch.setattr(WorkflowEngine, "_wait_for_job", fast_wait)
    queue = _held_queue(cancel_delay=0.5, ends_during_cancel=True)
    engine, wf_id, task, _q = await _started(session_factory, tmp_path, queue)

    assert await engine.cancel_workflow(wf_id)
    await asyncio.wait([task], timeout=5)

    wf = engine.get_workflow(wf_id)
    assert wf.status == WorkflowStatus.CANCELLED
    assert wf.step_results["one"]["status"] == "completed"
    assert list(queue.jobs) == ["job-1"]
