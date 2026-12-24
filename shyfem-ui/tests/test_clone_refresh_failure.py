"""A failed project-list read right after a clone keeps the session and the clone.

Clone copies the project, records the copy, says "Cloned ...", then reads
the dashboard's project list again. If that read fails (a locked database),
the error must not leave the effect -- Shiny would close the session -- and
must not be reported as a failure of the clone, which is already saved. It
is logged, the user is told the list could not be refreshed, and the list
shows the copy at its next re-check (``_poll_visible_projects``).

The fault is armed by the copy itself (once ``clone_and_register`` has
returned) and fails only a list read called from ``_do_clone``, so it hits
the clone's own refresh, never the start-up load or a re-check; each fault
test checks that it fired exactly once.
"""

import ast
import asyncio
import inspect
import logging
import traceback

import pytest
from sqlalchemy.exc import OperationalError

from tests.test_clone_write_check import _alice_lagoon, _projects, _signed_in
from tests.test_files_lookup_failure import _settle
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _Page, _tree

_LIST_NOTE = "The project list could not be refreshed"
FAILURES = {
    "locked": lambda: OperationalError("SELECT", {}, Exception("database is locked")),
    "other error": lambda: RuntimeError("list read broke"),
}
# Text of the failures above that must not reach a note.
_FAILURE_TEXT = ("locked", "broke", "SELECT")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    return _alice_lagoon(tmp_path, monkeypatch)


def _fail_the_clones_list_read(monkeypatch, failure):
    """After the copy, the clone's next project-list read fails, once."""
    from shyfem_ui.pages import home
    from shyfem_ui.services import project_export

    state = {"armed": False, "fired": 0}
    real_list = home._dashboard_projects

    def list_read(*a, **k):
        if state["armed"] and "_do_clone" in [f.name for f in traceback.extract_stack()]:
            state["armed"] = False
            state["fired"] += 1
            raise FAILURES[failure]()
        return real_list(*a, **k)

    monkeypatch.setattr(home, "_dashboard_projects", list_read)
    real_clone = project_export.clone_and_register

    async def clone_then_arm(*a, **k):
        result = await real_clone(*a, **k)
        state["armed"] = True
        return result

    monkeypatch.setattr(project_export, "clone_and_register", clone_then_arm)
    return state


async def _clone(setup, monkeypatch, failure=None, poll=None):
    """Home started while alice is signed in, then Clone; ``failure`` fails
    the clone's list read after the copy; ``poll`` sets the re-check period.
    Returns the page, the errors that reached Shiny, the fault's state, the
    page's project list and the notes with their types."""
    from shiny import ui

    from shyfem_ui.pages import home

    if poll is not None:
        monkeypatch.setattr(home, "IDENTITY_POLL_SECONDS", poll)
    _, _, identity = _signed_in(setup)
    page = _Page("home", monkeypatch)
    typed = []

    def note(msg, *a, type=None, **k):
        page.notes.append(str(msg))
        typed.append((str(msg), type))

    monkeypatch.setattr(ui, "notification_show", note)
    errors = _watch(page, monkeypatch)
    button = f"clone_{setup['pid']}"
    shown = {}

    def server(*a, **k):
        shown.update(home.home_server(*a, **k))

    page.start(server, [button], {}, setup["config"], current_user=identity.current)
    await _settle(page)
    assert errors == [], f"home did not start cleanly: {errors!r}"
    state = _fail_the_clones_list_read(monkeypatch, failure) if failure else None
    await page.click(button)
    return page, errors, state, shown["projects"], typed


def _listed(projects):
    from shiny import reactive

    with reactive.isolate():
        return [p["name"] for p in projects.get()]


def _copy_written(setup):
    return any(
        c.endswith("INPUT/mesh.grd") and not c.startswith("lagoon/")
        for c in _tree(setup["root"] / "users" / "alice")
    )


@pytest.mark.asyncio
async def test_a_clone_with_a_working_list_read_lists_the_copy(setup, monkeypatch):
    page, errors, _, projects, _ = await _clone(setup, monkeypatch)
    assert errors == [], errors
    assert any(n.startswith("Cloned 'lagoon' as") for n in page.notes), page.notes
    assert not any(_LIST_NOTE in n for n in page.notes), page.notes
    assert len(_listed(projects)) == 2, _listed(projects)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", sorted(FAILURES))
async def test_a_failed_list_read_after_the_clone_keeps_the_session_and_the_clone(
    setup, monkeypatch, caplog, failure
):
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        page, errors, state, _, typed = await _clone(setup, monkeypatch, failure)
    assert state["fired"] == 1, "the clone's own list read did not fail"
    assert errors == [], errors
    # The clone is saved, and said so; the failed read is not its verdict.
    assert any(n.startswith("Cloned 'lagoon' as") for n in page.notes), page.notes
    assert not any(n.startswith("Clone failed") for n in page.notes), page.notes
    rows = _projects(setup)
    assert len(rows) == 2 and rows[1][1] == setup["uid"], rows
    assert _copy_written(setup), "the copy is gone"
    # The user is told the list is stale, as a warning, without the error.
    assert [t for m, t in typed if m.startswith(_LIST_NOTE)] == ["warning"], typed
    assert not any(t in n for n in page.notes for t in _FAILURE_TEXT), page.notes
    logged = [r for r in caplog.records if r.name == "shyfem_ui.pages.home" and r.exc_info]
    assert len(logged) == 1 and "project list" in logged[0].getMessage(), [
        r.getMessage() for r in caplog.records
    ]


@pytest.mark.asyncio
async def test_without_a_re_check_the_list_stays_without_the_copy(setup, monkeypatch):
    """The control for the next test: the clone's own refresh failed, so
    only a later read can list the copy."""
    page, errors, state, projects, _ = await _clone(setup, monkeypatch, "locked", poll=3600)
    assert state["fired"] == 1, "the clone's own list read did not fail"
    assert errors == [], errors
    await _settle(page)
    assert _listed(projects) == ["lagoon"], _listed(projects)


@pytest.mark.asyncio
async def test_the_list_shows_the_copy_at_its_next_re_check(setup, monkeypatch):
    page, errors, state, projects, _ = await _clone(setup, monkeypatch, "locked", poll=0.05)
    assert state["fired"] == 1, "the clone's own list read did not fail"
    assert errors == [], errors
    for _ in range(50):
        if len(_listed(projects)) == 2:
            break
        await asyncio.sleep(0.02)
        await _settle(page, rounds=1)
    assert len(_listed(projects)) == 2, _listed(projects)
    assert errors == [], errors


def test_only_these_handlers_read_the_project_list_without_the_guard():
    """Clone and the tutorial project read the list after their saved change
    through _refresh_projects_after, which keeps a failed read from closing
    the session. The bare _refresh_projects() calls left are listed here, so a
    new one is a decision: the start-up load and the re-check have their
    own handlers; the others are not yet converted. Only direct calls by
    name are seen: a call through another name for the function is not."""
    from shyfem_ui.pages import home

    tree = ast.parse(inspect.getsource(home))
    (fn,) = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "home_server"]
    parents = {c: p for p in ast.walk(fn) for c in ast.iter_child_nodes(p)}

    def callers(name):
        found = []
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == name:
                p = node
                while not isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    p = parents[p]
                found.append(p.name)
        return sorted(found)

    assert callers("_refresh_projects") == sorted(
        [
            "_load_data",
            "_poll_visible_projects",
            "_refresh_projects_after",
            "_create_project",
            "_do_import_grid",
            "_do_import_project",
            "_do_share",
            "_unshare",
        ]
    )
    assert callers("_refresh_projects_after") == ["_create_tutorial_project", "_do_clone"]
