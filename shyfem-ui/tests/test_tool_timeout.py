"""TOOL-2: a SHYFEM tool that never ends is stopped; the model run is not.

The tools' file-type probes could loop for ever on some files (fixed in the
core by #447), and the UI had no limit on a tool run unless the global
``command_timeout_seconds`` was set, which would also stop long model runs.
``tool_timeout_seconds`` bounds every tool except the model itself (the
values of ``ShyfemWrapper.SOLVER_EXECUTABLES``), on both run paths: inline
(``run_command``) and the job supervisor (``_run_detached`` spec).
"""

import os
import time
from pathlib import Path

import pytest

import shyfem_ui.config as cfg_mod
from shyfem_ui.config import Config
from shyfem_ui.services import shyfem_wrapper
from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper

MODEL = sorted(set(ShyfemWrapper.SOLVER_EXECUTABLES.values()))


# States of a process that no longer runs: a zombie (Z) and a process its
# reaper is releasing (X; x on kernels 2.6.33 to 3.13). kill(0) still succeeds
# for them, and X follows Z: a check that knows only Z answers False, then
# True, then False for one killed process (#511).
GONE_STATES = ("Z", "X", "x")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # It can also be reaped between the kill(0) above and this read: the file
    # is then gone (FileNotFoundError), or the read of a file already open
    # fails with ESRCH (ProcessLookupError).
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] not in GONE_STATES
    except OSError:
        return False


@pytest.fixture
def settings(monkeypatch):
    """Set timeout settings through the environment, as on the server."""

    def _set(**values):
        # Set every value, "none" for off, so that a .env cannot add a limit.
        for name, value in values.items():
            monkeypatch.setenv(f"SHYFEM_UI_{name.upper()}", "none" if value is None else str(value))
        monkeypatch.setattr(cfg_mod, "_config", None)

    yield _set
    monkeypatch.setattr(cfg_mod, "_config", None)


# --- the rule -------------------------------------------------------------


def test_the_model_binaries_are_shyfem_and_shyfem_petsc():
    assert MODEL == ["shyfem", "shyfem-petsc"]


@pytest.mark.parametrize(
    "tool, command, tool_limit, expected",
    [
        ("shybas", None, 7, 7),
        ("shyparts", None, 7, 7),
        ("shyelab", None, 7, 7),
        ("shyplot", None, 7, 7),
        ("shyfem", None, 7, None),
        ("shyfem-petsc", None, 7, None),
        # The global limit applies to every run; the smaller limit wins.
        ("shybas", 5, 7, 5),
        ("shybas", 9, 7, 7),
        ("shyfem", 5, 7, 5),
        ("shyfem-petsc", 5, 7, 5),
        # Both off: no limit.
        ("shybas", None, None, None),
    ],
)
def test_the_limit_for_each_run(tool, command, tool_limit, expected):
    config = Config(command_timeout_seconds=command, tool_timeout_seconds=tool_limit)
    assert shyfem_wrapper.run_timeout_seconds(tool, config) == expected


def test_the_default_bounds_tools_and_leaves_the_model_alone(monkeypatch):
    for name in ("COMMAND_TIMEOUT_SECONDS", "TOOL_TIMEOUT_SECONDS"):
        monkeypatch.delenv(f"SHYFEM_UI_{name}", raising=False)
    config = Config(_env_file=None)  # the defaults, whatever a .env says
    assert config.command_timeout_seconds is None
    assert config.tool_timeout_seconds == 4 * 3600
    assert shyfem_wrapper.run_timeout_seconds("shybas", config) == 4 * 3600
    for model in MODEL:
        assert shyfem_wrapper.run_timeout_seconds(model, config) is None


def test_zero_is_refused_not_taken_as_off():
    with pytest.raises(ValueError):
        Config(tool_timeout_seconds=0)


# --- inline runs (run_command without a supervisor) -----------------------


def _pid_script(tmp_path: Path, seconds: int) -> Path:
    """A tool that records its pid, then sleeps."""
    script = tmp_path / "fake_tool.sh"
    script.write_text(f'#!/bin/sh\necho $$ > "{tmp_path}/tool.pid"\nexec sleep {seconds}\n')
    script.chmod(0o755)
    return script


@pytest.mark.asyncio
async def test_an_inline_tool_run_is_stopped_at_the_limit(tmp_path, monkeypatch, settings):
    settings(command_timeout_seconds=None, tool_timeout_seconds=1)
    w = ShyfemWrapper(shyfem_dir=tmp_path)
    script = _pid_script(tmp_path, 30)
    monkeypatch.setattr(w, "get_executable", lambda tool: script)
    t0 = time.monotonic()
    result = await w.run_command("shybas", [], tmp_path / "work")
    assert time.monotonic() - t0 < 10
    assert result.success is False
    assert "timed out" in result.stderr.lower()
    pid = int((tmp_path / "tool.pid").read_text())
    assert not _alive(pid)


@pytest.mark.asyncio
@pytest.mark.parametrize("model", MODEL)
@pytest.mark.parametrize("prefix", [None, ["/usr/bin/env"]], ids=["serial", "prefixed"])
async def test_an_inline_model_run_is_not_stopped(tmp_path, monkeypatch, settings, model, prefix):
    settings(command_timeout_seconds=None, tool_timeout_seconds=1)
    w = ShyfemWrapper(shyfem_dir=tmp_path)
    script = _pid_script(tmp_path, 2)
    monkeypatch.setattr(w, "get_executable", lambda tool: script)
    t0 = time.monotonic()
    result = await w.run_command(model, [], tmp_path / "work", command_prefix=prefix)
    assert time.monotonic() - t0 >= 2
    assert "timed out" not in result.stderr.lower()
    assert result.return_code == 0


@pytest.mark.parametrize("value", ["none", "None", "off", " OFF "])
def test_off_can_be_written_in_the_environment(settings, value, monkeypatch):
    settings()
    monkeypatch.setenv("SHYFEM_UI_TOOL_TIMEOUT_SECONDS", value)
    monkeypatch.setenv("SHYFEM_UI_COMMAND_TIMEOUT_SECONDS", value)
    config = cfg_mod.get_config()
    assert config.tool_timeout_seconds is None
    assert config.command_timeout_seconds is None
    assert shyfem_wrapper.run_timeout_seconds("shybas", config) is None


@pytest.mark.parametrize("value", ["", "  "])
def test_a_blank_value_keeps_the_default(monkeypatch, value):
    """An empty line in a .env (or a template that renders empty) must not
    remove the safety limit: only an explicit none/off does."""
    monkeypatch.setenv("SHYFEM_UI_TOOL_TIMEOUT_SECONDS", value)
    monkeypatch.setenv("SHYFEM_UI_COMMAND_TIMEOUT_SECONDS", value)
    config = Config(_env_file=None)
    assert config.tool_timeout_seconds == 4 * 3600
    assert config.command_timeout_seconds is None


@pytest.mark.parametrize("name", ["TOOL_TIMEOUT_SECONDS", "COMMAND_TIMEOUT_SECONDS"])
def test_zero_in_the_environment_is_refused(settings, monkeypatch, name):
    settings()
    monkeypatch.setenv(f"SHYFEM_UI_{name}", "0")
    with pytest.raises(ValueError):
        cfg_mod.get_config()


@pytest.mark.parametrize(
    "limit, shown", [(3600, "after 3600s"), (None, None), ("7; x", None), (True, None)]
)
def test_the_timeout_message_names_the_limit_only_when_known(limit, shown):
    from shyfem_ui.services.job_detached import timed_out_text

    text = timed_out_text(limit)
    assert text.startswith("Command timed out")
    if shown:
        assert shown in text
    else:
        assert "None" not in text and "x" not in text and "True" not in text


@pytest.mark.asyncio
async def test_an_inline_timeout_also_stops_helpers_that_ignore_sigterm(
    tmp_path, monkeypatch, settings
):
    settings(command_timeout_seconds=None, tool_timeout_seconds=1)
    w = ShyfemWrapper(shyfem_dir=tmp_path)
    script = tmp_path / "fake_tool.sh"
    script.write_text(
        "#!/bin/sh\n"
        f'sh -c \'trap "" TERM; echo $$ > "{tmp_path}/helper.pid"; '
        "while :; do sleep 0.1; done' &\n"
        "exec sleep 30\n"
    )
    script.chmod(0o755)
    monkeypatch.setattr(w, "get_executable", lambda tool: script)
    helper = None
    try:
        result = await w.run_command("shybas", [], tmp_path / "work")
        pid_file = tmp_path / "helper.pid"
        if pid_file.exists():
            helper = int(pid_file.read_text())
        assert "timed out" in result.stderr.lower()
        assert helper is not None, "the helper did not start within the limit"
        deadline = time.monotonic() + 5
        while _alive(helper) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _alive(helper)
    finally:
        if helper and _alive(helper):
            try:
                os.kill(helper, 9)
            except ProcessLookupError:
                pass  # it ended between the check and the kill


def test_every_shyfem_binary_counts_as_the_model():
    """A new model binary must join SOLVER_EXECUTABLES, or it gets the tool
    limit; the Run page's list of model binaries is the same set."""
    from shyfem_ui.pages.run import STR_TOOLS

    model = set(ShyfemWrapper.SOLVER_EXECUTABLES.values())
    assert {t for t in ShyfemWrapper.ALLOWED_TOOLS if t.startswith("shyfem")} == model
    assert set(STR_TOOLS) == model
