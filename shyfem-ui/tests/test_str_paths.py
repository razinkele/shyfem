"""The paths an STR names must lie in the user's folders.

The model writes every output as ``<run name>.<ext>`` in its working folder,
and reads the basin (``$title`` line 3) and every file value from where they
point. ``str_paths`` reads the STR the way the model does (not through the
UI's parser, which splits lines and sections differently) and refuses a run
name with a ``/`` and any basin or quoted value that resolves outside the
folders the user may read.
"""

import os
import stat
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from shyfem_ui.config import Config
from shyfem_ui.db.base import Base

PARA = "$para\n\titanf = 0  itend = 600  idt = 300\n$end\n"


def _str(title_lines: list[str], rest: str = PARA) -> bytes:
    return ("$title\n" + "".join(f"{x}\n" for x in title_lines) + "$end\n\n" + rest).encode()


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "users" / "alice"
    (h / "proj").mkdir(parents=True)
    (tmp_path / "users" / "bob" / "proj").mkdir(parents=True)
    return h


def _confine_to(root: Path, *read_only: Path):
    """Like Config.confine_path: reads also in ``read_only``, writes in ``root``."""

    def confine(path: Path, for_write: bool = False) -> Path:
        resolved = Path(path).resolve()
        roots = [root] if for_write else [root, *read_only]
        if not any(resolved.is_relative_to(r.resolve()) for r in roots):
            raise ValueError(f"Path '{path}' is outside your home directory")
        return resolved

    return confine


def _problems(data: bytes, home: Path) -> list[str]:
    from shyfem_ui.services.str_paths import str_path_problems

    return str_path_problems(data, home / "proj", _confine_to(home))


# ── $title as the model reads it ─────────────────────────────────────


@pytest.mark.parametrize(
    "lines, run_name",
    [
        (["  t", "  run1", "  GRID/b"], "run1"),
        (["  t", "! note", "  run1", "  GRID/b"], "run1"),
        (["  t", "# note", "  run1", "  GRID/b"], "run1"),
        (["  t", "\t! note", "  run1", "  GRID/b"], "run1"),
        (["  t", "", "   ", "  run1", "  GRID/b"], "run1"),
        # Only blanks and tabs are white space to the model: a line that
        # starts with a no-break space is the run name, comment sign or not.
        (["  t", " ! x", "  GRID/b"], " ! x"),
        # A comment after the run name is part of the name.
        (["  t", "  run1 ! note", "  GRID/b"], "run1 ! note"),
        (["  t", "  run1\r", "  GRID/b\r"], "run1"),
    ],
)
def test_title_lines_as_the_model_reads_them(lines, run_name):
    from shyfem_ui.services.str_paths import core_title_lines

    assert core_title_lines(lines)[1] == run_name


# ── run name ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name",
    ["../elsewhere/escaped", "/data/shyfem/bob/proj/run1", "sub/run1", "run1/"],
)
def test_a_run_name_with_a_slash_is_refused(home, name):
    problems = _problems(_str(["  t", f"  {name}", "  basin"]), home)
    assert any("run name" in p for p in problems), problems


@pytest.mark.parametrize("name", ["run1", "mm_hyd_00", "run 1", "run1 ! note", "a.b-c"])
def test_a_plain_run_name_passes(home, name):
    assert _problems(_str(["  t", f"  {name}", "  basin"]), home) == []


def test_the_run_name_the_model_reads_is_the_one_checked(home):
    # The UI parser's view (non-empty lines) would take "! x" as the run name.
    data = _str(["  t", "! x", "  ../../bob/proj/run1", "  basin"])
    assert any("run name" in p for p in _problems(data, home))


def test_a_run_name_after_a_no_break_space_line_is_checked(home):
    # The model takes the no-break-space line as the run name; its "/" counts.
    data = _str(["  t", " ! /../../bob/proj/run1", "  basin"])
    assert any("run name" in p for p in _problems(data, home))


def test_an_and_title_header_is_a_title(home):
    data = b"&title\n  t\n  ../x/run1\n  basin\n$end\n" + PARA.encode()
    assert any("run name" in p for p in _problems(data, home))


# ── basin ────────────────────────────────────────────────────────────


def test_a_basin_outside_the_users_folders_is_refused(home):
    data = _str(["  t", "  run1", "  ../../bob/proj/GRID/b"])
    assert any("basin" in p for p in _problems(data, home))


def test_a_basin_in_the_users_folders_passes(home):
    assert _problems(_str(["  t", "  run1", "  ../GRID/b"]), home) == []


@pytest.mark.parametrize(
    "basin, refused",
    [
        ("../../bob/proj/GRID/b.bas", False),
        # Given a .grd, or no extension, the model may make the .bas itself
        # and write it next to the grid.
        ("../../bob/proj/GRID/b", True),
        ("../../bob/proj/GRID/b.grd", True),
    ],
)
def test_a_basin_the_model_may_write_must_be_writable(home, tmp_path, basin, refused):
    from shyfem_ui.services.str_paths import str_path_problems

    shared = tmp_path / "users" / "bob" / "proj"
    confine = _confine_to(home, shared)
    problems = str_path_problems(_str(["  t", "  run1", f"  {basin}"]), home / "proj", confine)
    assert bool(problems) == refused, problems


def test_lgrini_is_created_when_missing_so_it_must_be_writable(home, tmp_path):
    from shyfem_ui.services.str_paths import str_path_problems

    shared = tmp_path / "users" / "bob" / "proj"
    confine = _confine_to(home, shared)
    read = _with("$name\n\twind = '../../bob/proj/w.win'\n$end\n")
    created = _with("$lagrg\n\tlgrini = '../../bob/proj/l.shy'\n$end\n")
    assert str_path_problems(read, home / "proj", confine) == []
    assert str_path_problems(created, home / "proj", confine)


@pytest.mark.parametrize(
    "lines",
    [
        # A value without a name of its own belongs to the name before it,
        # on its line or an earlier one, with a quoted value or not.
        "\tlgrini = 'l.shy'\n\t'../../bob/proj/l.shy'\n",
        "\twind = '../../bob/proj/w.win'  lgrini = 0\n\t'../../bob/proj/l.shy'\n",
        "\tLGRINI = 'l.shy' '../../bob/proj/l.shy'\n",
        # The model reads the "=" and the value on a later line too, past
        # blank and comment lines (nls_read_assignment).
        "\tlgrini\n\t= '../../bob/proj/l.shy'\n",
        "\tlgrini\n! a note\n\n\t=\n\t'../../bob/proj/l.shy'\n",
    ],
)
def test_a_value_continuing_lgrini_must_be_writable(home, tmp_path, lines):
    from shyfem_ui.services.str_paths import str_path_problems

    confine = _confine_to(home, tmp_path / "users" / "bob" / "proj")
    problems = str_path_problems(_with(f"$lagrg\n{lines}$end\n"), home / "proj", confine)
    assert any("lgrini" in p for p in problems), problems


def test_a_value_after_another_name_is_not_lgrini(home, tmp_path):
    from shyfem_ui.services.str_paths import str_path_problems

    confine = _confine_to(home, tmp_path / "users" / "bob" / "proj")
    text = "$lagrg\n\tlgrini = 'l.shy'  lgrtrj = 0\n\t'../../bob/proj/t.dat'\n$end\n"
    assert str_path_problems(_with(text), home / "proj", confine) == []


@pytest.mark.parametrize(
    "lines",
    [
        "\tpetsc_zcfg\n\t= 'z.rc'\n",
        "\tpetsc_zcfg\n! a note\n\t= 'z.rc'\n",
        "\twind = ''\n\tpetsc_zcfg\n\t= 'z.rc'\n",
    ],
)
def test_a_refused_key_with_its_value_on_a_later_line(home, lines):
    problems = _problems(_with(f"$name\n{lines}$end\n"), home)
    assert any("petsc_zcfg" in p for p in problems), problems


@pytest.mark.parametrize("key", ["petsc_zcfg", "amgx_zcfg", "bioaow", "bioaos"])
def test_files_that_name_more_files_are_refused(home, key):
    problems = _problems(_with(f"$name\n\t{key} = 'inside.txt'\n$end\n"), home)
    assert any(key in p for p in problems), problems
    assert _problems(_with(f"$name\n\t{key} = ''\n$end\n"), home) == []


def test_a_basin_whose_bas_file_links_outside_is_refused(home, tmp_path):
    outside = tmp_path / "users" / "bob" / "proj" / "b.bas"
    outside.write_text("")
    (home / "proj" / "b.bas").symlink_to(outside)
    assert any("basin" in p for p in _problems(_str(["  t", "  run1", "  b"]), home))


# ── quoted values in every section ───────────────────────────────────


def _with(section_text: str) -> bytes:
    return _str(["  t", "  run1", "  basin"], PARA + section_text)


@pytest.mark.parametrize(
    "section_text",
    [
        "$name\n\trestrt = '../../bob/proj/run1.rst'\n$end\n",
        '$name\n\twind = "/data/shyfem/bob/proj/w.win"\n$end\n',
        # Second $name section: the UI parser keeps only the first.
        "$name\n\twind = 'w.win'\n$end\n$name\n\trestrt = '../../bob/proj/r.rst'\n$end\n",
        # A header the UI parser does not read as a section.
        "$name-x\n\trestrt = '../../bob/proj/r.rst'\n$end\n",
        "&name\n\trestrt = '../../bob/proj/r.rst'\n$end\n",
        "$bound1\n\tboundn = '../../bob/proj/b.dat'\n$end\n",
        # A doubled quote is a quote inside the value.
        "$name\n\trestrt = 'it''s/../../../bob/proj/r.rst'\n$end\n",
        # Python's splitlines() breaks at \\x0c, the model does not: split
        # there, the quote of 'a\\x0c' would hide the restrt value.
        "$name\n\twind = 'a\x0c'  restrt = '../../bob/proj/r.rst'\n$end\n",
        # A list of two texts.
        "$name\n\twind = 'w.win' '../../bob/proj/w2.win'\n$end\n",
        # Several pairs on one line.
        "$name\n\twind = 'w.win'  rain = '../../bob/proj/r.dat'\n$end\n",
    ],
)
def test_a_quoted_value_outside_the_users_folders_is_refused(home, section_text):
    problems = _problems(_with(section_text), home)
    assert problems and all("outside" in p for p in problems), problems


@pytest.mark.parametrize(
    "section_text",
    [
        "$name\n\twind = 'input/w.win'  restrt = '../other_run/r.rst'\n$end\n",
        "$name\n! wind = '/data/shyfem/bob/proj/w.win'\n$end\n",
        "$name\n\twind = 'w.win'  ! was '/data/shyfem/bob/proj/w.win'\n$end\n",
        "$name\n\twind = 'w.win'  # was '/data/shyfem/bob/proj/w.win'\n$end\n",
        "$para\n\titanf = '2020-01-01::00:00:00'  idt = '300s'\n$end\n",
        # Text between sections is not read by the model.
        "notes: data from /data/shyfem/bob/proj\n$name\n\twind = 'w.win'\n$end\n",
    ],
)
def test_values_inside_the_users_folders_and_comments_pass(home, section_text):
    assert _problems(_with(section_text), home) == []


def test_bytes_that_are_not_utf8_do_not_break_the_check(home):
    head = _str(["  t", "  run1", "  basin"])
    assert _problems(head + b"$name\n\twind = 'w\xff.win'\n$end\n", home) == []
    assert _problems(head + b"$name\n\twind = '../../bob/\xff.win'\n$end\n", home)


# ── with the real confine_path ───────────────────────────────────────


def _server_config(tmp_path: Path) -> Config:
    for d in ("users", "work", "shyfem"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    return Config(
        _env_file=None,
        deployment_mode="server",
        user_data_root=tmp_path / "users",
        work_dir=tmp_path / "work",
        shyfem_dir=tmp_path / "shyfem",
        default_admin_password="strongpass123",
        job_state_dir=tmp_path / "state",
    )


def _empty_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)


def test_confine_path_refuses_another_users_files(tmp_path):
    from shyfem_ui.services.str_paths import str_path_problems

    cfg = _server_config(tmp_path)
    alice = {"id": 1, "username": "alice", "role": "user"}
    work = tmp_path / "users" / "alice" / "proj"
    work.mkdir(parents=True)
    factory = _empty_db()

    def confine(p, for_write=False):
        return cfg.confine_path(p, alice, for_write=for_write, session_factory=factory)

    good = _str(["  t", "  run1", "  GRID/b"], PARA + "$name\n\twind = 'w.win'\n$end\n")
    bad = _str(["  t", "  run1", "  ../../bob/proj/GRID/b"])
    assert str_path_problems(good, work, confine) == []
    assert str_path_problems(bad, work, confine)


# ── the file the job runs ────────────────────────────────────────────


def test_the_job_runs_a_server_copy_of_the_checked_bytes(home, tmp_path, monkeypatch):
    from shyfem_ui.services import str_paths

    state = tmp_path / "state"
    monkeypatch.setattr(str_paths, "_pin_dir", lambda: _make_pin_dir(state))
    src = home / "proj" / "run.str"
    data = _str(["  t", "  run1", "  GRID/b"])
    src.write_bytes(data)

    pinned = str_paths.checked_str_for_run(src, home / "proj", _confine_to(home))
    src.write_bytes(_str(["  t", "  ../../bob/proj/run1", "  GRID/b"]))

    assert pinned.read_bytes() == data
    assert pinned.is_relative_to(state)
    assert not pinned.is_relative_to(home)
    assert pinned.suffix == ".str"


def _make_pin_dir(state: Path) -> Path:
    d = state / "str"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def test_the_server_copy_folder_is_private(tmp_path, monkeypatch):
    from shyfem_ui.services import str_paths

    monkeypatch.setattr(
        str_paths, "get_config", lambda: type("C", (), {"job_state_dir": tmp_path / "state"})()
    )
    d = str_paths._pin_dir()
    assert d.is_relative_to(tmp_path / "state")
    assert stat.S_IMODE(os.stat(d).st_mode) == 0o700


def test_a_refused_str_gets_no_copy_and_says_why(home, tmp_path, monkeypatch):
    from shyfem_ui.services import str_paths

    state = tmp_path / "state"
    monkeypatch.setattr(str_paths, "_pin_dir", lambda: _make_pin_dir(state))
    src = home / "proj" / "run.str"
    src.write_bytes(_str(["  t", "  ../../bob/proj/run1", "  GRID/b"]))
    with pytest.raises(ValueError, match="run name"):
        str_paths.checked_str_for_run(src, home / "proj", _confine_to(home))
    assert not state.exists() or not any(state.rglob("*.str"))
