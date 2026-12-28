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
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from shyfem_ui.job_runner import SUPERVISOR_STOPPED_ERROR
from shyfem_ui.services.job_detached import (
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


def _signal_as_the_exit_record_is_written(jr, monkeypatch, files, mark: bool) -> None:
    """A SIGTERM (after a worker's mark, if ``mark``) that arrives once the
    tool has ended on its own, as the supervisor writes its exit record."""
    real = jr.write_json_atomic

    def write(path, data):
        if Path(path) == files.exit:
            if mark:
                real(files.cancel, {"requested_at": 0})
            jr._on_sigterm(signal.SIGTERM, None)
        return real(path, data)

    monkeypatch.setattr(jr, "write_json_atomic", write)


def test_a_cancel_as_the_tool_ends_is_left_to_the_worker(
    db, tmp_path, monkeypatch, runner, emails  # noqa: F811
):
    """The row is still RUNNING (the worker's CANCELLED write failed): the
    supervisor must not end it with the tool's result, as before SVC-7."""
    job_id = "svc7-late-cancel"
    work = tmp_path / "work"
    _row_for(job_id, work)
    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    _signal_as_the_exit_record_is_written(runner, monkeypatch, files, mark=True)

    _run_supervisor(runner, monkeypatch, job_id, work, "exit 0\n")

    record = read_json(files.exit)
    assert (record["cancelled"], record["signalled"]) == (False, False)  # it stopped nothing
    assert _row(job_id)["status"] == JobStatus.RUNNING
    assert emails == []


def test_a_signal_as_the_tool_ends_leaves_the_tools_own_result(
    db, tmp_path, monkeypatch, runner, emails  # noqa: F811
):
    job_id = "svc7-late-signal"
    work = tmp_path / "work"
    _row_for(job_id, work)
    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    _signal_as_the_exit_record_is_written(runner, monkeypatch, files, mark=False)

    _run_supervisor(runner, monkeypatch, job_id, work, "echo its-own-error >&2\nexit 3\n")

    record = read_json(files.exit)
    assert (record["cancelled"], record["signalled"]) == (False, False)
    row = _row(job_id)
    assert row["status"] == JobStatus.FAILED
    assert "its-own-error" in row["error_message"]
    assert [(j.id, j.status) for j in emails] == [(job_id, JobStatus.FAILED)]


def test_the_exit_record_comes_from_one_read_of_the_flag():
    """The signal handler can set the flag between two reads; ``cancelled``
    and ``signalled`` in the exit record must come from the same one."""
    import ast
    import inspect

    import shyfem_ui.job_runner as jr

    body = ast.parse(inspect.getsource(jr.run)).body[0].body
    record = next(
        i
        for i, stmt in enumerate(body)
        if "files.exit" in ast.unparse(stmt) and "write_json_atomic" in ast.unparse(stmt)
    )
    reads = [
        node
        for stmt in body[:record]
        for node in ast.walk(stmt)
        if isinstance(node, ast.Name) and node.id == "_stop_requested"
    ]
    assert len(reads) == 1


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
async def test_a_signal_stop_seen_by_a_watching_worker_ends_with_the_stop(
    db, shyfem_dir, tmp_path, groups  # noqa: F811
):
    """The worker still watches when the supervisor is signalled: the worker
    and the supervisor both try to end the row. The row and the job in memory
    end FAILED with the stop's message. Which of the two ended it, and so
    attempted the email, is not checked: the supervisor's attempt is in
    another process."""
    pidfile = tmp_path / "tool.pid"
    _tool(shyfem_dir, f"echo $$ > '{pidfile}'\nsleep 60\n")
    notifier = MagicMock()
    queue = _queue(shyfem_dir)
    queue.notification_service = notifier
    job_id = await queue.submit(_spec(tmp_path / "work"))
    tool = await _until(lambda: _read_pid(pidfile))
    groups.append(os.getpgid(tool))
    files = JobFiles.for_stdout(queue._jobs[job_id].stdout_file)
    supervisor = await _until(lambda: (read_json(files.pid) or {}).get("runner_pid"))
    assert supervisor_alive(supervisor, job_id)  # this job's supervisor, by its command line

    os.kill(supervisor, signal.SIGTERM)

    row = await _until(lambda: (r := _row(job_id)) and r["status"] != JobStatus.RUNNING and r)
    await _until(lambda: not queue._jobs[job_id].is_active)
    assert (row["status"], row["error_message"]) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)
    job = await queue.get_status(job_id)
    assert (job.status, job.error_message) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)
    assert not _alive(tool)


@pytest.mark.asyncio
async def test_a_user_cancel_leaves_its_mark_and_ends_cancelled(
    db, shyfem_dir, tmp_path, groups, monkeypatch  # noqa: F811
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
    real_kill = os.kill
    marked_at_signal = []

    def kill(pid, sig):
        if sig == signal.SIGTERM:
            marked_at_signal.append(files.cancel.exists())
        return real_kill(pid, sig)

    monkeypatch.setattr(os, "kill", kill)

    assert await queue.cancel(job_id) is True

    monkeypatch.setattr(os, "kill", real_kill)
    assert marked_at_signal == [True]  # the mark is there before the supervisor is signalled
    await _until(lambda: not _alive(tool), timeout=5)
    record = await _until(lambda: read_json(files.exit))
    assert (record["cancelled"], record["signalled"]) == (True, False)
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
    files = JobFiles.for_stdout(queue._jobs[job_id].stdout_file)

    assert await queue.cancel(job_id) is True

    assert fired
    await _until(lambda: not _alive(tool), timeout=5)
    record = await _until(lambda: read_json(files.exit))
    # No mark: the SIGTERM is taken for a stop from outside the app. Unless
    # the cancel reached the row before the supervisor read it, right after
    # its pid record (SVC-1): then the supervisor stopped the tool itself,
    # as a cancel. Either way the row holds the cancel. The supervisor's
    # own no-mark path is pinned by
    # test_a_signal_that_is_no_cancel_is_recorded_as_a_failure.
    assert (record["cancelled"], record["signalled"]) in {(False, True), (True, False)}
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


@pytest.mark.asyncio
async def test_the_watcher_keeps_a_run_that_succeeded_before_the_signal(tmp_path, db):  # noqa: F811
    from shyfem_ui.services.shyfem_wrapper import DetachedRun, ShyfemWrapper

    job_id = "svc7-ok-then-signal"
    work = tmp_path / "work"
    work.mkdir()
    stdout = work / f"{job_id}.stdout"
    stdout.write_text("done\n")
    files = JobFiles.for_stdout(stdout)
    files.stderr.write_text("")
    write_json_atomic(
        files.exit, {"return_code": 0, "timed_out": False, "cancelled": False, "signalled": True}
    )

    result = await ShyfemWrapper(tmp_path).watch_detached(
        "shypre", stdout, DetachedRun(job_id, str(stdout), lambda: False), working_dir=work
    )

    assert result.success
    assert result.failure_text() != SUPERVISOR_STOPPED_ERROR


def test_the_supervisor_imports_only_names_older_workers_have():
    """A worker from before an update imports ``job_runner`` lazily (from its
    history load) while its own, older ``job_detached`` and ``job_queue`` stay
    in memory: a name this module imports from them at load time that they
    did not have makes that import fail, and that worker loses its job
    history. Names added later must be imported lazily, with a fallback."""
    import ast
    import inspect

    import shyfem_ui.job_runner as jr

    imported = {
        (node.module, alias.name)
        for node in ast.parse(inspect.getsource(jr)).body
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("shyfem_ui")
        for alias in node.names
    }
    assert imported == {
        ("shyfem_ui.services.job_detached", "JobFiles"),
        ("shyfem_ui.services.job_detached", "finalize_job_row"),
        ("shyfem_ui.services.job_detached", "read_tail"),
        ("shyfem_ui.services.job_detached", "timed_out_text"),
        ("shyfem_ui.services.job_detached", "write_json_atomic"),
        ("shyfem_ui.services.job_queue", "JobStatus"),
    }


def test_the_worker_and_the_supervisor_give_the_same_stop_message():
    """Each keeps its own copy, as neither may import it from the other."""
    import shyfem_ui.job_runner as jr
    import shyfem_ui.services.job_detached as jd

    assert jr.SUPERVISOR_STOPPED_ERROR == jd.SUPERVISOR_STOPPED_ERROR


# The names of ``job_runner`` a worker may use: those it had before SVC-7. A
# worker imports the module lazily, from the disk, so after a rollback it can
# get an older one than its own code (the other way round, see
# test_the_supervisor_imports_only_names_older_workers_have).
OLDER_SUPERVISOR_NAMES = {"result_fields"}


def test_the_workers_need_only_names_older_supervisors_have():
    import ast

    root = Path(__file__).resolve().parents[1] / "shyfem_ui"
    imported, calls = set(), []
    for path in root.rglob("*.py"):
        if path.name == "job_runner.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "shyfem_ui.job_runner":
                imported |= {(path.name, a.name) for a in node.names}
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "result_fields":
                calls.append((path.name, len(node.args), [k.arg for k in node.keywords]))
    assert {name for _, name in imported} <= OLDER_SUPERVISOR_NAMES, imported
    assert calls, "no worker calls result_fields: the test no longer looks at the right code"
    # result_fields(spec, files, return_code, timed_out): no more, no keyword
    assert all(n == 4 and not kw for _, n, kw in calls), calls


def _older_job_runner() -> types.ModuleType:
    """A stand-in for the ``job_runner`` of before SVC-7, as a worker can load
    it from the disk after a rollback: no SUPERVISOR_STOPPED_ERROR, and a
    ``result_fields`` that takes four arguments."""
    import shyfem_ui.job_runner as jr

    older = types.ModuleType("shyfem_ui.job_runner")

    def result_fields(spec, files, return_code, timed_out):
        return jr.result_fields(spec, files, return_code, timed_out)

    older.result_fields = result_fields
    return older


@pytest.mark.asyncio
async def test_a_worker_with_an_older_supervisor_module_records_a_signal_stop(
    db, tmp_path, monkeypatch  # noqa: F811
):
    """The history load ends a row a signalled supervisor left, with the
    stop's message, also when the job_runner on disk is older."""
    monkeypatch.setitem(sys.modules, "shyfem_ui.job_runner", _older_job_runner())
    job_id, _ = _active_row_with_exit(
        tmp_path, {"return_code": -15, "timed_out": False, "cancelled": False, "signalled": True}
    )
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=MagicMock())

    job = await queue.get_status(job_id)

    assert (job.status, job.error_message) == (JobStatus.FAILED, SUPERVISOR_STOPPED_ERROR)


@pytest.mark.asyncio
async def test_the_watcher_needs_no_newer_supervisor_module(
    tmp_path, db, monkeypatch  # noqa: F811
):
    from shyfem_ui.services.shyfem_wrapper import DetachedRun, ShyfemWrapper

    monkeypatch.setitem(sys.modules, "shyfem_ui.job_runner", _older_job_runner())
    job_id = "svc7-older-module"
    work = tmp_path / "work"
    work.mkdir()
    stdout = work / f"{job_id}.stdout"
    stdout.write_text("")
    files = JobFiles.for_stdout(stdout)
    files.stderr.write_text("")
    write_json_atomic(
        files.exit, {"return_code": -15, "timed_out": False, "cancelled": False, "signalled": True}
    )

    result = await ShyfemWrapper(tmp_path).watch_detached(
        "shypre", stdout, DetachedRun(job_id, str(stdout), lambda: False), working_dir=work
    )

    assert not result.success
    assert result.failure_text() == SUPERVISOR_STOPPED_ERROR


@pytest.mark.asyncio
async def test_the_next_worker_honours_a_cancel_mark_the_exit_record_missed(
    db, tmp_path  # noqa: F811
):
    """A cancel whose SIGTERM came after the supervisor read its stop flag:
    the exit record has the tool's own result and the supervisor left the row
    to the worker, which died before recording the cancel. Its mark says
    what the worker would have recorded."""
    job_id, files = _active_row_with_exit(
        tmp_path, {"return_code": 0, "timed_out": False, "cancelled": False, "signalled": False}
    )
    write_json_atomic(files.cancel, {"requested_at": "just after the tool ended"})
    notifier = MagicMock()
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=notifier)

    job = await queue.get_status(job_id)

    assert (job.status, job.error_message) == (JobStatus.CANCELLED, "Job was cancelled")
    row = _row(job_id)
    assert (row["status"], row["error_message"]) == (JobStatus.CANCELLED, "Job was cancelled")
    notifier.notify_job_failed.assert_not_called()


@pytest.mark.asyncio
async def test_the_next_worker_keeps_the_time_limit_of_a_signalled_run(db, tmp_path):  # noqa: F811
    """A SIGTERM while the supervisor stopped a run at its time limit: the
    time limit is the reason, as the supervisor records it."""
    import shyfem_ui.job_runner as jr

    job_id, files = _active_row_with_exit(
        tmp_path, {"return_code": -9, "timed_out": True, "cancelled": False, "signalled": True}
    )
    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2, notification_service=MagicMock())

    job = await queue.get_status(job_id)

    assert job.status == JobStatus.FAILED
    assert job.error_message == jr.timed_out_text(None)
    assert job.error_message != SUPERVISOR_STOPPED_ERROR


def test_a_supervisor_stops_a_tool_whose_row_another_worker_ended(
    runner, monkeypatch, tmp_path, db, emails  # noqa: F811
):
    """SVC-1: a worker that watches a job another worker queued can end its
    row (a cancel, or the end of a job whose worker is gone) while that
    worker launches it. The supervisor reads the row after its pid record
    and stops the tool: it must not run on behind an ended row."""
    import time

    job_id = "svc1-ended-elsewhere"
    work = tmp_path / "work"
    _row_for(job_id, work, status=JobStatus.CANCELLED)
    started = time.monotonic()
    _run_supervisor(runner, monkeypatch, job_id, work, "sleep 30\n")
    assert time.monotonic() - started < 10

    record = read_json(JobFiles.for_stdout(work / f"{job_id}.stdout").exit)
    assert (record["cancelled"], record["signalled"]) == (True, False)
    assert _row(job_id)["status"] == JobStatus.CANCELLED
    assert emails == []
