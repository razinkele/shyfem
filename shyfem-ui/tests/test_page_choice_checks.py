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
    choice_problem,
    count_problem,
)

# ---------------------------------------------------------------------------
# The two checks
# ---------------------------------------------------------------------------

CHOICES = {"shyfem": "shyfem (Simulation)", "shypre": "shypre (Grid Prep)"}


@pytest.mark.parametrize("tool", ["shyfem", "shypre"])
def test_a_tool_of_the_list_passes(tool):
    assert choice_problem(tool, CHOICES) is None


@pytest.mark.parametrize(
    "tool",
    [
        "shyparts",
        "rstinf",
        "shyfem-petsc",
        "",
        "shyfem ",
        None,
        7,
        ["shyfem"],
        ("shyfem",),
        {"a": 1},
    ],
)
def test_any_other_tool_value_is_refused(tool):
    # A list or a dict must not raise (unhashable in a dict lookup): an
    # exception here would close the user's session. Shiny hands a client's
    # JSON array to the page as a tuple.
    assert choice_problem(tool, CHOICES) == "Choose a tool from the list: shyfem, shypre."


def test_the_message_names_what_is_chosen():
    assert (
        choice_problem("x", {"grid_only": "Grid"}, "workflow template")
        == "Choose a workflow template from the list: grid_only."
    )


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
    # Each step that reads the STR, writes the restart copy, copies the grid
    # or pins the STR records that it was reached.
    steps = []
    real_parse, real_stage = run.StrParser.parse_file, run.stage_tool_input

    def _parse(path):
        steps.append("parse_file")
        return real_parse(path)

    def _restart(path, restart_from, workdir, until):
        steps.append("write_restart_str")
        return path

    def _stage(tool, path, workdir):
        steps.append("stage_tool_input")
        return real_stage(tool, path, workdir)

    def _checked(path, workdir, confine):
        steps.append("checked_str_for_run")
        return path

    monkeypatch.setattr(run.StrParser, "parse_file", staticmethod(_parse))
    monkeypatch.setattr(run, "validate_str", lambda sections: [])
    monkeypatch.setattr(run, "restart_selection_denied_reason", lambda *a, **k: None)
    monkeypatch.setattr(run, "write_restart_str", _restart)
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
@pytest.mark.parametrize(
    "tool", ["shyparts", "rstinf", "shyfem-petsc", ["shyfem"], ("shyfem",), {"a": 1}, None]
)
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
    assert page.steps == ["parse_file", "stage_tool_input", "checked_str_for_run"]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [None, 1, 129, 100000, 2.5, "4"])
async def test_run_page_refuses_a_process_count_off_its_box(home, monkeypatch, n):
    # With a restart chosen, so that every step before the submit is one
    # the refusal must come before: the STR read, the restart copy, the
    # grid copy and the pinned STR.
    page, queue = _run_page(
        home,
        monkeypatch,
        tool_select="shyfem",
        input_file=str(home / "work" / "case.str"),
        mpi_enabled=True,
        mpi_np=n,
        restart_from=str(home / "work" / "old.rst"),
        restart_until="2020-01-02",
    )
    before = _tree(home)
    await page.click("submit_btn")
    assert queue.specs == []
    assert "Number of Processes must be a whole number from 2 to 128." in page.notes
    assert page.steps == [] and _tree(home) == before


@pytest.mark.asyncio
async def test_run_page_with_a_restart_reaches_every_step(home, monkeypatch):
    # The control for the refusal above: the same form with a valid count.
    page, queue = _run_page(
        home,
        monkeypatch,
        tool_select="shyfem",
        input_file=str(home / "work" / "case.str"),
        mpi_enabled=True,
        mpi_np=4,
        restart_from=str(home / "work" / "old.rst"),
        restart_until="2020-01-02",
    )
    await page.click("submit_btn")
    assert len(queue.specs) == 1
    assert page.steps == [
        "parse_file",
        "write_restart_str",
        "stage_tool_input",
        "checked_str_for_run",
    ]


@pytest.mark.asyncio
async def test_run_page_ignores_a_stale_mpi_box_of_another_tool(home, monkeypatch):
    # MPI ticked and the box emptied while shyfem was chosen, then another
    # tool: the checkbox keeps its value on the server, but only shyfem runs
    # under MPI, so the empty box does not matter.
    page, queue = _run_page(home, monkeypatch, tool_select="shypre", mpi_enabled=True, mpi_np=None)
    await page.click("submit_btn")
    assert [(s.tool_name, s.mpi_enabled, s.mpi_np) for s in queue.specs] == [("shypre", False, 1)]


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


def _workflow_page(home, monkeypatch, mpi_np, template="grid_only"):
    from shyfem_ui.pages import run

    created = []

    async def _create(self, template_key, working_dir, params, **kw):
        created.append(dict(params))
        return "1"

    monkeypatch.setattr(run.WorkflowEngine, "create_workflow", _create)
    page, _ = _run_page(
        home,
        monkeypatch,
        wf_template=template,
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


@pytest.mark.asyncio
@pytest.mark.parametrize("template", ["nope", "", {"a": 1}, ("grid_only",), None])
async def test_workflow_refuses_a_template_not_on_its_list(home, monkeypatch, template):
    page, created = _workflow_page(home, monkeypatch, 4, template=template)
    before = _tree(home)
    await page.click("wf_launch_btn")
    assert created == []
    assert any(n.startswith("Choose a workflow template from the list: ") for n in page.notes)
    assert _tree(home) == before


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
    # The model's STR checks need a real case; these tests are about the form.
    monkeypatch.setattr(ensemble, "validate_str", lambda sections: [])
    monkeypatch.setattr(ensemble, "checked_str_for_run", lambda path, workdir, confine: path)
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
@pytest.mark.parametrize(
    "tool", ["shyparts", "shybas", "shyfem-petsc", ["shyfem"], ("shyfem",), {"a": 1}, None]
)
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
async def test_ensemble_refuses_a_working_folder_name_over_255_bytes(home, monkeypatch):
    # SEC-3: the name's OSError escaped the handler's `except ValueError`, and
    # Shiny closed the user's session.
    page, queue = _ensemble_page(
        home,
        monkeypatch,
        base_str_file=str(home / "work" / "case.str"),
        working_dir=str(home / "work" / ("e" * 300)),
    )
    unhandled = []
    real = page.session._unhandled_error

    async def record(e):
        unhandled.append(e)
        await real(e)

    monkeypatch.setattr(page.session, "_unhandled_error", record)
    await page.click("submit_btn")
    assert unhandled == []
    assert page.notes == ["This path cannot be used: File name too long"]
    assert queue.specs == []


@pytest.mark.asyncio
async def test_ensemble_ignores_a_stale_mpi_box_of_another_tool(home, monkeypatch):
    page, _ = _ensemble_page(home, monkeypatch, tool_name="shypre", mpi_enabled=True, mpi_np=None)
    await page.click("submit_btn")
    assert page.notes == [_NEXT]


def _sweep(home):
    """A form that reaches the queue: a base STR and one parameter, 2 values."""
    work = home / "work"
    (work / "base.str").write_text(
        "$title\n    sweep\n    base\n    grid\n$end\n"
        "$para\n    itanf = 0\n    itend = 3600\n    idt = 60\n    ilin = 0\n$end\n"
    )
    return {
        "base_str_file": str(work / "base.str"),
        "working_dir": str(work / "sweep"),
        "var_section_0": "para",
        "var_param_0": "ilin",
        "var_values_0": "0,1",
    }


@pytest.mark.asyncio
async def test_ensemble_submits_its_tool_and_count(home, monkeypatch):
    page, queue = _ensemble_page(home, monkeypatch, mpi_enabled=True, mpi_np=8, **_sweep(home))
    await page.click("submit_btn", rounds=60)
    assert [(s.tool_name, s.mpi_enabled, s.mpi_np) for s in queue.specs] == [
        ("shyfem", True, 8),
        ("shyfem", True, 8),
    ]


@pytest.mark.asyncio
async def test_ensemble_submits_another_tool_without_mpi(home, monkeypatch):
    page, queue = _ensemble_page(
        home, monkeypatch, tool_name="shyelab", mpi_enabled=True, mpi_np=None, **_sweep(home)
    )
    await page.click("submit_btn", rounds=60)
    assert [(s.tool_name, s.mpi_enabled, s.mpi_np) for s in queue.specs] == [
        ("shyelab", False, 1),
        ("shyelab", False, 1),
    ]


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


# --- Post-process page: the operation select ------------------------------------


def _postprocess_page(home, monkeypatch, operation, batch_files=1, **inputs):
    from shiny import reactive

    from shyfem_ui.pages import postprocess
    from shyfem_ui.services.shyfem_wrapper import CommandResult

    monkeypatch.setattr(postprocess, "editor_denied_reason", lambda *a, **k: None)
    work = home / "work"
    shys = []
    for i in range(batch_files):
        f = work / f"res{i}.shy"
        f.write_bytes(b"\0" * 8)
        shys.append(str(f))
    runs = []
    page = _Page("pp", monkeypatch)

    async def _run_and_name(wrapper, path, output_path, options, operation):
        runs.append((Path(path).name, list(options), operation))
        page.on_run(len(runs))
        return CommandResult(True, 0, "", "", "shyelab", str(output_path))

    monkeypatch.setattr(postprocess, "run_shyelab_and_name", _run_and_name)
    page.on_run = lambda n: None
    page.start(
        postprocess.postprocess_server,
        ["run_btn", "batch_run_btn"],
        {
            "operation": operation,
            "shy_path": shys[0],
            "batch_paths": tuple(shys),
            "output_dir": str(work / "out"),
            "custom_options": (),
            "tmin": "",
            "tmax": "",
            "ts_nodes": "",
            **inputs,
        },
        _config(home),
        active_project=reactive.value({"id": 1, "name": "p", "work_dir": str(work)}),
        current_user=lambda: {"id": 1, "username": "u", "role": "user"},
    )
    return page, runs


_PP_REFUSED = "Choose a shyelab operation from the list: info, extract_ts, extract_nc,"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "button, op, flags",
    [
        ("run_btn", "temporal_avg", ["-aver", "-out"]),
        ("run_btn", "extract_nc", ["-outformat", "nc"]),
        ("batch_run_btn", "spatial_avg", ["-averbas"]),
    ],
)
async def test_postprocess_runs_an_operation_of_its_list(home, monkeypatch, button, op, flags):
    page, runs = _postprocess_page(home, monkeypatch, op)
    await page.click(button)
    assert runs == [("res0.shy", flags, op)]


@pytest.mark.asyncio
@pytest.mark.parametrize("button", ["run_btn", "batch_run_btn"])
@pytest.mark.parametrize("op", ["bogus", "", None, ("info",), {"a": 1}, "info/../x"])
async def test_postprocess_refuses_an_operation_not_on_its_list(home, monkeypatch, button, op):
    page, runs = _postprocess_page(home, monkeypatch, op)
    before = _tree(home)
    await page.click(button)
    assert runs == []
    assert any(n.startswith(_PP_REFUSED) for n in page.notes), page.notes
    assert _tree(home) == before  # the output folder is not made either


@pytest.mark.asyncio
async def test_a_batch_names_every_file_after_the_checked_operation(home, monkeypatch):
    # Every file is run and named with the operation that was checked. A
    # browser cannot change the select while the batch waits (Shiny holds
    # its update until the running effect has ended); a client that sends
    # Shiny's upload messages itself can replace it at once, by a list
    # (tests/test_forged_inputs.py does that to the output folder).
    page, runs = _postprocess_page(home, monkeypatch, "spatial_avg", batch_files=2)
    page.on_run = lambda n: page.set("operation", "temporal_avg") if n == 1 else None
    await page.click("batch_run_btn")
    assert runs == [
        ("res0.shy", ["-averbas"], "spatial_avg"),
        ("res1.shy", ["-averbas"], "spatial_avg"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("button", ["run_btn", "batch_run_btn"])
async def test_postprocess_runs_the_chosen_custom_options(home, monkeypatch, button):
    # "custom" takes its options from a second field: the checked operation
    # must still bring them along.
    page, runs = _postprocess_page(home, monkeypatch, "custom", custom_options=("write", "verbose"))
    await page.click(button)
    assert runs == [("res0.shy", ["-write", "-verbose"], "custom")]


@pytest.mark.asyncio
async def test_postprocess_checks_the_operation_before_the_input_file(home, monkeypatch):
    # The input file does not exist: only the operation is refused, so the
    # check came before the path was looked at.
    page, runs = _postprocess_page(
        home, monkeypatch, "bogus", shy_path=str(home / "work" / "missing.shy")
    )
    await page.click("run_btn")
    assert runs == []
    assert len(page.notes) == 1 and page.notes[0].startswith(_PP_REFUSED), page.notes


@pytest.mark.asyncio
async def test_postprocess_logs_a_refused_operation_shortened(home, monkeypatch, caplog):
    page, runs = _postprocess_page(home, monkeypatch, "x" * 500)
    with caplog.at_level("WARNING", logger="shyfem_ui.pages.postprocess"):
        await page.click("run_btn")
    logged = [r.getMessage() for r in caplog.records if "refused operation" in r.getMessage()]
    assert logged == ["Post-process: refused operation " + repr("x" * 500)[:80]]
