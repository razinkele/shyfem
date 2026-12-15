"""Where the STR path check runs, and the three readers of ``$title`` that
now read it as the model does (``str_paths.core_title_lines``).

Each submit path (Run, Ensemble, workflow launch) checks the STR the job will
run and gives the job the server copy of the checked bytes.
"""

import inspect
import re
from pathlib import Path

import pytest

from shyfem_ui.services.parser_str import StrParser

TITLE_WITH_COMMENT = """$title
        Curonian test
! the run name follows
        curonian29
\tcuronian29
$end
$para
        itanf  = '1993-01-01'   itend = '1993-02-01'\tidt = '5m'
        idtrst = -1
$end
"""


# ── Continue from job ────────────────────────────────────────────────


def _continue(tmp_path, text):
    from shyfem_ui.services.run_logic import write_restart_str

    d = tmp_path / "proj"
    d.mkdir()
    (d / "run.str").write_text(text)
    (d / "curonian29.rst").write_text("")
    return write_restart_str(d / "run.str", str(d / "curonian29.rst"), d, "1993-03-01")


def test_continuation_renames_the_run_name_the_model_reads(tmp_path):
    derived = _continue(tmp_path, TITLE_WITH_COMMENT)
    raw = StrParser.parse_file(derived).sections["title"].raw_lines
    assert "! the run name follows" in raw
    assert "        curonian29_c1" in raw


def test_continuation_refuses_a_run_name_with_a_slash(tmp_path):
    text = TITLE_WITH_COMMENT.replace("        curonian29\n\tcur", "        /tmp/x/run\n\tcur")
    with pytest.raises(ValueError, match="run name"):
        _continue(tmp_path, text)


# ── Ensemble: relative paths of a member ─────────────────────────────


def test_member_relocation_moves_the_basin_line_the_model_reads(tmp_path):
    from shyfem_ui.pages.ensemble import _relocate_member_paths

    base = tmp_path / "base"
    (base / "GRID").mkdir(parents=True)
    (base / "GRID" / "b.bas").write_text("")
    run_dir = base / "ens" / "dt_10"
    run_dir.mkdir(parents=True)
    text = "$title\n        t\n! note\n        run1\n        GRID/b\n$end\n"
    s = StrParser.parse(text)
    _relocate_member_paths(s, base, run_dir)
    raw = s.sections["title"].raw_lines
    assert raw[1] == "! note"
    assert raw[2] == "        run1"
    assert raw[3] == "        ../../GRID/b.bas"


# ── Full Simulation Pipeline: the basin of the STR ───────────────────


def test_workflow_basin_is_the_model_title_line_3(tmp_path):
    from shyfem_ui.services.workflow import basin_grid_for_str

    (tmp_path / "GRID").mkdir()
    (tmp_path / "GRID" / "b.grd").write_text("")
    s = tmp_path / "run.str"
    # The model takes the no-break-space line as the run name.
    s.write_text("$title\n        t\n ! x\n        GRID/b\n$end\n")
    assert basin_grid_for_str(s, tmp_path) == tmp_path / "GRID" / "b.grd"


# ── validator ────────────────────────────────────────────────────────


def test_validator_reports_a_run_name_with_a_slash():
    from shyfem_ui.services.str_validator import validate_str

    s = StrParser.parse("$title\n  t\n  ../x/run1\n  basin\n$end\n")
    errors = [m.message for m in validate_str(s.sections) if m.level == "error"]
    assert any("run name" in m for m in errors), errors


def test_validator_accepts_a_plain_run_name():
    from shyfem_ui.services.str_validator import validate_str

    s = StrParser.parse("$title\n  t\n  run1\n  basin\n$end\n")
    assert not [m for m in validate_str(s.sections) if "run name" in m.message]


# ── the submit paths ─────────────────────────────────────────────────


def _source_between(module, start: str, end: str) -> str:
    src = inspect.getsource(module)
    i = src.index(start)
    return src[i : src.index(end, i)]


def test_run_page_runs_the_checked_copy():
    from shyfem_ui.pages import run

    body = _source_between(run, "async def _submit_job", "job_queue.submit(spec)")
    assert "checked_str_for_run(" in body
    check = body.index("checked_str_for_run(")
    assert body.index("write_restart_str(") < check
    assert body.index("stage_tool_input(") < check
    assert check < body.index("build_job_spec(")
    # Applied for both model binaries and for any .str, outside the
    # preflight's try/except that submits anyway.
    gate = body[body.rindex("\n", 0, body.rindex("if ", 0, check)) : check]
    assert "STR_TOOLS" in gate and ".str" in gate


def test_run_page_str_tools_are_the_model_binaries():
    from shyfem_ui.pages.run import STR_TOOLS

    assert {"shyfem", "shyfem-petsc"} <= set(STR_TOOLS)


def test_each_ensemble_member_runs_its_checked_copy():
    from shyfem_ui.pages import ensemble

    src = inspect.getsource(ensemble)
    m = re.search(r"for i, \(combo, run_dir\) in enumerate\(.*\):\n\s*# Create a modified", src)
    body = src[m.start() : src.index("job_queue.submit(spec)", m.start())]
    check = body.index("checked_str_for_run(")
    assert body.index("StrParser.save(") < check < body.index("JobSpec(")
    spec = body[body.index("JobSpec(") :]
    assert "args=[str(run_input)]" in spec


def test_workflow_launch_runs_the_checked_copy():
    from shyfem_ui.pages import run

    body = _source_between(run, "async def _launch_workflow", "@render.ui")
    check = body.index("checked_str_for_run(")
    assert body.index('params["input_str"] = ') < check < body.index("create_workflow(")
    # Only for templates that run the STR: a hidden picker keeps its value.
    gate = body[body.rindex("\n", 0, body.rindex("if ", 0, check)) : check]
    assert "template_uses_input_str(" in gate


def test_templates_that_run_the_str():
    from shyfem_ui.services.workflow import WORKFLOW_TEMPLATES, template_uses_input_str

    assert template_uses_input_str("full_simulation")
    assert template_uses_input_str("simulation_postprocess")
    assert not template_uses_input_str("grid_only")
    assert not template_uses_input_str("no_such_template")
    for key, tpl in WORKFLOW_TEMPLATES.items():
        runs_str = any("{input_str}" in a for s in tpl["steps"] for a in s.args_template)
        assert template_uses_input_str(key) == runs_str


def test_title_readers_share_the_model_reader():
    from shyfem_ui.pages import ensemble
    from shyfem_ui.services import run_logic, str_validator, workflow

    for module in (run_logic, ensemble, workflow, str_validator):
        assert "core_title_line" in inspect.getsource(module), module.__name__


def test_pinned_copy_path_is_absolute(tmp_path, monkeypatch):
    from shyfem_ui.services import str_paths

    monkeypatch.setattr(
        str_paths, "get_config", lambda: type("C", (), {"job_state_dir": tmp_path / "s"})()
    )
    src = tmp_path / "w" / "run.str"
    src.parent.mkdir()
    src.write_bytes(b"$title\n t\n run1\n b\n$end\n")
    pinned = str_paths.checked_str_for_run(src, src.parent, lambda p, for_write=False: Path(p))
    assert pinned.is_absolute()
