"""Tests for job-cancellation process-group cleanup (N14) and run_shyfem's
options-list copy (F49).

N14: run_command() only killed the child on asyncio.TimeoutError. Task
cancellation (LocalJobQueue.cancel -> task.cancel()) raises CancelledError,
which is a BaseException that neither `except asyncio.TimeoutError` nor
`except Exception` catches, so the spawned shyfem/mpirun process (and any of
its own children) kept running unsupervised after the UI reported the job as
CANCELLED. Fix: spawn with start_new_session=True (child leads its own
process group) and terminate that whole group (SIGTERM, grace, SIGKILL) on
both cancellation and timeout, re-raising CancelledError afterwards.

F49: run_shyfem() did `args_list = options or []` then `args_list.append(...)`,
aliasing and mutating the caller's list. The other five wrapper methods
already copy (`list(options) if options else []`); run_shyfem did not.
"""

import asyncio
import os
import signal
import time

import pytest

from shyfem_ui.services.shyfem_wrapper import CommandResult, ShyfemWrapper


@pytest.fixture
def wrapper(tmp_path):
    """Create a wrapper with a temporary SHYFEM directory."""
    shyfem_dir = tmp_path / "shyfem"
    shyfem_dir.mkdir()
    (shyfem_dir / "bin").mkdir()
    return ShyfemWrapper(shyfem_dir)


async def _wait_for_file(path, timeout=5.0):
    """Poll until a file exists and has content, or raise on timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return path.read_text().strip()
        await asyncio.sleep(0.02)
    raise TimeoutError(f"{path} was never written")


# A killed process that is not reaped yet (Z), or that its reaper is
# releasing (X; x on kernels 2.6.33 to 3.13), still answers kill(0); it runs
# no more. X follows Z, so a check that knows only Z flips back (#511).
GONE_STATES = ("Z", "X", "x")


def _alive(pid: int) -> bool:
    """Whether ``pid`` still runs: a zombie does not (#436). Where nothing
    reaps an orphan (pytest as the child subreaper, or pid 1 of a container
    without an init), a killed tool stays a zombie, which kill(0) took for a
    running one."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Reaped between the kill(0) and this read: the file is gone, or the read
    # of a file already open fails with ESRCH.
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] not in GONE_STATES
    except OSError:
        return False


@pytest.fixture(autouse=True)
def tool_groups(monkeypatch):
    """Every process group the wrapper starts in a test, SIGKILLed at its
    teardown: a tool a failed test left running does not live on for its
    ``sleep 60`` (#436).

    Each group is recorded when its leader starts: the wrapper starts the
    tool with ``start_new_session=True``, so the tool's pid is its group's
    id. Recorded after the wrapper returned (as before), a hanging wrapper
    left its tool unrecorded, and a test with no record left it too; read
    through a member with ``os.getpgid``, the record failed once the member
    was gone (#433). For a child that is no group leader (a wrapper that
    lost ``start_new_session``), no group has its pid as id, and the kill
    finds nothing.
    """
    started: list[int] = []
    real = asyncio.create_subprocess_exec

    async def recording(*args, **kwargs):
        proc = await real(*args, **kwargs)
        started.append(proc.pid)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", recording)
    yield started
    for pgid in started:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


class TestProcessGroupCleanup:
    """(a) and (b) from the task brief."""

    @pytest.mark.asyncio
    async def test_child_leads_its_own_process_group(self, wrapper, tmp_path):
        """The spawned child must be the leader of its own process group
        (pgid == pid), otherwise a killpg() would take down the whole
        server process tree instead of just the job."""
        pidfile = tmp_path / "pid.txt"
        exe = wrapper.bin_dir / "shyfem"
        exe.write_text(f"#!/bin/bash\necho $$ > '{pidfile}'\nsleep 1\necho ' simulation end: x'\n")
        exe.chmod(0o755)

        task = asyncio.create_task(wrapper.run_command("shyfem", [], tmp_path))
        try:
            pid = int(await _wait_for_file(pidfile))
            assert os.getpgid(pid) == pid, (
                "child is not its own process-group leader; "
                "start_new_session=True is required before any group kill"
            )
        finally:
            result = await task
            assert result.success is True

    @pytest.mark.asyncio
    async def test_cancel_kills_process_group_within_2s(self, wrapper, tmp_path):
        """Cancelling the asyncio task running run_command must leave no
        live child (including grandchildren spawned in the background,
        the way mpirun spawns rank processes) within ~2s."""
        pidfile = tmp_path / "child.pid"
        exe = wrapper.bin_dir / "shyfem"
        # The "real" work happens in a background grandchild so this test
        # actually proves process-GROUP cleanup, not just killing proc.pid.
        exe.write_text(f"#!/bin/bash\nsleep 60 &\necho $! > '{pidfile}'\nwait\n")
        exe.chmod(0o755)

        task = asyncio.create_task(wrapper.run_command("shyfem", [], tmp_path))
        child_pid = int(await _wait_for_file(pidfile))

        assert _alive(child_pid), "the grandchild must run before the cancel"

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        deadline = time.monotonic() + 2.0
        while _alive(child_pid) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

        assert not _alive(child_pid), (
            f"child pid {child_pid} still alive ~2s after task.cancel(); "
            "cancellation leaked the spawned subprocess"
        )


class TestRunShyfemOptionsNotMutated:
    """(c) from the task brief."""

    @pytest.fixture
    def wrapper(self, tmp_path):
        shyfem_dir = tmp_path / "shyfem"
        shyfem_dir.mkdir()
        (shyfem_dir / "bin").mkdir()
        return ShyfemWrapper(shyfem_dir)

    @pytest.mark.asyncio
    async def test_run_shyfem_does_not_mutate_options(self, wrapper, tmp_path, monkeypatch):
        captured = []

        async def fake_run(name, args, *a, **k):
            captured.append(list(args))
            return CommandResult(True, 0, "", "", name, str(tmp_path))

        monkeypatch.setattr(wrapper, "run_command", fake_run)
        opts = ["-noconsole"]

        await wrapper.run_shyfem("run1.str", tmp_path, options=opts)
        # the caller's list must be untouched
        assert opts == ["-noconsole"]
        assert captured[0][-1].endswith("run1.str")

        # a second run with the SAME list must not carry run1.str as an extra arg
        await wrapper.run_shyfem("run2.str", tmp_path, options=opts)
        assert opts == ["-noconsole"]
        assert captured[1].count("run1.str") == 0
        assert captured[1][-1].endswith("run2.str")


class TestUnexpectedErrorKillsProcessGroup:
    """Only a timeout and a cancellation used to terminate the child. Any
    other error while reading its output (a failing output_callback -- the
    local queue's log write on a full disk -- or a line over asyncio's 64 KiB
    readline limit) fell through to the outer handler, which reported the job
    failed and left the whole shyfem/mpirun group running unsupervised."""

    @pytest.mark.asyncio
    async def test_failing_output_callback_kills_the_group(self, wrapper, tmp_path):
        pidfile = tmp_path / "child.pid"
        exe = wrapper.bin_dir / "shyfem"
        exe.write_text(
            f"#!/bin/bash\nsleep 60 &\necho $! > '{pidfile}'\n"
            "while true; do echo working; sleep 0.1; done\n"
        )
        exe.chmod(0o755)

        def _disk_full(_line):
            raise OSError(28, "No space left on device")

        result = await asyncio.wait_for(
            wrapper.run_command("shyfem", [], tmp_path, output_callback=_disk_full), timeout=10
        )
        assert result.success is False
        assert "No space left on device" in result.stderr
        grandchild = int(pidfile.read_text().strip())
        deadline = time.monotonic() + 2
        while _alive(grandchild) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert not _alive(grandchild), "process group left running after the error"

    @pytest.mark.asyncio
    async def test_over_long_output_line_kills_the_group(self, wrapper, tmp_path):
        pidfile = tmp_path / "child.pid"
        exe = wrapper.bin_dir / "shyfem"
        exe.write_text(
            f"#!/bin/bash\nsleep 60 &\necho $! > '{pidfile}'\n"
            "head -c 200000 /dev/zero | tr '\\0' x\necho\nwait\n"
        )
        exe.chmod(0o755)

        result = await asyncio.wait_for(wrapper.run_command("shyfem", [], tmp_path), timeout=10)
        assert result.success is False
        grandchild = int(pidfile.read_text().strip())
        deadline = time.monotonic() + 2
        while _alive(grandchild) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert not _alive(grandchild), "process group left running after the error"

    @pytest.mark.asyncio
    async def test_failing_progress_callback_does_not_stop_the_run(self, wrapper, tmp_path, caplog):
        """Progress is advisory: a failing progress write (e.g. a Redis blip
        under Celery) must not fail -- or orphan -- a long simulation."""
        exe = wrapper.bin_dir / "shyfem"
        exe.write_text(
            '#!/bin/bash\nfor i in 1 2 3; do echo " 2020-01-01::00:00:00  0.00  300  $i /  3  0.0 %"; done\n'
            "echo ' simulation end: x'\n"
        )
        exe.chmod(0o755)
        calls = []

        def _flaky(progress, _line):
            calls.append(progress)
            raise ConnectionError("redis blip")

        result = await wrapper.run_command("shyfem", [], tmp_path, progress_callback=_flaky)
        assert result.success is True
        assert len(calls) == 3
        assert caplog.text.count("Progress update failed") == 1  # logged once, not per line

    @pytest.mark.asyncio
    async def test_group_is_killed_after_its_leader_already_exited(self, wrapper, tmp_path):
        """The leader exits at once; a group member keeps the pipe and later
        prints an over-long line. getpgid(leader) then fails, which made the
        old kill return 'already gone' and leave the member running."""
        pidfile = tmp_path / "member.pid"
        exe = wrapper.bin_dir / "shyfem"
        exe.write_text(
            "#!/bin/bash\n"
            "( sleep 0.5; head -c 200000 /dev/zero | tr '\\0' x; echo; sleep 60 ) &\n"
            f"echo $! > '{pidfile}'\nexit 0\n"
        )
        exe.chmod(0o755)

        result = await asyncio.wait_for(wrapper.run_command("shyfem", [], tmp_path), timeout=10)
        member = int(pidfile.read_text().strip())
        assert result.success is False
        deadline = time.monotonic() + 2
        while _alive(member) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert not _alive(member), "group member outlived its exited leader"

    @pytest.mark.asyncio
    async def test_failure_keeps_the_tools_own_stderr(self, wrapper, tmp_path):
        exe = wrapper.bin_dir / "shyfem"
        exe.write_text(
            "#!/bin/bash\necho 'error in STR: bad dt' >&2\nsleep 0.3\necho line\nsleep 5\n"
        )
        exe.chmod(0o755)

        def _disk_full(_line):
            raise OSError(28, "No space left on device")

        result = await asyncio.wait_for(
            wrapper.run_command("shyfem", [], tmp_path, output_callback=_disk_full), timeout=10
        )
        assert result.success is False
        assert "error in STR: bad dt" in result.stderr
        assert "Run aborted:" in result.stderr and "No space left on device" in result.stderr
