"""Supervisor for one detached local job (J-01).

Started by the web worker as ``python -m shyfem_ui.job_runner <job_id>`` in a
session of its own, with the worker's working directory as cwd so that
``get_config()`` reads the same ``.env``. The launch record (command, cwd,
timeout) arrives on stdin, not from a file: the job's directory is writable
by its user, so nothing that decides what runs is read back from it. The
supervisor outlives the worker: nothing connects the two once it has
started.

It runs the tool with stdout and stderr going to the job's files, enforces
the optional wall-clock timeout, writes ``<job>.exit``, then ends the job's DB
row (only if the row is still active) and, if it did, sends the completion
email. See :mod:`shyfem_ui.services.job_detached`.

SIGTERM stops the tool: the supervisor kills the tool's process group, which
it started and knows from memory, so the worker never needs a process-group
id read from a file the user could edit. A SIGTERM is a user's cancel only if
the worker left the job's cancel mark first (``<job>.cancel``, SVC-7): then
the row is left to the worker that recorded the cancel. Any other SIGTERM (a
host shutdown, an administrator's kill) ends the job as a failure, recorded
and emailed here.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

# A worker still running the code from before an update imports this module
# lazily (``result_fields``, from its history load) while its own, older
# ``job_detached`` and ``job_queue`` stay in memory: this module must import
# from them only names they have always had (pinned by a test).
from shyfem_ui.services.job_detached import (
    JobFiles,
    finalize_job_row,
    read_tail,
    timed_out_text,
    write_json_atomic,
)
from shyfem_ui.services.job_queue import JobStatus

logger = logging.getLogger("shyfem_ui.job_runner")

# error_message of a job whose supervisor was stopped by a SIGTERM that was not
# a user's cancel (SVC-7): a host shutdown, or a kill from outside the app.
# ``job_detached`` has the same text for the worker's side (see there why
# neither imports it from the other; a test pins them equal).
SUPERVISOR_STOPPED_ERROR = (
    "stopped: a signal from outside the app (a host shutdown, or an administrator) ended the job"
)

POLL_SECONDS = 0.5
KILL_GRACE_SECONDS = 1.5

_stop_requested = False


def _on_sigterm(signum, frame) -> None:
    global _stop_requested
    _stop_requested = True


def _kill_group(pgid: int) -> None:
    """SIGTERM the tool's process group, then SIGKILL whatever is left."""
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + KILL_GRACE_SECONDS
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run(spec: dict) -> int:
    """Run the job described by ``spec`` to completion. Returns its exit code."""
    signal.signal(signal.SIGTERM, _on_sigterm)
    files = JobFiles.for_stdout(spec["stdout_file"])
    env = os.environ.copy()
    env.update(spec.get("env") or {})
    timeout = spec.get("timeout")

    with open(files.stdout, "ab") as out, open(files.stderr, "ab") as err:
        child = subprocess.Popen(
            spec["cmd"],
            cwd=spec["cwd"],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            env=env,
            # The tool leads its own group, so the whole tool tree (mpirun
            # and its ranks) can be signalled without touching this process.
            start_new_session=True,
        )
    # From here on this process is the only one that can stop the tool: if
    # anything fails before the tool has ended, its group is killed before
    # the failure is raised (and recorded by main()). A tool left running
    # with no supervisor has no watcher, no timeout and no cancel (SVC-3).
    try:
        # For a later worker's liveness check and for the record. Nothing is
        # killed on the strength of this file. Without it a worker cannot
        # tell this supervisor is alive, so the run does not go on without it.
        write_json_atomic(
            files.pid,
            {"runner_pid": os.getpid(), "pgid": child.pid, "started_at": time.time()},
        )
        # Another worker can end the row of a job it watches while the job's
        # own worker launches it: a user's cancel there, or the end of a job
        # whose worker it found gone (SVC-1). Read after the pid record is
        # written: that worker reads the pid record after it ends the row, so
        # one of the two always sees the other, and the tool never runs on
        # behind an ended row.
        ended_elsewhere = _row_ended(spec["job_id"])
        if ended_elsewhere:
            _kill_group(child.pid)
            child.wait()
            timed_out = False
        else:
            timed_out = _wait(child, timeout)
    except BaseException:
        _kill_group(child.pid)
        child.wait()
        raise

    return_code = child.returncode
    # One read of the flag, which the handler can set at any moment, for the
    # record and the row alike. A worker writes the mark before it signals a
    # cancel; a SIGTERM without it came from outside the app.
    stop = _stop_requested
    # An end recorded elsewhere first is that worker's, as a cancel is.
    cancelled = ended_elsewhere or (stop and _cancel_marked(files))
    signalled = stop and not cancelled
    try:
        write_json_atomic(
            files.exit,
            {
                "return_code": return_code,
                "timed_out": timed_out,
                "cancelled": cancelled,
                "signalled": signalled,
                "finished_at": time.time(),
            },
        )
    except OSError:
        # The record is for a worker that finds the row still active later;
        # the row itself is written below, with the real result.
        logger.warning("Could not write the exit record", exc_info=True)
    if not stop and _stop_requested:
        # A SIGTERM after that read, as the tool ended on its own: it stopped
        # nothing. A user's cancel is still the worker's to record; any
        # other leaves the tool's own result.
        cancelled = _cancel_marked(files)
    if not cancelled:  # a cancel is recorded by the worker that asked
        _finalize(spec, files, return_code, timed_out, signalled)
    return return_code


def _row_ended(job_id: str) -> bool:
    """Whether the job's row already holds an end (SVC-1). No row, or a row
    that cannot be read, is no end: the run goes on, as it always did."""
    try:
        # Imported here, not with the names above, which a worker from
        # before an update must find in its own older modules.
        from shyfem_ui.db.base import db_session
        from shyfem_ui.models.project import Job

        with db_session() as db:
            row = db.query(Job.status).filter(Job.job_uuid == job_id).first()
    except Exception:
        logger.warning("Could not read the state of job %s", job_id, exc_info=True)
        return False
    active = (JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RUNNING)
    return row is not None and row[0] not in active


def _cancel_marked(files: JobFiles) -> bool:
    """Whether the worker left a user's cancel mark (SVC-7). The row of a
    user's cancel is written before the signal, so a mark that cannot be
    checked costs only the exit record's word for it."""
    try:
        return files.cancel.exists()
    except OSError:
        logger.warning("Could not check the cancel mark", exc_info=True)
        return False


def _wait(child: subprocess.Popen, timeout: float | None) -> bool:
    """Wait for the tool, killing its group on a SIGTERM (a user's cancel or
    any other) or at the time limit. Returns True if the time limit stopped it."""
    started = time.monotonic()
    while True:
        try:
            child.wait(timeout=POLL_SECONDS)
            return False
        except subprocess.TimeoutExpired:
            pass
        if _stop_requested:
            _kill_group(child.pid)
            child.wait()
            return False
        if timeout and time.monotonic() - started > timeout:
            _kill_group(child.pid)
            child.wait()
            return True


def result_fields(
    spec: dict,
    files: JobFiles,
    return_code: int | None,
    timed_out: bool,
    signalled: bool = False,
) -> dict:
    """The terminal fields of a job from its exit record and files.

    Shared by the supervisor and by a worker that finds an exit record left
    by a supervisor which died before it could end the row. ``spec`` must
    come from a trusted source (the launch record on stdin, or the DB row):
    its ``cwd`` is where output files are looked for. ``signalled``: a
    SIGTERM that was no user's cancel stopped the supervisor; a run it did
    not let succeed fails with ``SUPERVISOR_STOPPED_ERROR`` (SVC-7).
    """
    from shyfem_ui.services.shyfem_wrapper import (
        TAIL_CHARS,
        ShyfemWrapper,
        exit_ok,
        judge_run,
    )

    failure, reason = None, ""
    ran_ok = exit_ok(spec["tool_name"], return_code)
    if not timed_out:
        failure, reason = judge_run(
            spec["tool_name"],
            0 if ran_ok else return_code,
            read_tail(files.stdout, TAIL_CHARS),
            read_tail(files.stderr, TAIL_CHARS),
        )
    if timed_out:
        status = JobStatus.FAILED
        error = timed_out_text(spec.get("timeout"))
    elif ran_ok and failure is None:
        status = JobStatus.COMPLETED
        error = None
    else:
        status = JobStatus.FAILED
        tail = read_tail(files.stderr)
        # A non-zero exit: the reason line from stdout (#335), else the end of
        # stderr. An exit-0 failure: the end of stderr, then tool_failure's line.
        error = (reason or (f"{tail}\n{failure}" if failure else tail)).strip()[-1000:]
        error = error or "Unknown error"
        if signalled:
            error = SUPERVISOR_STOPPED_ERROR
    wrapper = ShyfemWrapper(spec.get("shyfem_dir") or ".")
    output_files = wrapper._find_output_files(
        spec["tool_name"],
        Path(spec["cwd"]),
        spec.get("before_snapshot") or {},
        wrapper.spec_extra_dirs(spec["tool_name"], spec, spec["cwd"]),
    )
    return {
        "status": status,
        "return_code": return_code,
        "error_message": error,
        "output_files": output_files,
        "progress": 1.0,
        "completed_at": datetime.now(),
    }


def _finalize(
    spec: dict,
    files: JobFiles,
    return_code: int | None,
    timed_out: bool,
    signalled: bool = False,
) -> None:
    """End the row and, if this process did, send the completion email."""
    job_id = spec["job_id"]
    fields = result_fields(spec, files, return_code, timed_out, signalled)
    status = fields.pop("status")
    try:
        won = finalize_job_row(job_id, status, **fields)
    except SQLAlchemyError:
        # The tool ran; only the database write of its end failed (locked,
        # full). A watching worker, or the next one from the exit record,
        # ends the row: it is not "the job could not be run". Any other
        # error here is a fault of this process, recorded by main().
        logger.exception("Could not record the end of the job")
        return
    if not won:
        return  # a cancel, or a watching worker, ended it first
    try:
        from shyfem_ui.config import get_config
        from shyfem_ui.services.job_local import load_job_info, send_completion_notification
        from shyfem_ui.services.notification_service import NotificationService

        job = load_job_info(job_id)
        if job is not None:
            send_completion_notification(NotificationService(get_config()), job)
    except Exception:
        logger.warning("Could not send the completion email for job %s", job_id, exc_info=True)


def _failure_text(exc: BaseException) -> str:
    """The job's error for a supervisor failure.

    An OSError on the server's job state folder, or on one of the job's
    records in it, names a path the user cannot see or act on: the user is
    told the reason, the log has the name. Any other error is shown as it
    is, so a missing tool or working folder is still named.
    """
    if isinstance(exc, OSError) and exc.strerror:
        try:
            from shyfem_ui.config import get_config

            # Not state_dir(): it creates the folder, which may be what failed.
            records = Path(get_config().job_state_dir).resolve()
            names = [
                Path(os.fsdecode(n)).resolve()
                for n in (exc.filename, exc.filename2)
                if isinstance(n, (str, bytes, os.PathLike))
            ]
            private = any(n == records or records in n.parents for n in names)
        except Exception:
            # The path cannot be judged (a symlink loop, say): give the reason
            # only. Raising here would leave the failure unrecorded.
            private = True
        if private:
            return f"Job runner failed: {exc.strerror}"
    return f"Job runner failed: {exc}"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(
            "usage: python -m shyfem_ui.job_runner <job_id>  (launch record on stdin)",
            file=sys.stderr,
        )
        return 2
    # This process's stderr is the job's stderr file: problems here show up
    # in the job log, where the user and the admin look.
    logging.basicConfig(level=logging.WARNING, format="[job runner] %(levelname)s %(message)s")
    try:
        spec = json.loads(sys.stdin.read())
    except ValueError:
        spec = None
    sys.stdin.close()
    if not isinstance(spec, dict) or spec.get("job_id") != argv[1]:
        logger.error("No valid launch record on stdin for job %s", argv[1])
        return 2
    try:
        rc = run(spec)
    except Exception as exc:
        logger.exception("The job could not be run")
        try:
            finalize_job_row(spec["job_id"], JobStatus.FAILED, error_message=_failure_text(exc))
        except Exception:
            logger.exception("Could not record the failure")
        return 1
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
