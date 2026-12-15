"""A PETSc run reads no PETSc options file from its working folder.

``PetscInitialize`` reads ``~/.petscrc``, ``.petscrc`` and ``petscrc`` (the
last two from the current folder, the job's working folder) unless
``-skip_petscrc`` is on the command line. ``shyfem`` stops on that option
before the STR name ("no such option"), but takes it after the STR name and
leaves it to PETSc, which reads the whole command line.
"""

import shutil
from pathlib import Path

import pytest

from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper

_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def wrapper(tmp_path):
    shyfem_dir = tmp_path / "shyfem"
    (shyfem_dir / "bin").mkdir(parents=True)
    for name in ("shyfem", "shyfem-petsc", "mpirun"):
        exe = shyfem_dir / "bin" / name
        exe.write_text('#!/bin/bash\necho "$@"\n')
        exe.chmod(0o755)
    return ShyfemWrapper(shyfem_dir)


@pytest.mark.asyncio
async def test_the_petsc_solver_gets_skip_petscrc_after_the_str(wrapper, tmp_path):
    result = await wrapper.run_shyfem("run.str", tmp_path, solver="petsc")
    assert result.command.endswith("/shyfem-petsc run.str -skip_petscrc")
    assert result.stdout.split() == ["run.str", "-skip_petscrc"]


@pytest.mark.asyncio
async def test_under_mpirun_too(wrapper, tmp_path):
    result = await wrapper.run_shyfem(
        "run.str",
        tmp_path,
        mpi_enabled=True,
        mpi_np=2,
        mpirun_path=str(wrapper.bin_dir / "mpirun"),
        solver="petsc",
    )
    assert result.command.split() == [
        str(wrapper.bin_dir / "mpirun"),
        "-np",
        "2",
        str(wrapper.bin_dir / "shyfem-petsc"),
        "run.str",
        "-skip_petscrc",
    ]


@pytest.mark.asyncio
async def test_shyfem_petsc_run_as_a_tool_gets_it_too(wrapper, tmp_path):
    result = await wrapper.run_command("shyfem-petsc", ["run.str"], tmp_path)
    assert result.command.split()[-2:] == ["run.str", "-skip_petscrc"]


@pytest.mark.asyncio
async def test_the_direct_solver_is_not_changed(wrapper, tmp_path):
    result = await wrapper.run_shyfem("run.str", tmp_path)
    assert result.command.endswith("/shyfem run.str")


def _real_petsc() -> ShyfemWrapper | None:
    for shyfem_dir in (_REPO, Path(shutil.which("shyfem-petsc") or "/nonexistent").parent.parent):
        w = ShyfemWrapper(shyfem_dir)
        if (w.bin_dir / "shyfem-petsc").exists():
            return w
    return None


BASIN = _REPO / "testcases" / "examples" / "mar_menor" / "GRID" / "MM_coarse.bas"
STR = (
    "$title\n        t\n        run_p\n        b.bas\n$end\n"
    "$para\n        itanf = '2009-01-01'    itend = '2009-01-01::00:10:00'\n"
    "        idt = '300s'\n        date = 20090101\n        ilin = 1\n"
    "        idtout = '1h'\n$end\n"
)


@pytest.mark.skipif(
    _real_petsc() is None or not BASIN.exists(), reason="needs the built shyfem-petsc"
)
@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["petscrc", ".petscrc"])
async def test_the_real_shyfem_petsc_reads_no_options_file(tmp_path, monkeypatch, name):
    monkeypatch.setenv("PATH", "/usr/bin:" + __import__("os").environ.get("PATH", ""))
    monkeypatch.setenv("HWLOC_COMPONENTS", "-opencl")
    (tmp_path / "t.str").write_text(STR)
    shutil.copy(BASIN, tmp_path / "b.bas")
    probe = tmp_path / "LOG_WRITTEN.txt"
    # -log_view writes PETSc's performance log to the file it names, when
    # PETSc reads this options file.
    (tmp_path / name).write_text(f"-log_view :{probe}\n")
    result = await _real_petsc().run_shyfem("t.str", tmp_path, solver="petsc")
    assert result.success, result.failure_text()
    assert (tmp_path / "run_p.inf").exists()
    assert not probe.exists()
