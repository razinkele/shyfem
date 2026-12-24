"""A failure after the tutorial project is saved keeps the project.

Create Tutorial Project copies the Mar Menor case into the user's home, then
records the project, its grid, its simulations and its files in one database
transaction. Only a failure of that transaction may remove the copied
folder: it is rolled back, so nothing is left pointing at the folder.

The steps after the commit (opening the project with load_project_context,
the success note, reading the project list again) ran in the same ``try``.
A failure in any of them removed the folder while the records stayed: a
project, a grid, simulations and file rows pointing at a deleted folder.
The user saw "Failed to create tutorial project" (after "created
successfully!" when it was the list read that failed). Now the project
stays: a failure is logged, and the user is warned without the error text.
A project that could not be opened (its read failed, or found nothing for
this session) is not opened, and the page stays on the Dashboard.

Each fault is armed after the page has started and fails one call made from
``_create_tutorial_project``; each fault test checks that it fired once.
"""

import logging
import traceback

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tests.test_clone_write_check import _alice_lagoon, _signed_in
from tests.test_files_lookup_failure import _settle
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _Page, _tree

_CREATED = "Tutorial project 'tut' created successfully!"
_FAILED = "Failed to create tutorial project"
_OPEN_NOTE = "The tutorial project was created but could not be opened"
_LIST_NOTE = "The project list could not be refreshed"
FAILURES = {
    "locked": lambda: OperationalError("SELECT", {}, Exception("database is locked")),
    "other error": lambda: RuntimeError("open broke"),
}
_FAILURE_TEXT = ("locked", "broke", "SELECT")
# The tutorial files the made-up case has; two are simulations of the tutorial.
_CASE = {
    "GRID/MM_coarse.grd": "1 1 0 0.0 0.0\n",
    "GRID/MM_coarse.bas": "bas\n",
    "mm_hyd_00.str": "$title\nphase 0\n$end\n",
    "mm_hyd_01.str": "$title\nphase 1\n$end\n",
    "README": "made-up Mar Menor case\n",
}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """alice signed in (server mode), and a made-up Mar Menor case under the
    configured SHYFEM folder."""
    import shyfem_ui.config as cfg

    s = _alice_lagoon(tmp_path, monkeypatch)
    case = tmp_path / "shyfem" / "testcases" / "examples" / "mar_menor"
    for rel, body in _CASE.items():
        (case / rel).parent.mkdir(parents=True, exist_ok=True)
        (case / rel).write_text(body)
    s["config"] = s["config"].model_copy(update={"shyfem_dir": tmp_path / "shyfem"})
    monkeypatch.setattr(cfg, "_config", s["config"])
    s["folder"] = tmp_path / "users" / "alice" / "tut"
    return s


def _fail_once_in_the_handler(monkeypatch, where, failure):
    """Fail one call of ``where`` made from _create_tutorial_project."""
    from shyfem_ui.pages import home
    from shyfem_ui.services import project_context

    owner, attr = {
        "open": (project_context, "load_project_context"),
        "list read": (home, "_dashboard_projects"),
    }[where]
    state = {"fired": 0}
    real = getattr(owner, attr)

    def call(*a, **k):
        names = [f.name for f in traceback.extract_stack()]
        if state["fired"] == 0 and "_create_tutorial_project" in names:
            state["fired"] += 1
            raise FAILURES[failure]()
        return real(*a, **k)

    monkeypatch.setattr(owner, attr, call)
    return state


async def _create(setup, monkeypatch, arm=None):
    """Home started while alice is signed in; ``arm`` arms a fault; then
    Create Tutorial Project named 'tut'. Returns the page, the errors that
    reached Shiny, the fault's state, the notes with their types, the active
    project and the pages navigated to."""
    from shiny import reactive, ui

    from shyfem_ui.pages import home
    from shyfem_ui.services import project_context

    svc, _, identity = _signed_in(setup)
    alice = identity.current()
    page = _Page("home", monkeypatch)
    typed = []

    def note(msg, *a, type=None, **k):
        page.notes.append(str(msg))
        typed.append((str(msg), type))

    monkeypatch.setattr(ui, "notification_show", note)
    errors = _watch(page, monkeypatch)
    # lagoon is open when the tutorial project is created.
    active = reactive.value(project_context.load_project_context(setup["pid"], user=alice))
    navs = []
    page.start(
        home.home_server,
        ["confirm_tutorial_btn"],
        {"tutorial_project_name": "tut"},
        setup["config"],
        active_project=active,
        nav_callback=navs.append,
        current_user=identity.current,
    )
    await _settle(page)
    assert errors == [], f"home did not start cleanly: {errors!r}"
    state = arm(monkeypatch, svc) if arm else None
    await page.click("confirm_tutorial_btn")
    with reactive.isolate():
        opened = active.get()
    return page, errors, state, typed, opened, navs


def _records(setup):
    """The 'tut' project's id and owner, and its grid, simulation and file
    row counts."""
    with setup["db"]() as s:
        row = s.execute(text("SELECT id, owner_id FROM projects WHERE name = 'tut'")).first()
        if row is None:
            return None
        counts = [
            s.execute(
                text(f"SELECT count(*) FROM {t} WHERE project_id = :p"), {"p": row[0]}
            ).scalar()
            for t in ("grids", "simulations", "project_files")
        ]
    return (row[1], *counts)


def _assert_saved(setup):
    files = _tree(setup["folder"])
    assert {"GRID/MM_coarse.grd", "mm_hyd_00.str", "mm_hyd_01.str"} <= set(files), files
    owner, grids, sims, rows = _records(setup)
    assert (owner, grids, sims) == (setup["uid"], 1, 2), (owner, grids, sims)
    assert rows == len(_CASE), rows


def _assert_warned_after_the_success_note(page, warning):
    created = page.notes.index(_CREATED)
    warned = next(i for i, n in enumerate(page.notes) if n.startswith(warning))
    assert created < warned, page.notes


def _assert_not_opened(setup, opened, navs):
    """lagoon, open before, stays open, and the page stays on the Dashboard:
    the Tutorial page would work on lagoon."""
    assert opened is not None and opened["id"] == setup["pid"], opened
    assert navs == [], navs


@pytest.mark.asyncio
async def test_a_tutorial_project_is_created_opened_and_listed(setup, monkeypatch):
    page, errors, _, typed, opened, navs = await _create(setup, monkeypatch)
    assert errors == [], errors
    _assert_saved(setup)
    assert [m for m, t in typed if t != "message"] == [], typed
    assert _CREATED in page.notes, page.notes
    assert opened is not None and opened["work_dir"] == str(setup["folder"]), opened
    assert navs == ["Tutorial"], navs


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "where, failure, warning",
    [
        ("open", "locked", _OPEN_NOTE),
        ("open", "other error", _OPEN_NOTE),
        ("list read", "locked", _LIST_NOTE),
    ],
)
async def test_a_failure_after_the_commit_keeps_the_project(
    setup, monkeypatch, caplog, where, failure, warning
):
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, state, typed, opened, navs = await _create(
            setup,
            monkeypatch,
            lambda mp, _svc: _fail_once_in_the_handler(mp, where, failure),
        )
    assert state["fired"] == 1, f"the handler's {where} did not fail"
    assert errors == [], errors
    # The project stays: its folder and every record.
    _assert_saved(setup)
    # Created, and said so; the failure is a warning, without the error text.
    assert _CREATED in page.notes, page.notes
    assert not any(n.startswith(_FAILED) for n in page.notes), page.notes
    assert [t for m, t in typed if m.startswith(warning)] == ["warning"], typed
    _assert_warned_after_the_success_note(page, warning)
    assert not any(t in n for n in page.notes for t in _FAILURE_TEXT), page.notes
    logged = [r for r in caplog.records if r.name == "shyfem_ui.pages.home" and r.exc_info]
    assert len(logged) == 1, [r.getMessage() for r in caplog.records]
    if where == "open":
        _assert_not_opened(setup, opened, navs)
    else:
        assert opened is not None and opened["work_dir"] == str(setup["folder"]), opened
        assert navs == ["Tutorial"], navs


@pytest.mark.asyncio
async def test_a_session_read_failing_after_the_commit_keeps_the_project_and_warns(
    setup, monkeypatch, caplog
):
    """In server mode the open reads the session first: if that read fails,
    load_project_context gets no user and returns None without raising. The
    project stays, and the user is warned that it was not opened."""
    from shyfem_ui.services.file_service import FileService

    def arm(mp, svc):
        # Armed inside the transaction (its last step), so the identity check
        # before the copy reads the session normally; the next read fails.
        state = {"fired": 0}
        real_register = FileService.register_existing_files
        real_validate = svc.validate_ws_token

        def validate_fails_once(token):
            mp.setattr(svc, "validate_ws_token", real_validate)
            state["fired"] += 1
            raise OperationalError("SELECT", {}, Exception("database is locked"))

        def register_then_arm(*a, **k):
            rows = real_register(*a, **k)
            mp.setattr(svc, "validate_ws_token", validate_fails_once)
            return rows

        mp.setattr(FileService, "register_existing_files", register_then_arm)
        return state

    with caplog.at_level(logging.WARNING, logger="shyfem_ui.pages.home"):
        page, errors, state, typed, opened, navs = await _create(setup, monkeypatch, arm)
    assert state["fired"] == 1, "the session read after the commit did not fail"
    assert errors == [], errors
    _assert_saved(setup)
    assert _CREATED in page.notes, page.notes
    assert not any(n.startswith(_FAILED) for n in page.notes), page.notes
    assert [t for m, t in typed if m.startswith(_OPEN_NOTE)] == ["warning"], typed
    _assert_warned_after_the_success_note(page, _OPEN_NOTE)
    assert not any(t in n for n in page.notes for t in _FAILURE_TEXT), page.notes
    logged = [r.getMessage() for r in caplog.records if r.name == "shyfem_ui.pages.home"]
    assert any("not found for this session" in m for m in logged), logged
    _assert_not_opened(setup, opened, navs)


@pytest.mark.asyncio
async def test_a_failure_before_the_commit_removes_the_copy_and_records_nothing(setup, monkeypatch):
    """The control: the transaction fails (the file rows cannot be added), so
    it is rolled back and the copied folder is removed, as before."""
    from shyfem_ui.services.file_service import FileService

    def arm(mp, _svc):
        state = {"fired": 0}

        def fail(*a, **k):
            state["fired"] += 1
            raise OperationalError("INSERT", {}, Exception("database is locked"))

        mp.setattr(FileService, "register_existing_files", fail)
        return state

    page, errors, state, _, opened, navs = await _create(setup, monkeypatch, arm)
    assert state["fired"] == 1, state
    assert errors == [], errors
    assert _records(setup) is None, "a record was kept"
    with setup["db"]() as s:
        assert s.execute(text("SELECT count(*) FROM grids")).scalar() == 0
    assert not setup["folder"].exists(), "the copy was kept"
    assert any(n.startswith(_FAILED) for n in page.notes), page.notes
    assert _CREATED not in page.notes, page.notes
    _assert_not_opened(setup, opened, navs)
