"""SVC-5 (2026-12-15 review): a worker that stopped was recorded as a user's
cancel of the workflow it drove.

A workflow is driven by an asyncio task. When the worker stops, its event loop
cancels every task: the step job's watcher then leaves the tool running (its
supervisor records the end), but the driver took the cancel for a user's,
wrote CANCELLED (with no message) and ended. The later steps never ran, nobody
had cancelled anything, and startup reconciliation, which looks only at
PENDING/RUNNING rows, never saw the row.

A user's cancel commits CANCELLED to the row before it cancels the driver, so
the driver now takes a cancel for a user's only when the row says so. Any other
cancel ends the driver without a write: the row stays RUNNING, and a later
server start records it (FAILED, "orphaned at server restart") once its step
job has ended.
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
from shyfem_ui.services.job_queue import ORPHANED_ERROR, JobInfo, JobStatus
from shyfem_ui.services.workflow import WorkflowEngine, WorkflowStatus, WorkflowStep

from .test_job_detached import _row, _tool, db  # noqa: F401

TWO_STEPS = {
    "name": "Two steps",
    "description": "",
    "steps": [
        WorkflowStep(name="one", tool_name="shybas", args_template=["a.bas"]),
        WorkflowStep(name="two", tool_name="shybas", args_template=["b.bas"]),
    ],
}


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


def test_a_stopped_worker_leaves_the_workflow_for_the_next_start(
    db, tmp_path, two_steps  # noqa: F811
):
    """The real stop: ``asyncio.run`` returns while step one runs and cancels
    every task left, the driver and the job's watcher, as a stopping worker's
    loop does."""
    shyfem_dir = tmp_path / "shyfem"
    (shyfem_dir / "bin").mkdir(parents=True)
    _tool(shyfem_dir, 'echo "$1" >> started.txt\nsleep 2\n', name="shybas")
    work = tmp_path / "work"
    work.mkdir()
    started = work / "started.txt"

    async def worker():
        queue = LocalJobQueue(shyfem_dir=shyfem_dir, max_workers=2)
        queue._history_loaded = True  # fresh DB; nothing to load
        engine = WorkflowEngine(job_queue=queue)
        wf_id = await engine.create_workflow("two_steps", working_dir=str(work))
        while not started.exists():
            await asyncio.sleep(0.05)
        return engine, wf_id

    engine, wf_id = asyncio.run(worker())

    wf = engine.get_workflow(wf_id)
    assert wf.status == WorkflowStatus.RUNNING
    assert wf.completed_at is None
    job_id = wf.step_job_ids["one"]
    assert _row(job_id)["status"] == JobStatus.RUNNING
    assert WorkflowEngine.reconcile_orphaned_workflows() == 0  # its step job is live

    _wait_sync(lambda: (r := _row(job_id)) and r["status"] == JobStatus.COMPLETED)
    assert WorkflowEngine.reconcile_orphaned_workflows() == 1
    wf = engine.get_workflow(wf_id)
    assert (wf.status, wf.error_message) == (WorkflowStatus.FAILED, ORPHANED_ERROR)
    assert started.read_text().split() == ["a.bas"]  # step two never ran


# --- the driver's cancel, with a queue whose step job never ends ------------


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield lambda: session
    session.close()


def _held_queue():
    """A queue whose step jobs stay RUNNING until cancelled."""
    jobs: dict[str, JobInfo] = {}

    class Queue:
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
            jobs[job_id].status = JobStatus.CANCELLED
            return True

    queue = Queue()
    queue.jobs = jobs
    return queue


async def _started(session_factory, tmp_path):
    queue = _held_queue()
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
async def test_any_other_cancel_of_the_driver_writes_nothing(session_factory, tmp_path, two_steps):
    engine, wf_id, task, queue = await _started(session_factory, tmp_path)

    task.cancel()  # what a stopping worker's loop does
    await asyncio.wait([task], timeout=5)

    assert task.cancelled()
    wf = engine.get_workflow(wf_id)
    assert wf.status == WorkflowStatus.RUNNING
    assert wf.completed_at is None
    assert queue.jobs["job-1"].status == JobStatus.RUNNING  # the step job goes on


@pytest.mark.asyncio
async def test_a_row_that_cannot_be_read_at_the_cancel_counts_as_a_stop(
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
