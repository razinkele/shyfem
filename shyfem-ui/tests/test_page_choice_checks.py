"""SEC-4: the Run, Ensemble, Partitioning and workflow handlers accept only
what their own widgets offer, whatever value a client sends.

A select or a number box limits what the browser offers, not what reaches
the server: ``Shiny.setInputValue`` sends any JSON value. The tests drive the
real page servers on a mock session with such values and check that nothing
is submitted, run or created.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shyfem_ui.services.run_logic import (
    MPI_PROCESSES,
    WORKFLOW_PROCESSES,
    count_problem,
    tool_choice_problem,
)

# ---------------------------------------------------------------------------
# The two checks
# ---------------------------------------------------------------------------

CHOICES = {"shyfem": "shyfem (Simulation)", "shypre": "shypre (Grid Prep)"}


@pytest.mark.parametrize("tool", ["shyfem", "shypre"])
def test_a_tool_of_the_list_passes(tool):
    assert tool_choice_problem(tool, CHOICES) is None


@pytest.mark.parametrize(
    "tool", ["shyparts", "rstinf", "shyfem-petsc", "", "shyfem ", None, 7, ["shyfem"], {"a": 1}]
)
def test_any_other_tool_value_is_refused(tool):
    # A list or a dict must not raise (unhashable in a dict lookup): an
    # exception here would close the user's session.
    assert tool_choice_problem(tool, CHOICES) == "Choose a tool from the list: shyfem, shypre."


@pytest.mark.parametrize("n", [2, 3, 128])
def test_a_count_in_range_passes(n):
    assert count_problem(n, "Number of Processes", (2, 128)) is None


@pytest.mark.parametrize("n", [1, 0, -4, 129, 10**12, 2.5, 4.0, "4", None, True, [4], {"n": 4}])
def test_any_other_count_is_refused(n):
    assert (
        count_problem(n, "Number of Processes", (2, 128))
        == "Number of Processes must be a whole number from 2 to 128."
    )


# ---------------------------------------------------------------------------
# The page servers on a mock session (no browser)
# ---------------------------------------------------------------------------


class _Queue:
    """Records submitted specs; answers every other call with nothing."""

    supports_events = False  # the pages then poll; no event feed

    def __init__(self):
        self.specs = []

    async def submit(self, spec):
        self.specs.append(spec)
        return f"job-{len(self.specs)}"

    async def list_jobs(self, *a, **k):
        return []

    async def get_status(self, *a, **k):
        return None

    async def get_output(self, *a, **k):
        return ""

    async def cancel(self, *a, **k):
        return False

    def add_progress_callback(self, *a, **k):
        pass

    def remove_progress_callback(self, *a, **k):
        pass


class _Page:
    """One page server on a real ``AppSession`` over a mock connection."""

    def __init__(self, ns, monkeypatch):
        from shiny import App, ui
        from shiny._connection import MockConnection
        from shiny.session._session import AppSession

        self.ns = ns
        self.sent: list[dict] = []
        self.notes: list[str] = []
        sent, notes = self.sent, self.notes

        class _Conn(MockConnection):
            async def send(self, message):
                sent.append(json.loads(message))

        monkeypatch.setattr(ui, "notification_show", lambda msg, *a, **k: notes.append(str(msg)))
        self.session = AppSession(App(ui.page_fluid(), None), "s1", _Conn())
        self.session.bookmark._restore_context_value = None
        self.scope = self.session.make_scope(ns)
        self.clicks: dict[str, int] = {}

    def start(self, server, buttons, inputs, *args, visible=(), **kwargs):
        from shiny.module import ResolvedId
        from shiny.session import session_context
        from shiny.types import ActionButtonValue

        # Shiny runs an output only once the browser has said it is shown.
        for name in visible:
            key = ResolvedId(f".clientdata_output_{self.ns}-{name}_hidden")
            self.session.input[key]._set(False)
        with session_context(self.session):
            for b in buttons:
                self.clicks[b] = 0
                self.scope.input[b]._set(ActionButtonValue(0))
            for k, v in inputs.items():
                self.scope.input[k]._set(v)
            server(self.ns, *args, **kwargs)

    def set(self, name, value):
        self.scope.input[name]._set(value)

    async def click(self, name, rounds=20):
        import asyncio

        from shiny import reactive
        from shiny.types import ActionButtonValue

        self.clicks[name] += 1
        self.scope.input[name]._set(ActionButtonValue(self.clicks[name]))
        # Shiny 1.9 sends outputs in a step of its own (`_output_flush`);
        # older versions in `_flush` (see test_visualize_results.py).
        send = getattr(self.session, "_output_flush", None) or self.session._flush
        for _ in range(rounds):
            await reactive.flush()
            await send()
            await asyncio.sleep(0.01)

    def output_html(self, name):
        full = f"{self.ns}-{name}"
        found = [
            m["values"][full]
            for m in self.sent
            if isinstance(m.get("values"), dict) and full in m["values"]
        ]
        return json.dumps(found)


def _config(home: Path):
    from shyfem_ui.config import Config

    return Config(_env_file=None, work_dir=str(home), deployment_mode="local")


def _tree(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


@pytest.fixture
def home(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "grid.grd").write_text("1 1 0 0.0 0.0\n")
    (work / "case.str").write_text("$title\nrun\ncase\ngrid\n$end\n")
    return tmp_path


# --- Run page: the job form ------------------------------------------------


def _run_page(home, monkeypatch, visible=(), **inputs):
    from shiny import reactive

    from shyfem_ui.pages import run
    from shyfem_ui.services import access_control

    monkeypatch.setattr(access_control, "editor_denied_reason", lambda *a, **k: None)
    # The model's STR checks need a real case; these tests are about the form.
    # The steps that copy the grid or the STR record that they were reached.
    steps = []
    real_stage = run.stage_tool_input

    def _stage(tool, path, workdir):
        steps.append("stage_tool_input")
        return real_stage(tool, path, workdir)

    def _checked(path, workdir, confine):
        steps.append("checked_str_for_run")
        return path

    monkeypatch.setattr(run, "validate_str", lambda sections: [])
    monkeypatch.setattr(run, "stage_tool_input", _stage)
    monkeypatch.setattr(run, "checked_str_for_run", _checked)
    work = home / "work"
    values = {
        "job_name": "j",
        "tool_select": "shypre",
        "input_file": str(work / "grid.grd"),
        "working_dir": str(work),
        "mpi_enabled": False,
        "solver_select": "sparskit",
        "restart_from": "",
    }
    values.update(inputs)
    queue = _Queue()
    page = _Page("r", monkeypatch)
    page.start(
        run.run_server,
        ["submit_btn", "wf_launch_btn"],
        values,
        _config(home),
        visible=visible,
        job_queue=queue,
        active_project=reactive.value({"id": 1, "name": "p", "work_dir": str(work)}),
        current_user=lambda: {"id": 1, "username": "u", "role": "user"},
    )
    page.steps = steps
    return page, queue


@pytest.mark.asyncio
async def test_run_page_submits_a_tool_of_its_list(home, monkeypatch):
    page, queue = _run_page(home, monkeypatch)
    await page.click("submit_btn")
    assert [s.tool_name for s in queue.specs] == ["shypre"]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["shyparts", "rstinf", "shyfem-petsc", ["shyfem"], None])
async def test_run_page_refuses_a_tool_not_on_its_list(home, monkeypatch, tool):
    page, queue = _run_page(home, monkeypatch, tool_select=tool)
    before = _tree(home)
    await page.click("submit_btn")
    assert queue.specs == []
    assert any(n.startswith("Choose a tool from the list: shyfem, shypre,") for n in page.notes)
    assert page.steps == [] and _tree(home) == before


@pytest.mark.asyncio
async def test_run_page_submits_its_process_count(home, monkeypatch):
    page, queue = _run_page(
        home,
        monkeypatch,
        tool_select="shyfem",
        input_file=str(home / "work" / "case.str"),
        mpi_enabled=True,
        mpi_np=4,
    )
    await page.click("submit_btn")
    assert [(s.tool_name, s.mpi_enabled, s.mpi_np) for s in queue.specs] == [("shyfem", True, 4)]
    assert page.steps == ["stage_tool_input", "checked_str_for_run"]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [None, 1, 129, 100000, 2.5, "4"])
async def test_run_page_refuses_a_process_count_off_its_box(home, monkeypatch, n):
    page, queue = _run_page(
        home,
        monkeypatch,
        tool_select="shyfem",
        input_file=str(home / "work" / "case.str"),
        mpi_enabled=True,
        mpi_np=n,
    )
    before = _tree(home)
    await page.click("submit_btn")
    assert queue.specs == []
    assert "Number of Processes must be a whole number from 2 to 128." in page.notes
    assert page.steps == [] and _tree(home) == before


@pytest.mark.asyncio
async def test_run_page_ignores_the_count_without_mpi(home, monkeypatch):
    page, queue = _run_page(
        home,
        monkeypatch,
        tool_select="shyfem",
        input_file=str(home / "work" / "case.str"),
        mpi_enabled=False,
        mpi_np=100000,
    )
    await page.click("submit_btn")
    assert [(s.mpi_enabled, s.mpi_np) for s in queue.specs] == [(False, 1)]


@pytest.mark.asyncio
async def test_run_page_process_box_has_the_checked_bounds(home, monkeypatch):
    page, _ = _run_page(
        home,
        monkeypatch,
        visible=["mpi_np_control"],
        tool_select="shyfem",
        mpi_enabled=True,
        mpi_np=4,
    )
    await page.click("submit_btn")  # flushes the outputs too
    html = page.output_html("mpi_np_control")
    low, high = MPI_PROCESSES
    assert f'min=\\"{low}\\"' in html and f'max=\\"{high}\\"' in html


# --- Run page: the workflow launcher -----------------------------------------


def _workflow_page(home, monkeypatch, mpi_np):
    from shyfem_ui.pages import run

    created = []

    async def _create(self, template_key, working_dir, params, **kw):
        created.append(dict(params))
        return "1"

    monkeypatch.setattr(run.WorkflowEngine, "create_workflow", _create)
    page, _ = _run_page(
        home,
        monkeypatch,
        wf_template="grid_only",
        wf_name="",
        wf_input_str="",
        wf_input_grd=str(home / "work" / "grid.grd"),
        wf_working_dir=str(home / "work" / "wf"),
        wf_mpi_np=mpi_np,
    )
    return page, created


@pytest.mark.asyncio
@pytest.mark.parametrize("n, sent", [(1, "1"), (8, "8"), (128, "128")])
async def test_workflow_passes_its_process_count(home, monkeypatch, n, sent):
    page, created = _workflow_page(home, monkeypatch, n)
    await page.click("wf_launch_btn")
    assert [p.get("mpi_np") for p in created] == [sent]


@pytest.mark.asyncio
async def test_an_empty_workflow_box_keeps_the_template_count(home, monkeypatch):
    page, created = _workflow_page(home, monkeypatch, None)
    await page.click("wf_launch_btn")
    assert len(created) == 1 and "mpi_np" not in created[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [0, -1, 129, 100000, 2.5, "8", True])
async def test_workflow_refuses_a_count_off_its_box(home, monkeypatch, n):
    page, created = _workflow_page(home, monkeypatch, n)
    before = _tree(home)
    await page.click("wf_launch_btn")
    assert created == []
    assert "MPI Processes must be a whole number from 1 to 128." in page.notes
    assert _tree(home) == before  # the working folder is not made either


def test_workflow_box_has_the_checked_bounds():
    from shyfem_ui.pages import run

    html = str(run.run_ui("r"))
    start = html.index('id="r-wf_mpi_np"')
    tag = html[html.rindex("<input", 0, start) : html.index(">", start)]
    low, high = WORKFLOW_PROCESSES
    assert f'min="{low}"' in tag and f'max="{high}"' in tag


# --- Ensemble page -------------------------------------------------------------


def _ensemble_page(home, monkeypatch, visible=(), **inputs):
    from shiny import reactive

    from shyfem_ui.pages import ensemble

    monkeypatch.setattr(ensemble, "editor_denied_reason", lambda *a, **k: None)
    values = {
        "tool_name": "shyfem",
        "mpi_enabled": False,
        "base_str_file": "",
        "working_dir": "",
        "ensemble_name": "e",
        "sweep_mode": "grid",
    }
    values.update(inputs)
    queue = _Queue()
    page = _Page("e", monkeypatch)
    page.start(
        ensemble.ensemble_server,
        ["submit_btn"],
        values,
        _config(home),
        visible=visible,
        job_queue=queue,
        active_project=reactive.value({"id": 1, "name": "p", "work_dir": str(home / "work")}),
        current_user=lambda: {"id": 1, "username": "u", "role": "user"},
    )
    return page, queue


# The handler's next check after the form: reaching it means the tool and the
# count were accepted.
_NEXT = "Base STR file is required"


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["shyfem", "shypre", "shyelab"])
async def test_ensemble_accepts_a_tool_of_its_list(home, monkeypatch, tool):
    page, _ = _ensemble_page(home, monkeypatch, tool_name=tool)
    await page.click("submit_btn")
    assert page.notes == [_NEXT]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["shyparts", "shybas", "shyfem-petsc", ["shyfem"], None])
async def test_ensemble_refuses_a_tool_not_on_its_list(home, monkeypatch, tool):
    page, queue = _ensemble_page(home, monkeypatch, tool_name=tool)
    await page.click("submit_btn")
    assert page.notes == ["Choose a tool from the list: shyfem, shypre, shyelab."]
    assert queue.specs == []


@pytest.mark.asyncio
async def test_ensemble_accepts_a_count_of_its_box(home, monkeypatch):
    page, _ = _ensemble_page(home, monkeypatch, mpi_enabled=True, mpi_np=8)
    await page.click("submit_btn")
    assert page.notes == [_NEXT]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [None, 1, 129, 100000, 2.5, "4"])
async def test_ensemble_refuses_a_count_off_its_box(home, monkeypatch, n):
    page, queue = _ensemble_page(home, monkeypatch, mpi_enabled=True, mpi_np=n)
    await page.click("submit_btn")
    assert page.notes == ["Processes must be a whole number from 2 to 128."]
    assert queue.specs == []


@pytest.mark.asyncio
async def test_ensemble_process_box_has_the_checked_bounds(home, monkeypatch):
    page, _ = _ensemble_page(
        home, monkeypatch, visible=["mpi_np_control"], mpi_enabled=True, mpi_np=4
    )
    await page.click("submit_btn")
    html = page.output_html("mpi_np_control")
    low, high = MPI_PROCESSES
    assert f'min=\\"{low}\\"' in html and f'max=\\"{high}\\"' in html


# --- Partitioning page -----------------------------------------------------------


def _partitioning_page(home, monkeypatch, n):
    from shiny import reactive

    from shyfem_ui.pages import partitioning

    monkeypatch.setattr(partitioning, "editor_denied_reason", lambda *a, **k: None)
    runs = []

    async def _run_shyparts(self, grd, workdir, np=4, **kw):
        runs.append(np)
        raise RuntimeError("not run in this test")

    monkeypatch.setattr(partitioning.ShyfemWrapper, "run_shyparts", _run_shyparts)
    logs = []
    monkeypatch.setattr(
        partitioning, "log_viewer_server", lambda id, value, *a, **k: logs.append(value)
    )
    page = _Page("p", monkeypatch)
    page.start(
        partitioning.partitioning_server,
        ["run_shyparts_btn"],
        {
            "grd_path": str(home / "work" / "grid.grd"),
            "output_dir": str(home / "work" / "parts"),
            "num_partitions": n,
        },
        _config(home),
        active_project=reactive.value({"id": 1, "name": "p", "work_dir": str(home / "work")}),
        current_user=lambda: {"id": 1, "username": "u", "role": "user"},
    )

    def log():
        with reactive.isolate():
            return logs[0].get()

    return page, runs, log


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [2, 4, 1024])
async def test_partitioning_runs_a_count_of_its_box(home, monkeypatch, n):
    page, runs, _ = _partitioning_page(home, monkeypatch, n)
    await page.click("run_shyparts_btn")
    assert runs == [n]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [None, 1, 1025, 10**9, 2.5, "4", True])
async def test_partitioning_refuses_a_count_off_its_box(home, monkeypatch, n):
    page, runs, log = _partitioning_page(home, monkeypatch, n)
    before = _tree(home)
    await page.click("run_shyparts_btn")
    assert runs == []
    assert log() == "Error: Number of Partitions must be a whole number from 2 to 1024."
    assert _tree(home) == before  # no output folder, no staged grid


def test_partitioning_box_has_the_checked_bounds():
    from shyfem_ui.pages import partitioning
    from shyfem_ui.services.partitioning_logic import PARTITIONS

    html = str(partitioning.partitioning_ui("p"))
    start = html.index('id="p-num_partitions"')
    tag = html[html.rindex("<input", 0, start) : html.index(">", start)]
    low, high = PARTITIONS
    assert f'min="{low}"' in tag and f'max="{high}"' in tag
