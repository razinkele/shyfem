"""A project name another user already has.

``projects.name`` is unique across all users (a UNIQUE constraint since the
first migration). A second user who typed such a name got the raw database
error in the note: the SQL, its parameters (the user's folder path on the
host included), after a copy that was then removed again. The tutorial's
default name, ``mar_menor_tutorial``, failed so for every user after the
first.

Now:

- Create project and Create Tutorial Project refuse a taken name with a
  plain message before any folder is made or copied. A name taken between
  that check and the insert gets the same message; any other database
  error a note without its text (the details are in the log).
- The tutorial dialog proposes a free name.
- Clone and Import ZIP pick their own name; when it is taken they take the
  next free one and say which.
"""

import logging
import re
import shutil
import traceback
import warnings
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError, OperationalError

from tests.test_clone_write_check import _alice_lagoon, _signed_in
from tests.test_editor_gate_read_failure import _user_row
from tests.test_files_lookup_failure import _settle
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _Page, _tree
from tests.test_tutorial_project_after_commit import _CASE

# What a note must not show: the database error, the SQL, a host path.
_LEAKS = ("SQL", "INSERT", "UNIQUE", "IntegrityError", "locked", "parameters")


def _taken(name):
    from shyfem_ui.services.project_names import name_taken_message

    return name_taken_message(name)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    return _two_users(tmp_path, monkeypatch)


def _two_users(tmp_path, monkeypatch):
    """alice owns lagoon; bob is signed in (server mode). A made-up Mar
    Menor case is under the configured SHYFEM folder."""
    import shyfem_ui.config as cfg

    s = _alice_lagoon(tmp_path, monkeypatch)
    case = tmp_path / "shyfem" / "testcases" / "examples" / "mar_menor"
    for rel, body in _CASE.items():
        (case / rel).parent.mkdir(parents=True, exist_ok=True)
        (case / rel).write_text(body)
    s["config"] = s["config"].model_copy(update={"shyfem_dir": tmp_path / "shyfem"})
    monkeypatch.setattr(cfg, "_config", s["config"])
    s["alice"] = s["uid"]
    s["bob"] = _user_row(s["db"], "bob", "user")
    (tmp_path / "users" / "bob").mkdir()
    return s


def _add_project(setup, name, owner):
    with setup["db"]() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES (:n, :w, :o)"),
            {"n": name, "w": str(setup["root"] / "elsewhere" / name), "o": owner},
        )
        s.commit()


def _projects(setup):
    with setup["db"]() as s:
        return s.execute(text("SELECT name, owner_id FROM projects ORDER BY id")).all()


def _no_leak(notes, setup):
    for n in notes:
        for leak in (*_LEAKS, str(setup["root"])):
            assert leak not in n, (leak, n)


async def _start(setup, monkeypatch, user, buttons, inputs, **kwargs):
    """Home started with ``user`` signed in; returns the page and the errors
    that reached Shiny."""
    from shyfem_ui.pages import home

    _, _, identity = _signed_in({**setup, "uid": setup[user]})
    page = _Page("home", monkeypatch)
    errors = _watch(page, monkeypatch)
    page.start(
        home.home_server, buttons, inputs, setup["config"], current_user=identity.current, **kwargs
    )
    await _settle(page)
    assert errors == [], f"home did not start cleanly: {errors!r}"
    return page, errors


def _after_call(monkeypatch, owner, attr, matches, then):
    """Run ``then`` once, just after a call of ``owner.attr`` whose
    arguments ``matches``. Returns its state."""
    state = {"fired": 0}
    real = getattr(owner, attr)

    def call(*a, **k):
        out = real(*a, **k)
        if state["fired"] == 0 and matches(a):
            state["fired"] += 1
            then()
        return out

    monkeypatch.setattr(owner, attr, call)
    return state


class _FailProjectInsert:
    """The first project insert fails, by default as a locked database would."""

    def __init__(self, error=None):
        self.error = error or (
            lambda: OperationalError("INSERT INTO projects", {}, Exception("database is locked"))
        )

    def __enter__(self):
        from shyfem_ui.models.project import Project

        self.fired = 0

        def fail(mapper, connection, target):
            if self.fired == 0:
                self.fired += 1
                raise self.error()

        self._fail = fail
        event.listen(Project, "before_insert", fail)
        return self

    def __exit__(self, *exc):
        from shyfem_ui.models.project import Project

        event.remove(Project, "before_insert", self._fail)


def _errors_logged(caplog):
    """The page's own error records with a traceback (db_session logs its
    rollback as well)."""
    return [
        r
        for r in caplog.records
        if r.name == "shyfem_ui.pages.home" and r.levelno >= logging.ERROR and r.exc_info
    ]


# ---------------------------------------------------------------- the helpers


def test_free_project_name(setup):
    from shyfem_ui.services.project_names import free_project_name, project_name_taken

    for name in ("tut", "tut (2)", "x (Copy)", "x (Copy 2)", "y (Copy)"):
        _add_project(setup, name, setup["alice"])
    with setup["db"]() as db:
        assert project_name_taken(db, "lagoon")
        assert not project_name_taken(db, "Lagoon")
        assert free_project_name(db, "new") == "new"
        assert free_project_name(db, "tut") == "tut (3)"
        assert free_project_name(db, "x (Copy)") == "x (Copy 3)"
        assert free_project_name(db, "y (Copy)") == "y (Copy 2)"
        assert free_project_name(db, "lagoon", lambda n: f"lagoon_{n}") == "lagoon_2"


# ------------------------------------------------------------- Create project


async def _create_project(setup, monkeypatch, name, folder="mine"):
    page, errors = await _start(
        setup,
        monkeypatch,
        "bob",
        ["create_project_btn"],
        {"project_name": name, "project_description": "", "project_dir": folder},
    )
    await page.click("create_project_btn")
    return page, errors


@pytest.mark.asyncio
async def test_create_project_with_a_name_another_user_has_is_refused(setup, monkeypatch):
    page, errors = await _create_project(setup, monkeypatch, "lagoon")
    assert errors == [], errors
    assert page.notes == [_taken("lagoon")], page.notes
    assert _projects(setup) == [("lagoon", setup["alice"])]
    # Refused before the folder is made.
    assert not (setup["root"] / "users" / "bob" / "mine").exists()


@pytest.mark.asyncio
async def test_create_project_with_a_free_name_works(setup, monkeypatch):
    page, errors = await _create_project(setup, monkeypatch, "estuary")
    assert errors == [], errors
    assert page.notes == ["Project 'estuary' created successfully"], page.notes
    assert _projects(setup)[-1] == ("estuary", setup["bob"])


@pytest.mark.asyncio
async def test_create_project_name_taken_meanwhile_is_refused_plainly(setup, monkeypatch):
    """alice takes the name after the check, while bob's folder is made:
    the insert fails on the constraint."""
    folder = setup["root"] / "users" / "bob" / "mine"
    state = _after_call(
        monkeypatch,
        Path,
        "mkdir",
        lambda a: a[0] == folder,
        lambda: _add_project(setup, "estuary", setup["alice"]),
    )
    page, errors = await _create_project(setup, monkeypatch, "estuary")
    assert state["fired"] == 1
    assert errors == [], errors
    assert page.notes == [_taken("estuary")], page.notes
    assert _projects(setup)[-1] == ("estuary", setup["alice"])


@pytest.mark.asyncio
async def test_create_project_database_error_note_has_no_error_text(setup, monkeypatch, caplog):
    with _FailProjectInsert() as fault:
        page, errors = await _create_project(setup, monkeypatch, "estuary")
    assert fault.fired == 1
    assert errors == [], errors
    assert len(page.notes) == 1 and page.notes[0].startswith("Failed to create project"), page.notes
    _no_leak(page.notes, setup)
    assert len(_errors_logged(caplog)) == 1
    assert ("estuary", setup["bob"]) not in _projects(setup)


@pytest.mark.asyncio
async def test_create_project_is_refused_when_the_name_cannot_be_checked(
    setup, monkeypatch, caplog
):
    """The check before the folder is made fails to read: refused, nothing
    made, the error logged."""
    from shyfem_ui.pages import home

    real = home.db_session
    state = {"fired": 0}

    def fail_in_the_check(*a, **k):
        names = [f.name for f in traceback.extract_stack()]
        if state["fired"] == 0 and "_create_project" in names:
            state["fired"] += 1
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return real(*a, **k)

    monkeypatch.setattr(home, "db_session", fail_in_the_check)
    page, errors = await _create_project(setup, monkeypatch, "estuary")
    assert state["fired"] == 1
    assert errors == [], errors
    assert page.notes == [home._NAME_CHECK_FAILED_MSG], page.notes
    assert not (setup["root"] / "users" / "bob" / "mine").exists()
    assert len(_errors_logged(caplog)) == 1
    assert ("estuary", setup["bob"]) not in _projects(setup)


@pytest.mark.asyncio
async def test_create_project_other_integrity_error_is_not_called_a_taken_name(setup, monkeypatch):
    """An insert that fails on another constraint, with the name free: the
    plain failure, not "already exists"."""
    from shyfem_ui.pages import home

    other = _FailProjectInsert(
        lambda: IntegrityError(
            "INSERT INTO projects", {}, Exception("FOREIGN KEY constraint failed")
        )
    )
    with other as fault:
        page, errors = await _create_project(setup, monkeypatch, "estuary")
    assert fault.fired == 1
    assert errors == [], errors
    assert page.notes == [home._CREATE_FAILED_MSG], page.notes


@pytest.mark.asyncio
async def test_create_project_name_clash_whose_check_fails_gets_the_plain_failure(
    setup, monkeypatch, caplog
):
    """The name is taken meanwhile, and the read that would tell so fails:
    the plain failure, the session kept, the read's error logged."""
    import shyfem_ui.db.base as base
    from shyfem_ui.pages import home

    folder = setup["root"] / "users" / "bob" / "mine"
    taken = _after_call(
        monkeypatch,
        Path,
        "mkdir",
        lambda a: a[0] == folder,
        lambda: _add_project(setup, "estuary", setup["alice"]),
    )
    real = base.db_session
    state = {"fired": 0}

    def fail_in_the_check(*a, **k):
        names = [f.name for f in traceback.extract_stack()]
        if state["fired"] == 0 and "taken_meanwhile" in names:
            state["fired"] += 1
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return real(*a, **k)

    monkeypatch.setattr(base, "db_session", fail_in_the_check)
    page, errors = await _create_project(setup, monkeypatch, "estuary")
    assert taken["fired"] == 1 and state["fired"] == 1
    assert errors == [], errors
    assert page.notes == [home._CREATE_FAILED_MSG], page.notes
    assert [
        r for r in caplog.records if r.name == "shyfem_ui.services.project_names" and r.exc_info
    ], "the failed read is not logged"


# ----------------------------------------------------- Create Tutorial Project


async def _create_tutorial(setup, monkeypatch, name):
    page, errors = await _start(
        setup,
        monkeypatch,
        "bob",
        ["confirm_tutorial_btn"],
        {"tutorial_project_name": name},
        active_project=None,
        nav_callback=lambda tab: None,
    )
    await page.click("confirm_tutorial_btn")
    return page, errors


@pytest.mark.asyncio
async def test_tutorial_with_a_name_another_user_has_is_refused_before_the_copy(setup, monkeypatch):
    copies = _after_call(monkeypatch, shutil, "copytree", lambda a: True, lambda: None)
    page, errors = await _create_tutorial(setup, monkeypatch, "lagoon")
    assert errors == [], errors
    assert page.notes == [_taken("lagoon")], page.notes
    assert copies["fired"] == 0
    assert _projects(setup) == [("lagoon", setup["alice"])]
    assert _tree(setup["root"] / "users" / "bob") == []


@pytest.mark.asyncio
async def test_tutorial_name_taken_meanwhile_is_refused_plainly(setup, monkeypatch):
    """alice takes the name while bob's copy is made: the insert fails on
    the constraint; the copy is removed, nothing is recorded for bob."""
    folder = setup["root"] / "users" / "bob" / "tut"
    state = _after_call(
        monkeypatch,
        shutil,
        "copytree",
        lambda a: Path(a[1]) == folder,
        lambda: _add_project(setup, "tut", setup["alice"]),
    )
    page, errors = await _create_tutorial(setup, monkeypatch, "tut")
    assert state["fired"] == 1
    assert errors == [], errors
    assert page.notes == [_taken("tut")], page.notes
    assert not folder.exists()
    assert [r for r in _projects(setup) if r[1] == setup["bob"]] == []


@pytest.mark.asyncio
async def test_tutorial_database_error_note_has_no_error_text(setup, monkeypatch, caplog):
    with _FailProjectInsert() as fault:
        page, errors = await _create_tutorial(setup, monkeypatch, "tut")
    assert fault.fired == 1
    assert errors == [], errors
    assert len(page.notes) == 1, page.notes
    assert page.notes[0].startswith("Failed to create tutorial project"), page.notes
    _no_leak(page.notes, setup)
    assert len(_errors_logged(caplog)) == 1
    assert not (setup["root"] / "users" / "bob" / "tut").exists()


async def _tutorial_dialog(setup, monkeypatch):
    """The name the tutorial dialog proposes to bob, and the errors that
    reached Shiny."""
    from shiny import ui

    shown = []
    monkeypatch.setattr(ui, "modal_show", lambda m, *a, **k: shown.append(str(m)))
    page, errors = await _start(setup, monkeypatch, "bob", ["tutorial_btn"], {})
    await page.click("tutorial_btn")
    assert len(shown) == 1, shown
    found = re.search(r'id="home-tutorial_project_name"[^>]*value="([^"]*)"', shown[0])
    return found.group(1), errors


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "taken, proposed",
    [
        ((), "mar_menor_tutorial"),
        (("mar_menor_tutorial",), "mar_menor_tutorial_2"),
        (("mar_menor_tutorial", "mar_menor_tutorial_2"), "mar_menor_tutorial_3"),
    ],
)
async def test_the_tutorial_dialog_proposes_a_free_name(setup, monkeypatch, taken, proposed):
    for name in taken:
        _add_project(setup, name, setup["alice"])
    value, errors = await _tutorial_dialog(setup, monkeypatch)
    assert errors == [], errors
    assert value == proposed


@pytest.mark.asyncio
async def test_the_tutorial_dialog_still_opens_when_the_names_cannot_be_read(
    setup, monkeypatch, caplog
):
    from shyfem_ui.pages import home

    _add_project(setup, "mar_menor_tutorial", setup["alice"])
    real = home.db_session
    state = {"fired": 0}

    def fail_in_the_dialog(*a, **k):
        names = [f.name for f in traceback.extract_stack()]
        if state["fired"] == 0 and "_show_tutorial_modal" in names:
            state["fired"] += 1
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return real(*a, **k)

    monkeypatch.setattr(home, "db_session", fail_in_the_dialog)
    value, errors = await _tutorial_dialog(setup, monkeypatch)
    assert state["fired"] == 1
    assert errors == [], errors
    assert value == "mar_menor_tutorial"
    assert len(_errors_logged(caplog)) == 1


# --------------------------------------------------------- Clone, Import ZIP


@pytest.mark.asyncio
async def test_clone_takes_the_next_free_name(setup, monkeypatch):
    """bob already has 'lagoon (Copy)'; alice's clone of lagoon is named
    'lagoon (Copy 2)', and the note says so."""
    _add_project(setup, "lagoon (Copy)", setup["bob"])
    from shyfem_ui.pages import home

    _, _, identity = _signed_in(setup)
    page = _Page("home", monkeypatch)
    errors = _watch(page, monkeypatch)
    button = f"clone_{setup['pid']}"
    page.start(home.home_server, [button], {}, setup["config"], current_user=identity.current)
    await _settle(page)
    await page.click(button)
    assert errors == [], errors
    assert page.notes == ["Cloned 'lagoon' as 'lagoon (Copy 2)'"], page.notes
    assert _projects(setup)[-1] == ("lagoon (Copy 2)", setup["alice"])


async def _zip_of_lagoon(setup):
    from shyfem_ui.services.project_export import export_project

    folder = setup["root"] / "users" / "alice" / "lagoon"
    zip_data = await export_project(folder, {"name": "lagoon", "grids": [], "simulations": []})
    path = setup["root"] / "lagoon.zip"
    path.write_bytes(zip_data.getvalue())
    return path


async def _import(setup, monkeypatch, path):
    page, errors = await _start(
        setup,
        monkeypatch,
        "bob",
        ["confirm_import_project_btn"],
        {
            "import_zip_file": [
                {"name": path.name, "datapath": str(path), "size": path.stat().st_size}
            ]
        },
    )
    await page.click("confirm_import_project_btn")
    return page, errors


@pytest.mark.asyncio
async def test_import_takes_the_next_free_name(setup, monkeypatch):
    """bob imports a ZIP of a project called lagoon, which alice has: it
    is imported as 'lagoon (2)', and the note says so."""
    path = await _zip_of_lagoon(setup)
    page, errors = await _import(setup, monkeypatch, path)
    assert errors == [], errors
    assert page.notes == ["Imported project 'lagoon (2)'"], page.notes
    assert _projects(setup)[-1] == ("lagoon (2)", setup["bob"])


@pytest.mark.asyncio
async def test_import_database_error_note_has_no_error_text(setup, monkeypatch, caplog):
    path = await _zip_of_lagoon(setup)
    with _FailProjectInsert() as fault:
        page, errors = await _import(setup, monkeypatch, path)
    assert fault.fired == 1
    assert errors == [], errors
    assert len(page.notes) == 1 and page.notes[0].startswith("Import failed"), page.notes
    _no_leak(page.notes, setup)
    assert [r for r in _projects(setup) if r[1] == setup["bob"]] == []
    assert _tree(setup["root"] / "users" / "bob") == []


# A project file long enough to be stored compressed.
_STR = "$title\n" + "x = 1\n" * 200 + "$end\n"
# zipfile's reason for a compression method it cannot read, as Import shows it.
_UNSUPPORTED = "the archive cannot be read: That compression method is not supported"
# Members an import skips unread: a job's output, the cache, bookkeeping.
_SKIPPED = ("run.stdout", ".boxmodel_cache/x.parquet", ".project_summary.json")


def _mark(data, i, local, name_len, kind):
    """Spoil the header at ``i`` (local or central) the ``kind`` way."""
    flags_at, method_at = (6, 8) if local else (8, 10)
    if kind == "encrypted":
        data[i + flags_at] |= 0x1
    elif kind == "unknown compression":
        data[i + method_at : i + method_at + 2] = (99).to_bytes(2, "little")
    elif kind == "newer version" and not local:
        # Version needed to extract: 6.4, past zipfile's 6.3.
        data[i + 6 : i + 8] = (64).to_bytes(2, "little")
    elif kind == "damaged" and local:
        extra = int.from_bytes(data[i + 28 : i + 30], "little")
        data[i + 30 + name_len + extra] ^= 0xFF


def _archive(path, kind, only=None, duplicate=False):
    """A ZIP of a project 'z' that the import cannot read in some way: not a
    ZIP at all; or, in member ``only`` (by default every member), encrypted,
    an unknown compression method, a newer ZIP version, or damaged data.
    With ``duplicate``, INPUT/a.str is in it twice and only the first copy is
    spoiled."""
    if kind == "not a ZIP":
        path.write_bytes(b"this is not a zip file\n")
        return path
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the repeated name
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("manifest.json", '{"version": 1, "project": {"name": "z"}}')
            if duplicate:
                zf.writestr("INPUT/a.str", "the first copy\n")
            zf.writestr("INPUT/a.str", _STR, compress_type=zipfile.ZIP_DEFLATED)
            for name in _SKIPPED:
                zf.writestr(name, "not project data\n")
    data = bytearray(path.read_bytes())
    seen = set()
    # (local?, signature, offset of the name's length, offset of the name)
    for local, sig, name_len_at, name_at in (
        (True, b"PK\x03\x04", 26, 30),
        (False, b"PK\x01\x02", 28, 46),
    ):
        i = data.find(sig)
        while i != -1:
            n = int.from_bytes(data[i + name_len_at : i + name_len_at + 2], "little")
            name = data[i + name_at : i + name_at + n].decode()
            first = (local, name) not in seen
            seen.add((local, name))
            if (only is None or name == only) and (first or not duplicate):
                _mark(data, i, local, n, kind)
            i = data.find(sig, i + 4)
    path.write_bytes(bytes(data))
    return path


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind, member, reason",
    [
        ("not a ZIP", None, "File is not a zip file"),
        ("encrypted", "manifest.json", "encrypted files ('manifest.json')"),
        ("encrypted", "INPUT/a.str", "encrypted files ('INPUT/a.str')"),
        ("unknown compression", "manifest.json", _UNSUPPORTED),
        ("unknown compression", "INPUT/a.str", _UNSUPPORTED),
        ("newer version", None, "the archive cannot be read: zip file version 6.4"),
        ("damaged", "INPUT/a.str", "the archive cannot be read: "),
    ],
)
async def test_import_of_an_archive_it_cannot_read_gives_the_reason(
    setup, monkeypatch, kind, member, reason
):
    """An archive, or a member the import reads (the manifest, a project
    file), that zipfile cannot read: the reason is shown (the generic note
    would leave the user guessing), and nothing is left."""
    path = _archive(setup["root"] / "bad.zip", kind, only=member)
    page, errors = await _import(setup, monkeypatch, path)
    assert errors == [], errors
    assert len(page.notes) == 1 and page.notes[0].startswith("Import failed: "), page.notes
    assert reason in page.notes[0], page.notes
    _no_leak(page.notes, setup)
    assert [r for r in _projects(setup) if r[1] == setup["bob"]] == []
    assert _tree(setup["root"] / "users" / "bob") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("member", _SKIPPED)
@pytest.mark.parametrize("kind", ["encrypted", "unknown compression"])
async def test_import_does_not_refuse_a_member_it_skips_unread(setup, monkeypatch, kind, member):
    """A job's output file, the cache and bookkeeping are skipped unread, so
    an encrypted one, or one in an unknown compression method, does not stop
    the import (main imports such an archive)."""
    path = _archive(setup["root"] / "z.zip", kind, only=member)
    page, errors = await _import(setup, monkeypatch, path)
    assert errors == [], errors
    assert page.notes == ["Imported project 'z'"], page.notes
    assert _projects(setup)[-1] == ("z", setup["bob"])
    files = _tree(setup["root"] / "users" / "bob")
    assert "z/INPUT/a.str" in files, files
    assert not any(f.endswith(name) for f in files for name in _SKIPPED), files


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["encrypted", "unknown compression"])
async def test_import_judges_the_copy_of_a_repeated_name_that_it_reads(setup, monkeypatch, kind):
    """INPUT/a.str is in the archive twice and only the first copy is
    spoiled. A read by name gets the last copy, so the archive is imported
    (as main does), with the last copy's text."""
    path = _archive(setup["root"] / "z.zip", kind, only="INPUT/a.str", duplicate=True)
    page, errors = await _import(setup, monkeypatch, path)
    assert errors == [], errors
    assert page.notes == ["Imported project 'z'"], page.notes
    assert (setup["root"] / "users" / "bob" / "z" / "INPUT" / "a.str").read_text() == _STR


@pytest.mark.asyncio
async def test_import_when_the_home_folder_cannot_be_made(setup, monkeypatch, caplog):
    """bob's home cannot be made (a file is in the way): the note names no
    server folder; the error is logged."""
    from shyfem_ui.pages import home

    path = await _zip_of_lagoon(setup)
    home_dir = setup["root"] / "users" / "bob"
    home_dir.rmdir()
    home_dir.write_text("in the way\n")
    page, errors = await _import(setup, monkeypatch, path)
    assert errors == [], errors
    assert page.notes == [home._IMPORT_FAILED_MSG], page.notes
    assert len(_errors_logged(caplog)) == 1


def _record_without_folder(setup, name, owner, folder, spelling="resolved"):
    """A project row whose folder is not on disk (removed by hand, say). The
    row names the folder resolved, with a trailing slash, or through a link
    to the users' folder."""
    stored = str(folder)
    if spelling == "trailing slash":
        stored += "/"
    elif spelling == "through a link":
        link = setup["root"] / "link"
        link.symlink_to(setup["root"] / "users")
        stored = str(link / folder.relative_to(setup["root"] / "users"))
    with setup["db"]() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES (:n, :w, :o)"),
            {"n": name, "w": stored, "o": owner},
        )
        s.commit()
    assert not folder.exists()


def _work_dirs(setup):
    with setup["db"]() as s:
        return [r[0] for r in s.execute(text("SELECT work_dir FROM projects ORDER BY id"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("spelling", ["resolved", "trailing slash", "through a link"])
@pytest.mark.parametrize("zip_name", ["lagoon x", "lagoon_x"])
async def test_import_into_a_folder_another_project_uses_is_refused(
    setup, monkeypatch, zip_name, spelling
):
    """bob's project 'lagoon x' has the folder lagoon_x, which is not on
    disk. A ZIP whose name gives the same folder ('lagoon x' itself, or
    'lagoon_x') is refused: a second project there would share the first
    one's folder, and whoever the first is shared with would see the second
    one's files. The folder the import made is removed again. The row may
    name the folder in another spelling."""
    from shyfem_ui.services.project_export import export_project

    folder = setup["root"] / "users" / "bob" / "lagoon_x"
    _record_without_folder(setup, "lagoon x", setup["bob"], folder, spelling)
    before = _work_dirs(setup)
    source = setup["root"] / "users" / "alice" / "lagoon"
    data = await export_project(source, {"name": zip_name, "grids": [], "simulations": []})
    path = setup["root"] / "x.zip"
    path.write_bytes(data.getvalue())
    page, errors = await _import(setup, monkeypatch, path)
    assert errors == [], errors
    assert page.notes == [
        "Import failed: another project already uses the folder 'lagoon_x'"
    ], page.notes
    _no_leak(page.notes, setup)
    assert _work_dirs(setup) == before
    assert not folder.exists()


@pytest.mark.asyncio
async def test_clone_into_a_folder_another_project_uses_is_refused(setup, monkeypatch):
    """alice's project 'lagoon (Copy)' has the folder lagoon__Copy_, which
    is not on disk. Her clone of lagoon would take that folder under the
    name 'lagoon (Copy 2)'; it is refused, and the copy removed."""
    from shyfem_ui.pages import home

    folder = setup["root"] / "users" / "alice" / "lagoon__Copy_"
    _record_without_folder(setup, "lagoon (Copy)", setup["alice"], folder)
    before = _work_dirs(setup)
    _, _, identity = _signed_in(setup)
    page = _Page("home", monkeypatch)
    errors = _watch(page, monkeypatch)
    button = f"clone_{setup['pid']}"
    page.start(home.home_server, [button], {}, setup["config"], current_user=identity.current)
    await _settle(page)
    await page.click(button)
    assert errors == [], errors
    assert page.notes == [
        "Clone failed: another project already uses the folder 'lagoon__Copy_'"
    ], page.notes
    _no_leak(page.notes, setup)
    assert _work_dirs(setup) == before
    assert not folder.exists()


def test_a_project_import_or_clone_records_the_name_it_was_given(setup):
    """create_project_records writes the free name and returns it in the
    result, which is what the notes show."""
    from shyfem_ui.services.project_export import create_project_records

    folder = setup["root"] / "users" / "bob" / "copy"
    folder.mkdir()
    result = {"name": "lagoon", "work_dir": str(folder), "grids": [], "simulations": []}
    create_project_records(result, owner_id=setup["bob"])
    assert result["name"] == "lagoon (2)"
    assert _projects(setup)[-1] == ("lagoon (2)", setup["bob"])
