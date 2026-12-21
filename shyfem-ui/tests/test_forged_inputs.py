"""SEC-3: a value only a forged client can send is refused, not a closed session.

A text box, a select or a file picker sends a string, a multi-select a list of
strings; ``Shiny.setInputValue`` sends any JSON value. A number, a list or an
object raised in ``.strip()``, ``.replace()``, ``Path()`` or ``len()``, and an
output folder that is a file raised in ``mkdir``: outside every handler's
``except`` clause, so Shiny closed the sender's session. The tests drive the
real page servers on a mock session (the harness of the SEC-4 tests) and check
that each such value is refused with a message, before anything is run or
made, and that the session's unhandled-error hook is never reached.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from shyfem_ui.services.run_logic import names_problem, text_problem
from tests.test_page_choice_checks import _config, _Page, _Queue, _tree

# What a client can send instead of a string (Shiny hands a JSON array over
# as a tuple).
NOT_TEXT = [7, 2.5, True, ("x",), {"a": 1}]
NOT_NAMES = [7, True, {"a": 1}, (7,), ({"a": 1},), ("ok", 3)]


def _watch(page, monkeypatch):
    """The errors that reached Shiny's unhandled-error hook (it closes the session)."""
    errors = []
    real = page.session._unhandled_error

    async def record(e):
        errors.append(e)
        await real(e)

    monkeypatch.setattr(page.session, "_unhandled_error", record)
    return errors


@pytest.fixture
def home(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "case.str").write_text("$title\nrun\ncase\ngrid\n$end\n")
    (work / "res0.shy").write_bytes(b"\0" * 8)
    (work / "res1.shy").write_bytes(b"\0" * 8)
    (work / "afile").write_text("x\n")
    (work / "a.rst").write_bytes(b"\0" * 8)
    return tmp_path


# --- the two checks ----------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "a b", None])
def test_text_and_an_unset_field_pass(value):
    assert text_problem(value, "Start Time") is None


@pytest.mark.parametrize("value", NOT_TEXT + [0, (), b"x"])
def test_anything_else_is_not_text(value):
    assert text_problem(value, "Start Time") == "Start Time must be text."


@pytest.mark.parametrize("value", [(), ("a",), ["a", "b"], None])
def test_a_list_of_text_passes(value):
    assert names_problem(value, "Files to process") is None


@pytest.mark.parametrize("value", NOT_NAMES + ["a", 0])
def test_anything_else_is_not_a_list_of_names(value):
    assert names_problem(value, "Files to process") == "Files to process must be a list of names."


# --- Post-process ----------------------------------------------------------------------

PP_BUTTONS = [
    "scan_btn",
    "run_btn",
    "batch_run_btn",
    "batch_convert_btn",
    "preset_quick_extract",
    "preset_full_analysis",
    "preset_netcdf_split",
]


def _pp(home, monkeypatch, **inputs):
    from shiny import reactive

    from shyfem_ui.pages import postprocess
    from shyfem_ui.services.shyfem_wrapper import CommandResult

    monkeypatch.setattr(postprocess, "editor_denied_reason", lambda *a, **k: None)
    work = home / "work"
    page = _Page("pp", monkeypatch)
    page.runs = []
    page.on_run = lambda n: None

    async def _run_and_name(wrapper, path, output_path, options, operation):
        page.runs.append((Path(path).name, Path(output_path).name, list(options)))
        page.on_run(len(page.runs))
        return CommandResult(True, 0, "", "", "shyelab", str(output_path))

    async def _command(*a, **k):
        page.runs.append(("scan", a, k))
        return CommandResult(True, 0, "", "", "shyelab", "")

    monkeypatch.setattr(postprocess, "run_shyelab_and_name", _run_and_name)
    values = {
        "operation": "temporal_avg",
        "shy_path": str(work / "res0.shy"),
        "batch_paths": (str(work / "res0.shy"),),
        "batch_convert_files": (str(work / "res0.shy"),),
        "output_dir": str(work / "out"),
        "custom_options": (),
        "tmin": "",
        "tmax": "",
        "ts_nodes": "",
    }
    values.update(inputs)

    class _Wrapper:
        run_command = staticmethod(_command)

    monkeypatch.setattr(postprocess, "ShyfemWrapper", lambda *a, **k: _Wrapper())
    page.start(
        postprocess.postprocess_server,
        PP_BUTTONS,
        values,
        _config(home),
        active_project=reactive.value({"id": 1, "name": "p", "work_dir": str(work)}),
        current_user=lambda: {"id": 1, "username": "u", "role": "user"},
    )
    return page


# (button, the field, its label, extra inputs): every handler that reads the field.
PP_TEXT = [
    ("scan_btn", "shy_path", "Output File", {}),
    ("run_btn", "shy_path", "Output File", {}),
    ("preset_quick_extract", "shy_path", "Output File", {}),
    ("run_btn", "output_dir", "Output Directory", {}),
    ("batch_run_btn", "output_dir", "Output Directory", {}),
    ("batch_convert_btn", "output_dir", "Output Directory", {}),
    ("preset_quick_extract", "output_dir", "Output Directory", {}),
    ("run_btn", "tmin", "Start Time", {}),
    ("run_btn", "tmax", "End Time", {}),
    ("batch_run_btn", "tmin", "Start Time", {}),
    ("preset_full_analysis", "tmax", "End Time", {}),
    ("run_btn", "ts_nodes", "Nodes", {"operation": "extract_ts"}),
    ("batch_run_btn", "ts_nodes", "Nodes", {"operation": "extract_ts"}),
    ("preset_quick_extract", "ts_nodes", "Nodes", {}),
]

PP_NAMES = [
    ("run_btn", "custom_options", "Options", {"operation": "custom"}),
    ("batch_run_btn", "custom_options", "Options", {"operation": "custom"}),
    ("batch_run_btn", "batch_paths", "Files to process", {}),
    ("batch_convert_btn", "batch_convert_files", "Files to convert", {}),
]


async def _refused(home, monkeypatch, button, inputs, message):
    page = _pp(home, monkeypatch, **inputs)
    errors = _watch(page, monkeypatch)
    before = _tree(home)
    await page.click(button)
    assert errors == []
    assert page.notes == [message]
    assert page.runs == []
    assert _tree(home) == before  # no output folder made either


@pytest.mark.asyncio
@pytest.mark.parametrize("value", NOT_TEXT)
@pytest.mark.parametrize("button, field, label, extra", PP_TEXT)
async def test_postprocess_refuses_a_field_that_is_not_text(
    home, monkeypatch, button, field, label, extra, value
):
    await _refused(home, monkeypatch, button, {**extra, field: value}, f"{label} must be text.")


@pytest.mark.asyncio
@pytest.mark.parametrize("value", NOT_NAMES)
@pytest.mark.parametrize("button, field, label, extra", PP_NAMES)
async def test_postprocess_refuses_a_list_that_is_not_of_names(
    home, monkeypatch, button, field, label, extra, value
):
    await _refused(
        home, monkeypatch, button, {**extra, field: value}, f"{label} must be a list of names."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("button", ["run_btn", "preset_quick_extract"])
@pytest.mark.parametrize(
    "where, reason", [("afile", "File exists"), ("afile/sub", "Not a directory")]
)
async def test_an_output_folder_that_cannot_be_made_is_refused(
    home, monkeypatch, button, where, reason
):
    await _refused(
        home,
        monkeypatch,
        button,
        {"output_dir": str(home / "work" / where)},
        f"Could not create the output folder: {reason}",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("button", ["run_btn", "batch_run_btn"])
async def test_a_missing_value_makes_no_output_folder(home, monkeypatch, button):
    # The options were built after the folder was made.
    from shyfem_ui.services.postprocess_logic import build_shyelab_options

    with pytest.raises(ValueError) as missing:
        build_shyelab_options(operation="extract_ts", op_flags=[], nodes="")
    await _refused(home, monkeypatch, button, {"operation": "extract_ts"}, str(missing.value))


@pytest.mark.asyncio
@pytest.mark.parametrize("button", ["batch_run_btn", "batch_convert_btn"])
async def test_a_batch_whose_output_folder_cannot_be_made_runs_nothing(home, monkeypatch, button):
    page = _pp(home, monkeypatch, output_dir=str(home / "work" / "afile"))
    errors = _watch(page, monkeypatch)
    before = _tree(home)
    await page.click(button)
    assert errors == []
    assert page.runs == []
    assert _tree(home) == before
    assert any("0/1 succeeded" in n for n in page.notes), page.notes


@pytest.mark.asyncio
@pytest.mark.parametrize("unset", ["", None])
@pytest.mark.parametrize(
    "button", ["run_btn", "batch_run_btn", "batch_convert_btn", "preset_quick_extract"]
)
async def test_an_empty_output_directory_is_still_the_input_files_folder(
    home, monkeypatch, button, unset
):
    page = _pp(home, monkeypatch, output_dir=unset)
    errors = _watch(page, monkeypatch)
    await page.click(button)
    assert errors == []
    assert page.runs and {r[1] for r in page.runs} == {"work"}


# The two tests below pin the code, not a fault a client can reach: the value a
# handler checks is the value it uses for every file and step. ``page.set``
# changes the input while the handler waits, which no client can do: Shiny
# (>= 1.9, the version pyproject.toml requires) holds a client's change until
# the running effect has ended.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "button, files",
    [("batch_run_btn", "batch_paths"), ("batch_convert_btn", "batch_convert_files")],
)
async def test_a_batch_uses_the_output_folder_it_checked(home, monkeypatch, button, files):
    work = home / "work"
    page = _pp(
        home,
        monkeypatch,
        **{files: (str(work / "res0.shy"), str(work / "res1.shy"))},
        output_dir=str(work / "out"),
    )
    page.on_run = lambda n: page.set("output_dir", str(work / "other")) if n == 1 else None
    await page.click(button)
    assert [r[1] for r in page.runs] == ["out", "out"]


@pytest.mark.asyncio
async def test_a_preset_uses_the_times_it_checked(home, monkeypatch):
    page = _pp(home, monkeypatch, tmin="10")
    page.on_run = lambda n: page.set("tmin", "99") if n == 1 else None
    await page.click("preset_full_analysis")
    assert len(page.runs) > 1
    assert all("99" not in r[2] for r in page.runs), page.runs


# --- Run page ---------------------------------------------------------------------------


def _run(home, monkeypatch, **inputs):
    from shiny import reactive

    from shyfem_ui.pages import run
    from shyfem_ui.services import access_control

    monkeypatch.setattr(access_control, "editor_denied_reason", lambda *a, **k: None)
    monkeypatch.setattr(run, "validate_str", lambda sections: [])
    monkeypatch.setattr(run, "checked_str_for_run", lambda path, workdir, confine: path)
    work = home / "work"
    values = {
        "job_name": "j",
        "tool_select": "shyfem",
        "input_file": str(work / "case.str"),
        "working_dir": str(work),
        "mpi_enabled": False,
        "solver_select": "sparskit",
        "restart_from": "",
        "restart_until": "",
    }
    values.update(inputs)
    queue = _Queue()
    page = _Page("r", monkeypatch)
    page.start(
        run.run_server,
        ["submit_btn", "wf_launch_btn"],
        values,
        _config(home),
        job_queue=queue,
        active_project=reactive.value({"id": 1, "name": "p", "work_dir": str(work)}),
        current_user=lambda: {"id": 1, "username": "u", "role": "user"},
    )
    return page, queue


@pytest.mark.asyncio
@pytest.mark.parametrize("value", NOT_TEXT)
@pytest.mark.parametrize(
    "field, label, extra",
    [
        ("job_name", "Job Name", {}),
        ("input_file", "Input STR File", {}),
        ("working_dir", "Working Directory", {}),
        ("restart_from", "Continue from job", {}),
        # Read only for a run that continues from a (real) restart file.
        ("restart_until", "Continue until", {"restart_from": "a.rst"}),
    ],
)
async def test_run_refuses_a_field_that_is_not_text(home, monkeypatch, field, label, extra, value):
    from shyfem_ui.pages import run

    # Past the job list check, the value reached write_restart_str's .strip().
    monkeypatch.setattr(run, "restart_selection_denied_reason", lambda *a, **k: None)
    extra = {key: str(home / "work" / name) for key, name in extra.items()}
    page, queue = _run(home, monkeypatch, **{**extra, field: value})
    errors = _watch(page, monkeypatch)
    before = _tree(home)
    await page.click("submit_btn")
    assert errors == []
    assert page.notes == [f"{label} must be text."]
    assert queue.specs == []
    assert _tree(home) == before


# --- Import Grid ------------------------------------------------------------------------


@pytest.fixture
def grid_db(tmp_path, monkeypatch):
    import shyfem_ui.config as cfg_mod
    import shyfem_ui.db.base as db_mod
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Project

    monkeypatch.setenv("SHYFEM_UI_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("SHYFEM_UI_SHYFEM_DIR", str(tmp_path))
    monkeypatch.setenv("SHYFEM_UI_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("SHYFEM_UI_DEPLOYMENT_MODE", "local")
    cfg_mod._config = None
    db_mod._engine = None
    db_mod._SessionLocal = None
    db_mod.init_db()
    work = tmp_path / "work" / "proj"
    (work / "INPUT").mkdir(parents=True)
    (work / "INPUT" / "mesh.grd").write_text("1 1 0 0.0 0.0\n")
    with db_session() as db:
        p = Project(name="proj", work_dir=str(work))
        db.add(p)
        db.flush()
        pid = p.id
    yield pid, work
    db_mod._engine = None
    db_mod._SessionLocal = None
    cfg_mod._config = None


async def _import(tmp_path, monkeypatch, pid, **inputs):
    from shiny import ui

    from shyfem_ui.config import Config
    from shyfem_ui.pages import home as home_page
    from shyfem_ui.services import access_control, project_context

    real_load = project_context.load_project_context
    monkeypatch.setattr(access_control, "editor_denied_reason", lambda *a, **k: None)
    monkeypatch.setattr(
        project_context,
        "load_project_context",
        lambda project_id, user=None: real_load(project_id, user=user, is_server_mode=False),
    )
    monkeypatch.setattr(ui, "modal_remove", lambda *a, **k: None)
    page = _Page("home", monkeypatch)
    page.start(
        home_page.home_server,
        ["import_confirm_btn"],
        {"import_project_id": str(pid), "import_grid_name": "", **inputs},
        Config(_env_file=None, work_dir=str(tmp_path / "work"), deployment_mode="local"),
    )
    errors = _watch(page, monkeypatch)
    before = _tree(tmp_path / "work")
    await page.click("import_confirm_btn")
    assert errors == []
    assert _tree(tmp_path / "work") == before  # nothing copied, no GRID folder
    return page


def _grid_rows(pid):
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Grid

    with db_session() as db:
        return db.query(Grid).filter(Grid.project_id == pid).count()


@pytest.mark.asyncio
@pytest.mark.parametrize("value", NOT_TEXT)
async def test_import_grid_refuses_a_grid_name_that_is_not_text(
    tmp_path, monkeypatch, grid_db, value
):
    pid, work = grid_db
    page = await _import(
        tmp_path,
        monkeypatch,
        pid,
        import_grd_path=str(work / "INPUT" / "mesh.grd"),
        import_grid_name=value,
    )
    assert page.notes == ["Grid Name must be text."]
    assert _grid_rows(pid) == 0


@pytest.mark.asyncio
async def test_import_grid_reads_an_unset_grid_name_as_empty(tmp_path, monkeypatch, grid_db):
    # An unset name is the file's own name, as "" is (it raised in .strip()).
    from shiny import ui

    from shyfem_ui.config import Config
    from shyfem_ui.pages import home as home_page
    from shyfem_ui.services import access_control, project_context

    pid, work = grid_db
    real_load = project_context.load_project_context
    monkeypatch.setattr(access_control, "editor_denied_reason", lambda *a, **k: None)
    monkeypatch.setattr(
        project_context,
        "load_project_context",
        lambda project_id, user=None: real_load(project_id, user=user, is_server_mode=False),
    )
    monkeypatch.setattr(ui, "modal_remove", lambda *a, **k: None)
    page = _Page("home", monkeypatch)
    page.start(
        home_page.home_server,
        ["import_confirm_btn"],
        {
            "import_project_id": str(pid),
            "import_grid_name": None,
            "import_grd_path": str(work / "INPUT" / "mesh.grd"),
        },
        Config(_env_file=None, work_dir=str(tmp_path / "work"), deployment_mode="local"),
    )
    errors = _watch(page, monkeypatch)
    await page.click("import_confirm_btn")
    assert errors == []
    assert (work / "GRID" / "mesh.grd").exists()
    assert _grid_rows(pid) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("value", NOT_TEXT)
async def test_import_grid_refuses_a_grid_file_that_is_not_text(
    tmp_path, monkeypatch, grid_db, value
):
    pid, work = grid_db
    page = await _import(tmp_path, monkeypatch, pid, import_grd_path=value)
    assert page.notes == ["Grid File must be text."]
    assert _grid_rows(pid) == 0


@pytest.mark.asyncio
async def test_import_grid_refuses_when_grid_is_a_file(tmp_path, monkeypatch, grid_db):
    pid, work = grid_db
    (work / "GRID").write_text("an upload named GRID\n")
    from shiny import ui

    from shyfem_ui.config import Config
    from shyfem_ui.pages import home as home_page
    from shyfem_ui.services import access_control, project_context

    real_load = project_context.load_project_context
    monkeypatch.setattr(access_control, "editor_denied_reason", lambda *a, **k: None)
    monkeypatch.setattr(
        project_context,
        "load_project_context",
        lambda project_id, user=None: real_load(project_id, user=user, is_server_mode=False),
    )
    monkeypatch.setattr(ui, "modal_remove", lambda *a, **k: None)
    page = _Page("home", monkeypatch)
    page.start(
        home_page.home_server,
        ["import_confirm_btn"],
        {
            "import_project_id": str(pid),
            "import_grid_name": "",
            "import_grd_path": str(work / "INPUT" / "mesh.grd"),
        },
        Config(_env_file=None, work_dir=str(tmp_path / "work"), deployment_mode="local"),
    )
    errors = _watch(page, monkeypatch)
    await page.click("import_confirm_btn")
    assert errors == []
    assert page.notes == ["Could not create the GRID folder: File exists"]
    assert (work / "GRID").read_text() == "an upload named GRID\n"
    assert _grid_rows(pid) == 0
