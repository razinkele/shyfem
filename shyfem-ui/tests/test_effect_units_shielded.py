"""Shiny 1.9 cancels a session's in-progress async effects when the session
ends (a closed tab), raising CancelledError at the effect's current ``await``.

An effect whose awaited step has side effects beyond the session must not be
cut mid-step: a shyelab run killed half-way leaves a partial, un-renamed
output file; an ensemble submit stopped between members leaves prepared
folders no job owns; a project import whose records were never written
leaves an extracted folder no project row points at. Each of these effects
therefore awaits its unit of work through ``asyncio.shield``: the unit runs
to completion even when the session is gone, and the only cancellation point
is between units.

A cancel is such a unit too (#411): the queue marks the job cancelled, writes
that to its row and only then stops the tool. Cut at the write, the job is
recorded as cancelled while its tool runs on, and no end is announced. An
effect may await other things unshielded (a status read, a refresh), so the
cancels are checked by call, over the whole package, not by a list of effects:
see ``test_a_cancel_is_awaited_through_a_shield_or_in_a_named_unit``.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

SHIELDED_EFFECTS = {
    "pages/postprocess.py": ["_batch_run", "_batch_convert", "_run_preset"],
    "pages/ensemble.py": ["_submit_ensemble"],
    "pages/home.py": ["_do_import_project", "_do_clone"],
}


def _async_def(tree: ast.AST, name: str) -> ast.AsyncFunctionDef:
    found = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == name]
    assert len(found) == 1, (name, len(found))
    return found[0]


def _own_awaits(fn: ast.AsyncFunctionDef) -> list[ast.Await]:
    """The awaits of ``fn`` itself, not of async closures defined inside it."""
    out: list[ast.Await] = []

    def visit(node: ast.AST, inner: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.AsyncFunctionDef, ast.FunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Await) and not inner:
                out.append(child)
            visit(child, inner)

    visit(fn, False)
    return out


@pytest.mark.parametrize(
    "rel, name",
    [(rel, name) for rel, names in SHIELDED_EFFECTS.items() for name in names],
)
def test_every_await_of_the_effect_is_a_shield(rel, name):
    src = (Path(__file__).parent.parent / "shyfem_ui" / rel).read_text(encoding="utf-8")
    fn = _async_def(ast.parse(src), name)
    awaits = _own_awaits(fn)
    assert awaits, f"{rel}::{name} has no await; the guard is pointless here"
    unshielded = [
        ast.unparse(a)
        for a in awaits
        if not (
            isinstance(a.value, ast.Call)
            and isinstance(a.value.func, ast.Attribute)
            and a.value.func.attr == "shield"
        )
    ]
    assert unshielded == [], f"{rel}::{name} awaits outside asyncio.shield: {unshielded}"


# The page effects that cancel a job, a workflow or the jobs of an ensemble.
CANCEL_EFFECTS = [
    "pages/ensemble.py::_stop_all_ensemble",
    "pages/run.py::_cancel_active_job",
    "pages/run.py::_cancel_selected_job",
    "pages/run.py::_cancel_workflow",
]

# The functions that await a cancel outside a shield, and why that is right.
# A new one fails the check until somebody has looked at who can cut it.
UNSHIELDED_CANCELS = {
    "pages/ensemble.py::_cancel_jobs": "the unit that _stop_all_ensemble shields",
    "services/workflow.py::cancel_workflow": "the unit that _cancel_workflow shields",
    "services/workflow.py::_run_steps": "the engine's own task; no session owns it",
    "services/workflow.py::_submit_step": "awaited by _run_steps, in the same task",
}

_CANCEL_NAMES = ("cancel", "cancel_workflow", "_cancel_jobs")


def _is_cancel_call(node: ast.AST) -> bool:
    """A call named ``cancel``, ``cancel_workflow`` or ``_cancel_jobs``, whatever
    it is called on: the check goes by the name."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    return name in _CANCEL_NAMES


def _is_shielded_cancel(node: ast.AST) -> bool:
    """``asyncio.shield(<cancel call>)`` or ``shield(<cancel call>)``."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    return name == "shield" and len(node.args) == 1 and _is_cancel_call(node.args[0])


def _has_bare_cancel(node: ast.AST) -> bool:
    """A cancel call anywhere in the expression that is not the argument of a
    shield: so also one wrapped in ``wait_for`` or ``gather``."""
    if _is_shielded_cancel(node):
        return False
    if _is_cancel_call(node):
        return True
    return any(
        _has_bare_cancel(child)
        for child in ast.iter_child_nodes(node)
        if not isinstance(child, (ast.AsyncFunctionDef, ast.FunctionDef, ast.Lambda))
    )


def _cancel_awaits(package: Path) -> tuple[set[str], dict[str, list[str]]]:
    """The awaited cancels of every async function of ``package``, effect or
    not, closures included: the functions that await one through
    ``asyncio.shield``, and those that await one bare, with the awaits.

    Not seen: a cancel behind another name (``stop = queue.cancel``) and a
    coroutine made first and awaited later (``c = queue.cancel(i); await c``).
    """
    shielded: set[str] = set()
    bare: dict[str, list[str]] = {}
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.AsyncFunctionDef):
                continue
            where = f"{path.relative_to(package).as_posix()}::{fn.name}"
            for awaited in _own_awaits(fn):
                if _is_shielded_cancel(awaited.value):
                    shielded.add(where)
                elif _has_bare_cancel(awaited.value):
                    bare.setdefault(where, []).append(ast.unparse(awaited))
    return shielded, bare


def test_a_cancel_is_awaited_through_a_shield_or_in_a_named_unit():
    shielded, bare = _cancel_awaits(Path(__file__).parent.parent / "shyfem_ui")
    new = {where: awaits for where, awaits in bare.items() if where not in UNSHIELDED_CANCELS}
    assert not new, f"a cancel awaited outside asyncio.shield: {new}"
    # Both lists exactly, so that the check cannot pass by seeing nothing.
    assert sorted(shielded) == CANCEL_EFFECTS
    assert sorted(bare) == sorted(UNSHIELDED_CANCELS)


_SHAPES = """
import asyncio
from asyncio import shield

@reactive.effect
async def shielded():
    ok = await asyncio.shield(queue.cancel(a))

@reactive.effect
async def shielded_by_the_bare_name():
    await shield(engine.cancel_workflow(w))

@reactive.effect
async def bare():
    ok = await queue.cancel(a)

@reactive.effect
async def bare_in_a_closure():
    async def every_job():
        await queue.cancel(a)
    await every_job()

@reactive.effect
async def bare_in_wait_for():
    await asyncio.wait_for(queue.cancel(a), timeout=30)

@reactive.effect
async def bare_in_gather():
    await asyncio.gather(*(queue.cancel(i) for i in ids))

@reactive.extended_task
async def bare_and_not_an_effect():
    await _cancel_jobs(queue, ids)

async def a_helper_under_another_name(queue, a):
    return await queue.cancel(a)

@reactive.effect
async def not_seen_another_name():
    stop = queue.cancel
    await stop(a)

@reactive.effect
async def not_seen_made_first():
    unit = queue.cancel(a)
    await unit

@reactive.effect
async def no_cancel():
    task.cancel()
    await queue.get_status(a)
"""


def test_what_the_cancel_check_sees(tmp_path):
    (tmp_path / "shapes.py").write_text(_SHAPES, encoding="utf-8")
    shielded, bare = _cancel_awaits(tmp_path)
    assert sorted(shielded) == [
        "shapes.py::shielded",
        "shapes.py::shielded_by_the_bare_name",
    ]
    # The effect bare_in_a_closure is named by its closure; the two not_seen
    # shapes are the known limits (see _cancel_awaits).
    assert sorted(bare) == [
        "shapes.py::a_helper_under_another_name",
        "shapes.py::bare",
        "shapes.py::bare_and_not_an_effect",
        "shapes.py::bare_in_gather",
        "shapes.py::bare_in_wait_for",
        "shapes.py::every_job",
    ]


class _FakeWrapper:
    """run_shyelab that blocks until released, then reports one output file."""

    def __init__(self, output_dir: Path):
        self.release = asyncio.Event()
        self.finished = False
        self.output_dir = output_dir

    async def run_shyelab(self, path, output_path, options):
        await self.release.wait()
        out = self.output_dir / "out.nc"
        out.write_text("data")
        self.finished = True
        return SimpleNamespace(success=True, return_code=0, duration=0.1, output_files=[str(out)])


async def test_a_cancelled_caller_still_gets_the_run_finished_and_renamed(tmp_path):
    from shyfem_ui.services.postprocess_logic import run_shyelab_and_name

    wrapper = _FakeWrapper(tmp_path)
    input_file = tmp_path / "basin.shy"
    input_file.write_text("")
    done: list = []

    async def caller():
        result = await asyncio.shield(
            run_shyelab_and_name(wrapper, input_file, tmp_path, [], "extract_nc")
        )
        done.append(result)

    task = asyncio.create_task(caller())
    await asyncio.sleep(0)  # the caller is now waiting inside the shield
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert done == []  # the caller itself was cancelled ...
    wrapper.release.set()
    await asyncio.sleep(0.05)  # ... but the unit ran on
    assert wrapper.finished
    assert not (tmp_path / "out.nc").exists(), "the output was left under shyelab's name"
    assert (tmp_path / "basin.extract_nc.nc").exists()  # name_outputs: <input>.<operation>.<ext>


async def test_import_and_register_writes_the_records_even_if_the_caller_is_cancelled(
    tmp_path, monkeypatch
):
    from shyfem_ui.services import project_export

    release = asyncio.Event()
    recorded: list = []

    async def fake_import(zip_data, base_dir):
        await release.wait()
        return {"name": "p", "work_dir": str(tmp_path / "p")}

    monkeypatch.setattr(project_export, "import_project", fake_import)
    monkeypatch.setattr(
        project_export, "create_project_records", lambda result, owner_id: recorded.append(owner_id)
    )

    async def caller():
        await asyncio.shield(project_export.import_and_register(b"", tmp_path, owner_id=7))

    task = asyncio.create_task(caller())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await asyncio.sleep(0.05)
    assert recorded == [7]


def test_import_and_register_removes_the_folder_when_the_records_fail(tmp_path, monkeypatch):
    from shyfem_ui.services import project_export

    work_dir = tmp_path / "p"
    work_dir.mkdir()

    async def fake_import(zip_data, base_dir):
        return {"name": "p", "work_dir": str(work_dir)}

    def failing_records(result, owner_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(project_export, "import_project", fake_import)
    monkeypatch.setattr(project_export, "create_project_records", failing_records)
    with pytest.raises(RuntimeError, match="db down"):
        asyncio.run(project_export.import_and_register(b"", tmp_path, owner_id=None))
    assert not work_dir.exists()


@pytest.fixture
def jobs_db(tmp_path, monkeypatch):
    """A database of the test's own, with its tables. The session's database
    has none (conftest), so without this the queue's writes are real only if
    an earlier test happened to make the tables (#420)."""
    import shyfem_ui.config as cfg
    import shyfem_ui.db.base as dbb

    monkeypatch.setenv("SHYFEM_UI_DATABASE_URL", f"sqlite:///{tmp_path / 'jobs.db'}")
    monkeypatch.setattr(cfg, "_config", None)
    monkeypatch.setattr(dbb, "_engine", None)
    monkeypatch.setattr(dbb, "_SessionLocal", None)
    dbb.init_db()
    yield dbb
    if dbb._engine is not None:
        dbb._engine.dispose()


async def test_a_stop_of_several_jobs_reaches_them_all_even_if_the_caller_is_cancelled(
    tmp_path, monkeypatch, jobs_db
):
    """The unit of the ensemble's Stop All, cut while the queue writes the
    cancel of the first job (#411): shielded, it still cancels every job,
    records it and stops what runs them; each job announces its end once.

    The shield is the test's own: this pins the unit. That the pages await it
    so is pinned by the check above."""
    import threading
    from unittest.mock import MagicMock

    from shyfem_ui.models.project import Job
    from shyfem_ui.pages.ensemble import _cancel_jobs
    from shyfem_ui.services.job_local import LocalJobQueue
    from shyfem_ui.services.job_queue import JobSpec, JobStatus

    async def a_tool_that_runs_on(*args, **kwargs):
        await asyncio.sleep(3600)

    queue = LocalJobQueue(shyfem_dir=tmp_path, max_workers=2)
    queue._jobs.clear()
    queue._history_loaded = True  # nothing to load from the session's database
    queue.wrapper = MagicMock()
    queue.wrapper.run_command = a_tool_that_runs_on
    events: list = []
    queue.add_event_callback("t", events.append)

    ids = [
        await queue.submit(
            JobSpec(name=f"m{i}", tool_name="shypre", args=[], working_dir=tmp_path / f"m{i}")
        )
        for i in range(2)
    ]
    job_tasks = [queue._tasks[job_id] for job_id in ids]

    async def until(predicate) -> None:
        deadline = asyncio.get_running_loop().time() + 10
        while not predicate():
            assert asyncio.get_running_loop().time() < deadline, "condition not met in time"
            await asyncio.sleep(0.01)

    def announced(status) -> set[str]:
        return {e.job_id for e in events if e.kind == "status" and e.status == status}

    # Not the status in memory: the queue sets it before it writes the row, and
    # this test is not about a cancel that lands in between. The event comes
    # after the write.
    await until(lambda: announced(JobStatus.RUNNING) == set(ids))

    entered, release = threading.Event(), threading.Event()
    write_the_end = LocalJobQueue._finalize_row

    def held(self, job):
        entered.set()
        release.wait(10)
        return write_the_end(self, job)

    monkeypatch.setattr(LocalJobQueue, "_finalize_row", held)

    unit = asyncio.ensure_future(_cancel_jobs(queue, ids, user=None, is_server_mode=False))

    async def caller():
        await asyncio.shield(unit)

    task = asyncio.create_task(caller())
    await until(entered.is_set)  # the first job's cancel is being written
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()

    assert await asyncio.wait_for(unit, timeout=10) == (2, 0)
    await asyncio.wait_for(asyncio.gather(*job_tasks, return_exceptions=True), timeout=10)
    assert [queue._jobs[i].status for i in ids] == [JobStatus.CANCELLED] * 2
    assert all(t.done() for t in job_tasks)  # what ran the tools has stopped
    assert queue._running_count == 0
    ended = [e.job_id for e in events if e.kind == "status" and e.status == JobStatus.CANCELLED]
    assert sorted(ended) == sorted(ids)
    with jobs_db.db_session() as db:
        rows = {
            row.job_uuid: (row.status, row.error_message, row.completed_at is not None)
            for row in db.query(Job).all()
        }
    assert rows == {i: (JobStatus.CANCELLED, "Job was cancelled", True) for i in ids}


def test_the_unit_functions_are_what_the_pages_call():
    from shyfem_ui.pages import home, postprocess

    assert "run_shyelab_and_name(" in inspect.getsource(postprocess)
    assert "import_and_register(" in inspect.getsource(home)
