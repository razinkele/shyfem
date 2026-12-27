"""SVC-7 (2026-12-15 review): any SIGTERM to a job's supervisor was taken for
a user's cancel.

A user's cancel stops a detached job by sending its supervisor SIGTERM. The
supervisor could not tell that SIGTERM from any other (a host shutdown, an
administrator's kill): it killed the tool, wrote ``cancelled: true`` in the
exit record and left the row to "the worker that asked". Nobody had asked,
so the next worker recorded the job CANCELLED "Job was cancelled", and
nobody was emailed.

A worker now leaves a mark, ``<job>.cancel`` in the server-only state
folder, before it signals a cancel. A SIGTERM with no mark is recorded as a
failure, with its own message, and emailed like any failure.
"""

import asyncio
import os
import signal
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from shyfem_ui.services.job_detached import (
    SUPERVISOR_STOPPED_ERROR,
    JobFiles,
    read_json,
    supervisor_alive,
    write_json_atomic,
)
from shyfem_ui.services.job_local import LocalJobQueue
from shyfem_ui.services.job_queue import JobStatus

from .test_job_detached import (  # noqa: F401
    _active_row_with_exit,
    _alive,
    _queue,
    _read_pid,
    _row,
    _row_for,
    _run_supervisor,
    _spec,
    _stop_watching,
    _tool,
    _until,
    db,
    groups,
    runner,
    shyfem_dir,
)

# The tool signals its parent, the supervisor this test runs in its own
# process, as a host shutdown or a kill from outside the app would.
SIGNAL_ITS_SUPERVISOR = "kill -TERM $PPID\nsleep 30\n"


@pytest.fixture
def emails(monkeypatch):
    """The supervisor's completion emails: the job each one was sent for."""
    import shyfem_ui.services.job_local as jl

    sent = []
    monkeypatch.setattr(jl, "send_completion_notification", lambda _svc, job: sent.append(job))
    return sent


def test_a_signal_that_is_no_cancel_is_recorded_as_a_failure(
    db, tmp_path, monkeypatch, runner, groups, emails  # noqa: F811
):
    job_id = "svc7-signal"
    work = tmp_path / "work"
    _row_for(job_id, work)

    _run_supervisor(runner, monkeypatch, job_id, work, SIGNAL_ITS_SUPERVISOR)

    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    record = read_json(files.exit)
    assert record["cancelled"] is False
    assert record["signalled"] is True
    row = _row(job_id)
    assert (row["status"], row["error_message"]) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)
    assert [(j.id, j.status) for j in emails] == [(job_id, JobStatus.FAILED)]
    for pgid in groups:
        with pytest.raises(ProcessLookupError):
            os.killpg(pgid, 0)  # the tool's whole group is gone


def test_a_signal_after_a_cancel_mark_is_still_a_cancel(
    db, tmp_path, monkeypatch, runner, groups, emails  # noqa: F811
):
    job_id = "svc7-cancel"
    work = tmp_path / "work"
    _row_for(job_id, work)
    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    write_json_atomic(files.cancel, {"requested_at": 0})

    _run_supervisor(runner, monkeypatch, job_id, work, SIGNAL_ITS_SUPERVISOR)

    record = read_json(files.exit)
    assert (record["cancelled"], record["signalled"]) == (True, False)
    assert _row(job_id)["status"] == JobStatus.RUNNING  # left to the worker that asked
    assert emails == []


@pytest.mark.asyncio
async def test_the_next_worker_records_a_signal_stop_the_same_way(db, tmp_path):  # noqa: F811
    """The supervisor wrote its exit record but not the row's end."""
    job_id, _ = _active_row_with_exit(
        tmp_path, {"return_code": -15, "timed_out": False, "cancelled": False, "signalled": True}
    )
    notifier = MagicMock()
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=notifier)

    job = await queue.get_status(job_id)

    assert (job.status, job.error_message) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)
    row = _row(job_id)
    assert (row["status"], row["error_message"]) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)
    notifier.notify_job_failed.assert_called_once()


@pytest.mark.asyncio
async def test_a_signal_stop_seen_by_a_watching_worker_ends_once(
    db, shyfem_dir, tmp_path, groups  # noqa: F811
):
    """The worker still watches when the supervisor is signalled: the worker
    and the supervisor both try to end the row; one does, with the stop's
    message, and the job in memory says the same."""
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 60\n")
    notifier = MagicMock()
    queue = _queue(shyfem_dir)
    queue.notification_service = notifier
    job_id = await queue.submit(_spec(tmp_path / "work"))
    tool = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(tool))
    files = JobFiles.for_stdout(queue._jobs[job_id].stdout_file)
    supervisor = (read_json(files.pid) or {}).get("runner_pid")
    assert supervisor_alive(supervisor, job_id)  # this job's supervisor, by its command line

    os.kill(supervisor, signal.SIGTERM)

    row = await _until(lambda: (r := _row(job_id)) and r["status"] != JobStatus.RUNNING and r)
    await _until(lambda: not queue._jobs[job_id].is_active)
    assert (row["status"], row["error_message"]) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)
    job = await queue.get_status(job_id)
    assert (job.status, job.error_message) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)
    assert notifier.notify_job_failed.call_count <= 1  # the worker emails only if it won
    assert not _alive(tool)


@pytest.mark.asyncio
async def test_a_user_cancel_leaves_its_mark_and_ends_cancelled(
    db, shyfem_dir, tmp_path, groups  # noqa: F811
):
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 60\n")
    notifier = MagicMock()
    queue = _queue(shyfem_dir)
    queue.notification_service = notifier
    job_id = await queue.submit(_spec(tmp_path / "work"))
    tool = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(tool))
    files = JobFiles.for_stdout(queue._jobs[job_id].stdout_file)

    assert await queue.cancel(job_id) is True

    await _until(lambda: not _alive(tool), timeout=5)
    record = await _until(lambda: read_json(files.exit))
    assert (record["cancelled"], record["signalled"]) == (True, False)
    assert files.cancel.exists()
    row = _row(job_id)
    assert (row["status"], row["error_message"]) == (JobStatus.CANCELLED, "Job was cancelled")
    notifier.notify_job_failed.assert_not_called()


@pytest.mark.asyncio
async def test_a_cancel_whose_mark_cannot_be_written_still_stops_and_cancels(
    db, shyfem_dir, tmp_path, groups, monkeypatch  # noqa: F811
):
    """The cancel is recorded in the row before the supervisor is signalled,
    so the row stands; the tool is still stopped."""
    import errno

    import shyfem_ui.services.job_detached as jd

    real = jd.write_json_atomic
    fired = []

    def write(path, data):
        if str(path).endswith(".cancel"):
            fired.append(path)
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        return real(path, data)

    monkeypatch.setattr(jd, "write_json_atomic", write)
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 60\n")
    notifier = MagicMock()
    queue = _queue(shyfem_dir)
    queue.notification_service = notifier
    job_id = await queue.submit(_spec(tmp_path / "work"))
    tool = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(tool))

    assert await queue.cancel(job_id) is True

    assert fired
    await _until(lambda: not _alive(tool), timeout=5)
    await asyncio.sleep(1.0)  # the supervisor tries to record its failure, and loses
    row = _row(job_id)
    assert (row["status"], row["error_message"]) == (JobStatus.CANCELLED, "Job was cancelled")
    notifier.notify_job_failed.assert_not_called()


def test_the_cancel_mark_is_one_of_the_job_files(tmp_path, db):  # noqa: F811
    files = JobFiles.for_stdout(tmp_path / "x.stdout")
    assert files.cancel in files.all()
    assert files.cancel.parent == files.exit.parent  # the server-only state folder
    assert files.cancel in LocalJobQueue._job_file_paths(str(files.stdout), str(files.stderr))
    assert isinstance(files.cancel, Path)


@pytest.mark.asyncio
async def test_a_watched_supervisor_stopped_by_a_signal_reports_the_stop(
    db, tmp_path  # noqa: F811
):
    """A real supervisor, watched live, is signalled by its tool. A cancel
    mark left from before the launch is cleared, so this SIGTERM is no
    cancel; the watcher's own result carries the supervisor's text."""
    from shyfem_ui.services.shyfem_wrapper import DetachedRun, ShyfemWrapper

    job_id = "svc7-watched"
    work = tmp_path / "work"
    _row_for(job_id, work)
    stdout = work / f"{job_id}.stdout"
    files = JobFiles.for_stdout(stdout)
    write_json_atomic(files.cancel, {"requested_at": "before this launch"})

    result = await ShyfemWrapper(tmp_path)._run_detached(
        "shypre",
        ["/bin/sh", "-c", SIGNAL_ITS_SUPERVISOR],
        work,
        {},
        {},
        DetachedRun(job_id, str(stdout), lambda: False),
        None,
    )

    assert not result.success
    assert result.failure_text() == SUPERVISOR_STOPPED_ERROR
    record = read_json(files.exit)
    assert (record["cancelled"], record["signalled"]) == (False, True)
    row = await _until(lambda: (r := _row(job_id)) and r["status"] != JobStatus.RUNNING and r)
    assert (row["status"], row["error_message"]) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)


@pytest.mark.asyncio
async def test_a_run_that_succeeded_before_the_signal_stays_completed(db, tmp_path):  # noqa: F811
    job_id, _ = _active_row_with_exit(
        tmp_path, {"return_code": 0, "timed_out": False, "cancelled": False, "signalled": True}
    )
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=MagicMock())

    job = await queue.get_status(job_id)

    assert (job.status, job.error_message) == (JobStatus.COMPLETED, None)
