"""After a saved change, a failed project-list read keeps the session and the change.

Create project, Import Grid, Import ZIP, Share and Unshare each save their
change, say so, then read the dashboard's project list again. If that read
fails (a locked database), the error must not leave the effect -- Shiny would
close the session -- nor be reported as a failure of the change, which is
already saved: Create project and Import Grid read it inside the ``try`` of
their save and said "Failed to create ..." after "... created successfully".
The failure is logged, and the user is warned that the list could not be
refreshed (``_refresh_projects_after``, as Clone and the tutorial since
#497/#498).

Also here, from the same handlers:

- Create project removes the folder it made when its insert fails (it was
  left empty in the user's home); a folder that was there already, or that
  has a file in it by then, is kept.
- Import Grid's notes for a failed copy and a failed record carry no error
  text (they showed the host path and the SQL).
- Unshare's write is guarded: a failed one is a note, not a closed session.

The list-read fault fails only a read called from the handler under test, so
it never hits the start-up load or a re-check; each fault test checks that it
fired exactly once.
"""

import logging
import traceback
from pathlib import Path

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

from tests.test_clone_write_check import _signed_in
from tests.test_files_lookup_failure import _settle
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _Page
from tests.test_project_names import (
    _after_call,
    _FailProjectInsert,
    _projects,
    _two_users,
    _zip_of_lagoon,
)

_LIST_NOTE = "The project list could not be refreshed"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """alice owns lagoon; bob is a user too (server mode)."""
    return _two_users(tmp_path, monkeypatch)


FAILURES = {
    "locked": lambda: OperationalError("SELECT", {}, Exception("database is locked")),
    "other error": lambda: RuntimeError("list read broke"),
}
# Text that must not reach a note: the failures', the SQL, the host folders.
_FAILURE_TEXT = ("locked", "broke", "SELECT", "INSERT", "SQL", "Errno")


def _fail_list_read_in(monkeypatch, handler, failure):
    """The next project-list read made by ``handler`` fails, once."""
    from shyfem_ui.pages import home

    state = {"fired": 0}
    real_list = home._dashboard_projects

    def list_read(*a, **k):
        if state["fired"] == 0 and handler in [f.name for f in traceback.extract_stack()]:
            state["fired"] += 1
            raise FAILURES[failure]()
        return real_list(*a, **k)

    monkeypatch.setattr(home, "_dashboard_projects", list_read)
    return state


async def _run(setup, monkeypatch, user, buttons, inputs, clicks, arm=None):
    """Home started with ``user`` signed in; ``arm`` (called after the start)
    sets a fault; then ``clicks`` are made. Returns the page, the errors that
    reached Shiny, what ``arm`` returned and the notes with their types."""
    from shiny import ui

    from shyfem_ui.pages import home

    _, _, identity = _signed_in({**setup, "uid": setup[user]})
    page = _Page("home", monkeypatch)
    typed = []

    def note(msg, *a, type=None, **k):
        page.notes.append(str(msg))
        typed.append((str(msg), type))

    monkeypatch.setattr(ui, "notification_show", note)
    errors = _watch(page, monkeypatch)
    page.start(home.home_server, buttons, inputs, setup["config"], current_user=identity.current)
    await _settle(page)
    assert errors == [], f"home did not start cleanly: {errors!r}"
    state = arm() if arm else None
    for c in clicks:
        await page.click(c)
    return page, errors, state, typed


def _clean(page, typed, saved_note):
    """The change was reported saved, and only the list read as failing."""
    assert saved_note in page.notes, page.notes
    assert not any("ailed" in n for n in page.notes), page.notes
    assert [t for m, t in typed if m.startswith(_LIST_NOTE)] == ["warning"], typed
    # Saved first, then the list: the warning comes after the success note.
    warned = next(i for i, n in enumerate(page.notes) if n.startswith(_LIST_NOTE))
    assert page.notes.index(saved_note) < warned, page.notes
    assert not any(t in n for n in page.notes for t in _FAILURE_TEXT), page.notes


def _logged(caplog):
    return [r for r in caplog.records if r.name == "shyfem_ui.pages.home" and r.exc_info]


def _list_read_logged(caplog):
    logged = _logged(caplog)
    assert len(logged) == 1 and "project list" in logged[0].getMessage(), [
        r.getMessage() for r in caplog.records
    ]


def _create(name="estuary", folder="mine"):
    return (
        ["create_project_btn"],
        {"project_name": name, "project_description": "", "project_dir": folder},
        ["create_project_btn"],
    )


def _import_grid(setup, name="g1"):
    grd = setup["root"] / "users" / "alice" / "lagoon" / "INPUT" / "mesh.grd"
    return (
        ["import_confirm_btn"],
        {
            "import_grd_path": str(grd),
            "import_project_id": str(setup["pid"]),
            "import_grid_name": name,
        },
        ["import_confirm_btn"],
    )


def _grids(setup):
    with setup["db"]() as s:
        return s.execute(text("SELECT name, grd_file FROM grids")).all()


def _permissions(setup):
    with setup["db"]() as s:
        return s.execute(text("SELECT project_id, user_id, role FROM project_permissions")).all()


def _bob_may_view(setup):
    with setup["db"]() as s:
        s.execute(
            text(
                "INSERT INTO project_permissions (project_id, user_id, role) "
                "VALUES (:p, :u, 'viewer')"
            ),
            {"p": setup["pid"], "u": setup["bob"]},
        )
        s.commit()


# --- a failed list read after the saved change ----------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", sorted(FAILURES))
async def test_create_project_keeps_the_session_and_the_project(
    setup, monkeypatch, caplog, failure
):
    buttons, inputs, clicks = _create()
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, state, typed = await _run(
            setup,
            monkeypatch,
            "bob",
            buttons,
            inputs,
            clicks,
            lambda: _fail_list_read_in(monkeypatch, "_create_project", failure),
        )
    assert state["fired"] == 1, "Create project's list read did not fail"
    assert errors == [], errors
    _clean(page, typed, "Project 'estuary' created successfully")
    assert _projects(setup)[-1] == ("estuary", setup["bob"])
    assert (setup["root"] / "users" / "bob" / "mine").is_dir()
    assert len(_logged(caplog)) == 1 and "project list" in _logged(caplog)[0].getMessage()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", sorted(FAILURES))
async def test_import_grid_keeps_the_session_and_the_grid(setup, monkeypatch, caplog, failure):
    buttons, inputs, clicks = _import_grid(setup)
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, state, typed = await _run(
            setup,
            monkeypatch,
            "alice",
            buttons,
            inputs,
            clicks,
            lambda: _fail_list_read_in(monkeypatch, "_do_import_grid", failure),
        )
    assert state["fired"] == 1, "Import Grid's list read did not fail"
    assert errors == [], errors
    _clean(page, typed, "Imported grid 'g1' into project")
    assert _grids(setup) == [("g1", "GRID/mesh.grd")]
    assert len(_logged(caplog)) == 1 and "project list" in _logged(caplog)[0].getMessage()


@pytest.mark.asyncio
async def test_import_zip_keeps_the_session_and_the_project(setup, monkeypatch, caplog):
    path = await _zip_of_lagoon(setup)
    upload = [{"name": path.name, "datapath": str(path), "size": path.stat().st_size}]
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, state, typed = await _run(
            setup,
            monkeypatch,
            "bob",
            ["confirm_import_project_btn"],
            {"import_zip_file": upload},
            ["confirm_import_project_btn"],
            lambda: _fail_list_read_in(monkeypatch, "_do_import_project", "locked"),
        )
    assert state["fired"] == 1, "Import ZIP's list read did not fail"
    assert errors == [], errors
    _clean(page, typed, "Imported project 'lagoon (2)'")
    assert _projects(setup)[-1] == ("lagoon (2)", setup["bob"])
    _list_read_logged(caplog)


@pytest.mark.asyncio
async def test_share_keeps_the_session_and_the_share(setup, monkeypatch, caplog):
    key = f"confirm_share_{setup['pid']}"
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, state, typed = await _run(
            setup,
            monkeypatch,
            "alice",
            [key],
            {"share_user_id": str(setup["bob"]), "share_role": "viewer"},
            [key],
            lambda: _fail_list_read_in(monkeypatch, "_do_share", "locked"),
        )
    assert state["fired"] == 1, "Share's list read did not fail"
    assert errors == [], errors
    _clean(page, typed, "User added")
    assert _permissions(setup) == [(setup["pid"], setup["bob"], "viewer")]
    _list_read_logged(caplog)


@pytest.mark.asyncio
async def test_unshare_keeps_the_session_and_the_removal(setup, monkeypatch, caplog):
    _bob_may_view(setup)
    share, unshare = f"share_{setup['pid']}", f"unshare_{setup['pid']}_{setup['bob']}"
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, state, typed = await _run(
            setup,
            monkeypatch,
            "alice",
            [share, unshare],
            {},
            [share, unshare],
            lambda: _fail_list_read_in(monkeypatch, "_unshare", "locked"),
        )
    assert state["fired"] == 1, "Unshare's list read did not fail"
    assert errors == [], errors
    _clean(page, typed, "Access removed")
    assert _permissions(setup) == []
    _list_read_logged(caplog)


# --- Unshare's write ------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_unshare_write_is_a_note(setup, monkeypatch, caplog):
    """The permission row cannot be deleted (a locked database): the user is
    told, the session stays, and the access stays. SharingService logs the
    traceback; the handler adds a warning, not a second traceback."""
    from shyfem_ui.models.user import ProjectPermission

    _bob_may_view(setup)
    share, unshare = f"share_{setup['pid']}", f"unshare_{setup['pid']}_{setup['bob']}"
    state = {"fired": 0}

    def fail(mapper, connection, target):
        state["fired"] += 1
        raise OperationalError("DELETE", {}, Exception("database is locked"))

    event.listen(ProjectPermission, "before_delete", fail)
    try:
        with caplog.at_level(logging.WARNING):
            page, errors, _, typed = await _run(
                setup, monkeypatch, "alice", [share, unshare], {}, [share, unshare]
            )
    finally:
        event.remove(ProjectPermission, "before_delete", fail)
    assert state["fired"] == 1
    assert errors == [], errors
    assert (
        page.notes[-1] == "Access could not be removed; try again or reload the page."
    ), page.notes
    assert "Access removed" not in page.notes, page.notes
    assert not any(t in n for n in page.notes for t in _FAILURE_TEXT), page.notes
    assert _permissions(setup) == [(setup["pid"], setup["bob"], "viewer")]
    tracebacks = [r.name for r in caplog.records if r.exc_info]
    assert tracebacks == ["shyfem_ui.services.sharing_service"], tracebacks
    assert any(
        r.name == "shyfem_ui.pages.home"
        and r.levelno == logging.WARNING
        and "Unshare" in r.getMessage()
        and "database is locked" in r.getMessage()
        for r in caplog.records
    ), [r.getMessage() for r in caplog.records]


# --- Create project's folder after a failed insert ------------------------


def _taken_meanwhile(setup, monkeypatch, folder):
    """alice takes the name just after bob's folder is made."""

    def take():
        with setup["db"]() as s:
            s.execute(
                text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('estuary', :w, :o)"),
                {"w": str(setup["root"] / "elsewhere"), "o": setup["alice"]},
            )
            s.commit()

    return _after_call(monkeypatch, Path, "mkdir", lambda a: a[0] == folder, take)


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["locked", "taken meanwhile"])
async def test_a_failed_insert_removes_the_folder_create_project_made(setup, monkeypatch, fault):
    folder = setup["root"] / "users" / "bob" / "mine"
    buttons, inputs, clicks = _create()
    if fault == "locked":
        with _FailProjectInsert() as f:
            page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
        assert f.fired == 1
    else:
        state = _taken_meanwhile(setup, monkeypatch, folder)
        page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
        assert state["fired"] == 1
    assert errors == [], errors
    assert ("estuary", setup["bob"]) not in _projects(setup)
    assert not folder.exists(), "the folder Create project made is left"
    assert (setup["root"] / "users" / "bob").is_dir()


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["empty", "with a file"])
async def test_a_failed_insert_keeps_a_folder_that_was_there(setup, monkeypatch, content):
    """A picked existing folder is reused by Create project; a failed insert
    leaves it as it was, also when it is empty."""
    folder = setup["root"] / "users" / "bob" / "mine"
    folder.mkdir()
    if content == "with a file":
        (folder / "notes.txt").write_text("mine\n")
    buttons, inputs, clicks = _create()
    with _FailProjectInsert() as f:
        page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
    assert f.fired == 1
    assert errors == [], errors
    assert folder.is_dir()
    assert (folder / "notes.txt").exists() == (content == "with a file")


@pytest.mark.asyncio
async def test_an_unreadable_existing_folder_is_a_note(setup, monkeypatch, caplog):
    """The folder is there, but whether it is a folder cannot be read (the
    stat fails: permissions changed, an I/O error): the failure note, not
    a closed session; no record, and the folder kept."""
    import sys

    folder = setup["root"] / "users" / "bob" / "mine"
    folder.mkdir()
    real = Path.is_dir
    state = {"fired": 0}

    def unreadable(self, *a, **k):
        if sys._getframe(1).f_code.co_name == "_create_project" and self == folder:
            state["fired"] += 1
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "is_dir", unreadable)
    buttons, inputs, clicks = _create()
    with caplog.at_level(logging.WARNING, logger="shyfem_ui.pages.home"):
        page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
    assert state["fired"] == 1, "Create project did not check the existing folder"
    assert errors == [], errors
    assert page.notes == ["Failed to create the project folder"], page.notes
    assert ("estuary", setup["bob"]) not in _projects(setup)
    assert real(folder)
    assert len(_logged(caplog)) == 1
    assert any(
        "could not check the folder" in r.getMessage() and "Permission denied" in r.getMessage()
        for r in caplog.records
    ), [r.getMessage() for r in caplog.records]


@pytest.mark.asyncio
async def test_a_failed_insert_keeps_a_new_folder_written_into_meanwhile(
    setup, monkeypatch, caplog
):
    """Something wrote into the new folder between its making and the failed
    insert: the folder is kept with what is in it (only an empty folder is
    removed), and that is logged."""
    folder = setup["root"] / "users" / "bob" / "mine"
    state = _after_call(
        monkeypatch,
        Path,
        "mkdir",
        lambda a: a[0] == folder,
        lambda: (folder / "a.str").write_text("$title\n$end\n"),
    )
    buttons, inputs, clicks = _create()
    with caplog.at_level(logging.WARNING, logger="shyfem_ui.pages.home"):
        with _FailProjectInsert() as f:
            page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
    assert state["fired"] == 1 and f.fired == 1
    assert errors == [], errors
    assert (folder / "a.str").exists()
    assert any("kept" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records), [
        r.getMessage() for r in caplog.records
    ]


@pytest.mark.asyncio
async def test_a_failed_insert_keeps_a_new_folder_another_project_took(setup, monkeypatch, caplog):
    """Another worker process's Create project reused the folder this one
    made, and saved first: this one's failed insert keeps the folder, which
    is that project's now."""
    folder = setup["root"] / "users" / "bob" / "mine"

    def other_saves():
        with setup["db"]() as s:
            s.execute(
                text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('other', :w, :o)"),
                {"w": str(folder), "o": setup["bob"]},
            )
            s.commit()

    state = _after_call(monkeypatch, Path, "mkdir", lambda a: a[0] == folder, other_saves)
    buttons, inputs, clicks = _create()
    with caplog.at_level(logging.WARNING, logger="shyfem_ui.pages.home"):
        with _FailProjectInsert() as f:
            page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
    assert state["fired"] == 1 and f.fired == 1
    assert errors == [], errors
    assert folder.is_dir(), "the folder another project names was removed"
    assert any("a project names it" in r.getMessage() for r in caplog.records), [
        r.getMessage() for r in caplog.records
    ]


@pytest.mark.asyncio
async def test_a_failed_insert_keeps_the_folder_when_its_use_cannot_be_read(
    setup, monkeypatch, caplog
):
    """Whether a project names the folder cannot be read: it is kept, and
    that is logged."""
    from shyfem_ui.services import project_export

    folder = setup["root"] / "users" / "bob" / "mine"

    def cannot_read(db, path):
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    monkeypatch.setattr(project_export, "folder_in_use", cannot_read)
    buttons, inputs, clicks = _create()
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        with _FailProjectInsert() as f:
            page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
    assert f.fired == 1
    assert errors == [], errors
    assert folder.is_dir()
    assert any("kept the folder" in r.getMessage() for r in _logged(caplog)), [
        r.getMessage() for r in caplog.records
    ]


# --- Import Grid's failure notes ------------------------------------------


class _FailGridInsert:
    """The first grid insert fails, as a locked database would."""

    def __enter__(self):
        from shyfem_ui.models.project import Grid

        self.fired = 0

        def fail(mapper, connection, target):
            self.fired += 1
            raise OperationalError("INSERT INTO grids", {}, Exception("database is locked"))

        self._fail = fail
        event.listen(Grid, "before_insert", fail)
        return self

    def __exit__(self, *exc):
        from shyfem_ui.models.project import Grid

        event.remove(Grid, "before_insert", self._fail)


@pytest.mark.asyncio
async def test_import_grid_record_failure_note_has_no_error_text(setup, monkeypatch, caplog):
    buttons, inputs, clicks = _import_grid(setup)
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        with _FailGridInsert() as f:
            page, errors, _, _ = await _run(setup, monkeypatch, "alice", buttons, inputs, clicks)
    assert f.fired == 1
    assert errors == [], errors
    assert page.notes == [
        "Failed to create grid record; the details are in the server log"
    ], page.notes
    assert _grids(setup) == []
    assert len(_logged(caplog)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error, note",
    [
        (
            "permission",
            "Failed to copy grid file: Permission denied; the details are in the server log",
        ),
        ("other", "Failed to copy grid file; the details are in the server log"),
    ],
)
async def test_import_grid_copy_failure_note_has_no_host_path(
    setup, monkeypatch, caplog, error, note
):
    """The OS's reason is kept (it names no folder); the path is not, and an
    error that is not the OS's gets the plain note."""
    from shyfem_ui.services import partitioning_logic

    target = setup["root"] / "users" / "alice" / "lagoon" / "GRID" / "mesh.grd"

    def fail(*a, **k):
        if error == "permission":
            raise PermissionError(13, "Permission denied", str(target))
        raise RuntimeError(f"copy broke at {target}")

    monkeypatch.setattr(partitioning_logic, "stage_grid", fail)
    buttons, inputs, clicks = _import_grid(setup)
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, _, _ = await _run(setup, monkeypatch, "alice", buttons, inputs, clicks)
    assert errors == [], errors
    assert page.notes == [note], page.notes
    assert str(setup["root"]) not in page.notes[0]
    assert _grids(setup) == []
    assert len(_logged(caplog)) == 1


@pytest.mark.asyncio
async def test_import_grid_after_a_failed_record_registers_the_copy(setup, monkeypatch):
    """The grid file copied before a failed record stays in GRID; the next
    Import Grid of the same file registers it, without a second copy."""
    buttons, inputs, clicks = _import_grid(setup)
    copied = setup["root"] / "users" / "alice" / "lagoon" / "GRID" / "mesh.grd"
    with _FailGridInsert() as f:
        page, errors, _, _ = await _run(setup, monkeypatch, "alice", buttons, inputs, clicks)
    assert f.fired == 1 and errors == [], errors
    assert copied.exists() and _grids(setup) == []
    page.notes.clear()
    await page.click("import_confirm_btn")
    assert errors == [], errors
    assert page.notes == ["Imported grid 'g1' into project"], page.notes
    assert _grids(setup) == [("g1", "GRID/mesh.grd")]
    assert sorted(p.name for p in copied.parent.iterdir()) == ["mesh.grd"]


@pytest.mark.asyncio
async def test_a_file_put_at_the_path_after_the_check_is_refused(setup, monkeypatch):
    """new_project_path refuses a file at the path; one put there just after
    that check is refused at the mkdir, as before: no row, the file kept."""
    import shyfem_ui.config as cfg

    path = setup["root"] / "users" / "bob" / "mine"
    real = cfg.Config.new_project_path

    def check_then_file(self, *a, **k):
        out = real(self, *a, **k)
        path.write_text("not a folder\n")
        return out

    monkeypatch.setattr(cfg.Config, "new_project_path", check_then_file)
    buttons, inputs, clicks = _create()
    page, errors, _, _ = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
    assert errors == [], errors
    assert page.notes == ["Failed to create the project folder"], page.notes
    assert ("estuary", setup["bob"]) not in _projects(setup)
    assert path.read_text() == "not a folder\n"
