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


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie no longer runs.
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except FileNotFoundError:
        return False


@pytest.fixture
def settings(monkeypatch):
    """Set timeout settings through the environment, as on the server."""

    def _set(**values):
        for name, value in values.items():
            env = f"SHYFEM_UI_{name.upper()}"
            if value is None:
                monkeypatch.delenv(env, raising=False)
            else:
                monkeypatch.setenv(env, str(value))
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


def test_the_default_bounds_tools_and_leaves_the_model_alone(settings):
    settings(command_timeout_seconds=None, tool_timeout_seconds=None)
    config = cfg_mod.get_config()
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
