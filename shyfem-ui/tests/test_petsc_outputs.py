"""SVC-6 (2026-12-15 review): a PETSc run listed no output files and its
progress stayed at 0.

The Run page's PETSc solver runs ``bin/shyfem-petsc``, and the wrapper judged
the run under that name. Its output extensions and its progress pattern are
listed under "shyfem" only, so a PETSc run that wrote ``run.hydro.shy`` ended
with no output files and its progress stayed at 0 while it ran, while the same
run with the direct solver listed the file and moved from 0 to 1.
"""

import asyncio
import os
import shutil
from pathlib import Path

import pytest

from shyfem_ui.job_runner import result_fields
from shyfem_ui.services.job_detached import JobFiles, write_json_atomic
from shyfem_ui.services.job_queue import JobSpec, JobStatus
from shyfem_ui.services.shyfem_wrapper import ShyfemWrapper

from .test_job_detached import _ended_row, _queue, _tool, _until, db  # noqa: F401

# Two time steps as shyfem (and shyfem-petsc) print them, and its last line.
STEPS = (
    " 2009-01-01::00:00:00             0.00   300         0 /         2     0.000 %\n"
    " 2009-01-01::00:05:00           300.00   300         1 /         2    50.000 %\n"
    " 2009-01-01::00:10:00           600.00   300         2 /         2   100.000 %\n"
)
FOOTER = " simulation end:  2009-01-01::00:10:00\n"
SOLVER_TOOLS = sorted(set(ShyfemWrapper.SOLVER_EXECUTABLES.values()))


def _work(tmp_path: Path) -> Path:
    """A run folder that already holds an older output the run leaves alone."""
    work = tmp_path / "work"
    work.mkdir()
    old = work / "old.ext"
    old.write_text("an earlier run's")
    os.utime(old, (1_000_000_000, 1_000_000_000))
    return work


@pytest.mark.parametrize("tool", SOLVER_TOOLS)
def test_every_solver_executable_is_looked_up_as_shyfem(tmp_path, tool):
    """Snapshot, outputs and progress of a solver variant are shyfem's."""
    work = _work(tmp_path)
    w = ShyfemWrapper(tmp_path)
    before = w._snapshot_output_files(tool, work)
    assert before == w._snapshot_output_files("shyfem", work) != {}
    (work / "run.hydro.shy").write_text("x")
    assert w._find_output_files(tool, work, before) == [str(work / "run.hydro.shy")]
    line = STEPS.splitlines()[1]
    assert w._parse_progress(tool, line) == w._parse_progress("shyfem", line) == 0.5


def _wrapper_with_model(tmp_path: Path) -> ShyfemWrapper:
    """bin/shyfem and bin/shyfem-petsc as scripts that run like the model."""
    root = tmp_path / "shyfem"
    (root / "bin").mkdir(parents=True)
    for name in ("shyfem", "shyfem-petsc"):
        exe = root / "bin" / name
        exe.write_text(f"#!/bin/bash\nprintf x > run.hydro.shy\ncat <<'END'\n{STEPS}{FOOTER}END\n")
        exe.chmod(0o755)
    return ShyfemWrapper(root)


@pytest.mark.parametrize("solver", sorted(ShyfemWrapper.SOLVER_EXECUTABLES))
def test_a_run_lists_its_outputs_and_moves_its_progress_with_either_solver(tmp_path, solver):
    work = _work(tmp_path)
    seen: list[float] = []

    result = asyncio.run(
        _wrapper_with_model(tmp_path).run_shyfem(
            "run.str", work, solver=solver, progress_callback=lambda p, _m: seen.append(p)
        )
    )

    assert result.success, result.failure_text()
    assert result.output_files == [str(work / "run.hydro.shy")]
    assert seen == [0.0, 0.5, 1.0]


def test_the_supervisor_lists_a_petsc_jobs_outputs(tmp_path):
    """job_runner.result_fields judges the job under its launch record's tool
    name, which is shyfem-petsc for a PETSc run."""
    work = _work(tmp_path)
    w = ShyfemWrapper(tmp_path)
    job_id = "41111111-2222-3333-4444-555555555555"
    files = JobFiles.for_stdout(work / f"{job_id}.stdout")
    spec = {
        "job_id": job_id,
        "cmd": ["shyfem-petsc", "run.str", "-skip_petscrc"],
        "cwd": str(work),
        "stdout_file": str(files.stdout),
        "tool_name": "shyfem-petsc",
        "before_snapshot": w._snapshot_output_files("shyfem-petsc", work),
    }
    write_json_atomic(files.spec, spec)
    (work / "run.hydro.shy").write_text("x")
    files.stdout.write_text(STEPS + FOOTER)

    fields = result_fields(spec, files, 0, False)

    assert fields["status"] == JobStatus.COMPLETED, fields
    assert fields["output_files"] == [str(work / "run.hydro.shy")]


# The model as a script for the live path: the watcher polls the job's output
# file, so the steps are a second apart.
DETACHED_MODEL = (
    "printf x > run.hydro.shy\n"
    "echo ' 2009-01-01::00:00:00   0.00 300 0 / 2   0.000 %'\n"
    "sleep 1\n"
    "echo ' 2009-01-01::00:05:00 300.00 300 1 / 2  50.000 %'\n"
    "sleep 1\n"
    "echo ' 2009-01-01::00:10:00 600.00 300 2 / 2 100.000 %'\n"
    "echo ' simulation end:  2009-01-01::00:10:00'\n"
)


@pytest.mark.asyncio
@pytest.mark.parametrize("solver", sorted(ShyfemWrapper.SOLVER_EXECUTABLES))
async def test_a_run_page_job_lists_its_outputs_and_moves_its_progress(
    db, tmp_path, monkeypatch, solver  # noqa: F811
):
    """The live path: the local queue starts a supervisor for the job, and the
    worker that launched it watches its output file (a Run page job is
    "shyfem" with the solver in its metadata)."""
    shyfem_dir = tmp_path / "shyfem"
    (shyfem_dir / "bin").mkdir(parents=True)
    _tool(shyfem_dir, DETACHED_MODEL, name=ShyfemWrapper.SOLVER_EXECUTABLES[solver])
    work = _work(tmp_path)
    queue = _queue(shyfem_dir)
    seen: list[float] = []
    make = queue._progress_callback
    monkeypatch.setattr(
        queue,
        "_progress_callback",
        lambda job: lambda p, m: (seen.append(p), make(job)(p, m)),
    )

    job_id = await queue.submit(
        JobSpec(
            name="run",
            tool_name="shyfem",
            args=["run.str"],
            working_dir=work,
            metadata={"solver": solver},
        )
    )
    job = await _until(lambda: (j := queue._jobs[job_id]) and not j.is_active and j, timeout=30)
    row = await _ended_row(job_id)

    assert job.status == JobStatus.COMPLETED, job.error_message
    assert job.output_files == [str(work / "run.hydro.shy")]
    assert [Path(f).name for f in row["output_files"]] == ["run.hydro.shy"]
    assert 0.5 in seen


_REPO = Path(__file__).resolve().parents[2]
BASIN = _REPO / "testcases" / "examples" / "mar_menor" / "GRID" / "MM_coarse.bas"
STR = (
    "$title\n        t\n        run_p\n        b.bas\n$end\n"
    "$para\n        itanf = '2009-01-01'    itend = '2009-01-01::00:10:00'\n"
    "        idt = '300s'\n        date = 20090101\n        ilin = 1\n"
    "        idtout = '300s'\n$end\n"
)


def _real_model() -> ShyfemWrapper | None:
    for root in (_REPO, Path(shutil.which("shyfem-petsc") or "/nonexistent").parent.parent):
        w = ShyfemWrapper(root)
        if all((w.bin_dir / t).exists() for t in SOLVER_TOOLS):
            return w
    return None


@pytest.mark.skipif(
    _real_model() is None or not BASIN.exists(), reason="needs shyfem and shyfem-petsc built"
)
def test_the_real_solvers_list_the_same_outputs_and_progress(tmp_path, monkeypatch):
    """Ten minutes of the Mar Menor basin, output every step, with each solver."""
    monkeypatch.setenv("PATH", "/usr/bin:" + os.environ.get("PATH", ""))
    monkeypatch.setenv("HWLOC_COMPONENTS", "-opencl")
    got = {}
    for solver in sorted(ShyfemWrapper.SOLVER_EXECUTABLES):
        work = tmp_path / solver
        work.mkdir()
        (work / "t.str").write_text(STR)
        shutil.copy(BASIN, work / "b.bas")
        seen: list[float] = []
        result = asyncio.run(
            _real_model().run_shyfem(
                "t.str",
                work,
                solver=solver,
                progress_callback=lambda p, _m, seen=seen: seen.append(p),
            )
        )
        assert result.success, result.failure_text()
        got[solver] = ([Path(f).name for f in result.output_files], seen)

    assert got["sparskit"] == (["run_p.hydro.shy"], [0.0, 0.5, 1.0])
    assert got["petsc"] == got["sparskit"]
