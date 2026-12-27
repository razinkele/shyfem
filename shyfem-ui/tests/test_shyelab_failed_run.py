"""SVC-10 (2026-12-15 review): a failed shyelab run was renamed over the
earlier result of the same operation.

shyelab writes its -out result as ``out.<ext>``, and the Post-process page
renames it to ``<input>.<operation>.<ext>``, replacing any file of that name.
It did so whatever the exit status: shyelab on a .shy that ends in a cut
record (a run still writing it, or one that died on a full disk) writes part
of ``out.shy``, then stops with exit 7, and that partial file replaced the
earlier good result, with nothing to mark it.
"""

import asyncio
from pathlib import Path

import pytest

from shyfem_ui.services.postprocess_logic import run_shyelab_and_name
from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper

# The built tool and the sample run output the shyelab contract tests use.
from tests.test_shyelab_contract import _SAMPLE_SHY, SHYELAB


def _wrapper_with_shyelab(tmp_path: Path, body: str) -> ShyfemWrapper:
    """A wrapper whose shyelab is a script: the real run path (snapshot,
    detected outputs, verdict) around a tool that does what ``body`` says."""
    root = tmp_path / "shyfem"
    (root / "bin").mkdir(parents=True)
    exe = root / "bin" / "shyelab"
    exe.write_text("#!/bin/bash\n" + body)
    exe.chmod(0o755)
    return ShyfemWrapper(root)


def _project(tmp_path: Path) -> tuple[Path, Path, Path]:
    work = tmp_path / "work"
    work.mkdir()
    src = work / "basin.ts.shy"
    src.write_bytes(b"input")
    target = work / "basin.ts.temporal_avg.shy"
    target.write_bytes(b"the earlier result")
    return work, src, target


_ERROR_STOP = "echo ' error stop read_records: reading file'\n"


@pytest.mark.parametrize(
    "stop_line, exit_code",
    [
        (" error stop read_records: reading file", 7),
        # A Fortran `stop 'error stop ...'` exits 0; judge_run reads the line.
        ("STOP error stop read_records: reading file", 0),
    ],
    ids=["exit-7", "exit-0-STOP-error-stop"],
)
def test_a_failed_run_leaves_the_earlier_result_as_it_was(tmp_path, stop_line, exit_code):
    """The run's verdict decides, not its exit code alone."""
    work, src, target = _project(tmp_path)
    untouched = work / "out.nc"  # an out file this run does not write
    untouched.write_bytes(b"not this run's")
    wrapper = _wrapper_with_shyelab(
        tmp_path, f"printf partial > out.shy\necho '{stop_line}'\nexit {exit_code}\n"
    )

    result = asyncio.run(
        run_shyelab_and_name(wrapper, src, work, ["-aver", "-out"], "temporal_avg")
    )

    assert (result.success, result.return_code) == (False, exit_code)
    assert target.read_bytes() == b"the earlier result"
    assert not (work / "out.shy").exists(), "the partial output was left behind"
    assert all(Path(f).stem != "out" for f in result.output_files)
    assert str(target) not in result.output_files
    assert untouched.read_bytes() == b"not this run's"


def test_a_successful_run_still_replaces_the_earlier_result(tmp_path):
    work, src, target = _project(tmp_path)
    wrapper = _wrapper_with_shyelab(tmp_path, "printf fresh > out.shy\nexit 0\n")

    result = asyncio.run(
        run_shyelab_and_name(wrapper, src, work, ["-aver", "-out"], "temporal_avg")
    )

    assert result.success, result.stdout[-300:]
    assert target.read_bytes() == b"fresh"
    assert result.output_files == [str(target)]
    assert not (work / "out.shy").exists()


def test_a_failed_run_keeps_its_other_files_listed(tmp_path):
    """Only the out.* result is held back: shyelab writes its series files
    (<var>.0d.0, <var>.2d.<n>) under their own names, and they stay listed."""
    work, src, _ = _project(tmp_path)
    wrapper = _wrapper_with_shyelab(
        tmp_path, "printf partial > out.shy\nprintf 1 > temp.0d.0\nexit 7\n"
    )

    result = asyncio.run(run_shyelab_and_name(wrapper, src, work, [], "temporal_avg"))

    assert not result.success
    assert [Path(f).name for f in result.output_files] == ["temp.0d.0"]
    assert (work / "temp.0d.0").read_bytes() == b"1"
    assert not (work / "out.shy").exists()


def test_a_partial_output_that_cannot_be_removed_is_logged_not_listed(
    tmp_path, monkeypatch, caplog
):
    work, src, target = _project(tmp_path)
    wrapper = _wrapper_with_shyelab(tmp_path, f"printf partial > out.shy\n{_ERROR_STOP}exit 7\n")
    unlink = Path.unlink

    def refuse_out(self, *args, **kwargs):
        if self.name == "out.shy":
            raise PermissionError(13, "Permission denied", str(self))
        return unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse_out)

    with caplog.at_level("WARNING", logger="shyfem_ui.services.postprocess_logic"):
        result = asyncio.run(
            run_shyelab_and_name(wrapper, src, work, ["-aver", "-out"], "temporal_avg")
        )

    assert not result.success
    assert result.output_files == []
    assert (work / "out.shy").read_bytes() == b"partial"  # left under shyelab's name
    assert target.read_bytes() == b"the earlier result"
    assert any("Could not remove the partial output" in r.message for r in caplog.records)


@pytest.mark.skipif(
    not (SHYELAB.exists() and _SAMPLE_SHY.exists()), reason="needs shyelab and a sample .shy"
)
def test_the_real_tool_on_a_cut_file_leaves_the_earlier_result(tmp_path):
    """The review's probe: shyelab -aver -out on a .shy cut at 90 % writes
    part of out.shy and stops with exit 7 ("error stop read_records")."""
    from shyfem_ui.pages.postprocess import SHYELAB_OPERATIONS
    from shyfem_ui.services.postprocess_logic import build_shyelab_options

    work = tmp_path / "work"
    work.mkdir()
    whole = _SAMPLE_SHY.read_bytes()
    src = work / "run.ts.shy"
    src.write_bytes(whole[: len(whole) * 9 // 10])  # a run still writing it
    target = work / "run.ts.temporal_avg.shy"
    target.write_bytes(b"the earlier result")
    wrapper = ShyfemWrapper(SHYELAB.parent.parent)
    written = []
    run = wrapper.run_shyelab

    async def run_and_see(*args, **kwargs):
        result = await run(*args, **kwargs)
        written.extend(Path(f).name for f in result.output_files)
        return result

    wrapper.run_shyelab = run_and_see
    options = build_shyelab_options(
        operation="temporal_avg", op_flags=SHYELAB_OPERATIONS["temporal_avg"]["flags"]
    )

    result = asyncio.run(run_shyelab_and_name(wrapper, src, work, options, "temporal_avg"))

    assert not result.success, "the cut file was read whole"
    assert "out.shy" in written, "the failed run wrote no out.shy"
    assert target.read_bytes() == b"the earlier result"
    assert not (work / "out.shy").exists()
