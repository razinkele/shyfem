"""A failed database read in Home's project lookups is a refusal, never an
exception.

Open (the Open dialog's link, the project's name and its Load link in the
projects table), Details, Export and Clone each read the project through
``load_project_context`` first: the user's role on it (for a signed-in user
other than an administrator), then the project with its grids, simulations
and files. That read had no error handling: when it failed the
exception left the effect, and Shiny closes the session on an exception out
of an effect. Each handler now shows a note, logs the error and returns;
nothing is opened, shown, offered or copied.

The cases are an administrator and local mode without a user (neither reads a
role, so the project read fails), a member whose project read fails on a
table the role read does not use (``grids``), and a user for whom the database
fails just after the user is read (a member's role read then fails).

In server mode the live identity is read from the database at each call and
is None when that read fails (``LiveWSIdentity.current``); the server-mode
cases model that read and run the page with a server-mode config, the
project folder under the owner's home (``user_data_root/alice``). A database
that cannot be read at all still ends at "Project not found": the identity
read fails first and ``load_project_context`` refuses a None user in server
mode without reading.

The real ``home_server`` runs on a real Shiny session (the page harness of
``test_page_choice_checks``), started while the database can be read.
"""

import ast
import inspect
import json
import logging

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tests.test_db_fk import _fresh_engine
from tests.test_editor_gate_read_failure import _user_row
from tests.test_files_lookup_failure import _settle
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _Page, _tree

# The six controls that read a project through load_project_context: three
# open it (_activate_project).
BUTTONS = {
    "open dialog": "open_proj_{}",
    "name link": "project_{}",
    "load link": "load_{}",
    "details": "details_{}",
    "export": "export_{}",
    "clone": "clone_{}",
}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """alice owns the project lagoon, in her home under user_data_root; boss is
    an administrator."""
    base = _fresh_engine(tmp_path, monkeypatch)
    db = base.get_session_factory()
    users = tmp_path / "users"
    folder = users / "alice" / "lagoon"
    (folder / "INPUT").mkdir(parents=True)
    (folder / "INPUT" / "mesh.grd").write_text("1 1 0 0.0 0.0\n")
    (tmp_path / "work").mkdir()
    ids = {n: _user_row(db, n, r) for n, r in (("alice", "user"), ("boss", "admin"))}
    with db() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('lagoon', :w, :o)"),
            {"w": str(folder), "o": ids["alice"]},
        )
        s.commit()
        ids["project"] = s.execute(text("SELECT id FROM projects")).scalar()
    return {
        "base": base,
        "db": db,
        "root": tmp_path,
        "ids": ids,
        "lock_after_user_read": False,
    }


def _refusing_factory():
    raise OperationalError("SELECT", {}, Exception("database is locked"))


def _failing_factory():
    raise RuntimeError("not a database error")


def _rename(setup, table):
    with setup["db"]() as s:
        s.execute(text(f"ALTER TABLE {table} RENAME TO {table}_gone"))
        s.commit()


def _break(setup, monkeypatch, failure):
    """Make the reads fail from now on."""
    if failure == "no session":
        monkeypatch.setattr(setup["base"], "_SessionLocal", _refusing_factory)
    elif failure == "other error":
        monkeypatch.setattr(setup["base"], "_SessionLocal", _failing_factory)
    elif failure == "no projects table":
        _rename(setup, "projects")
    elif failure == "no grids table":
        _rename(setup, "grids")
    elif failure == "locked after the user read":
        setup["lock_after_user_read"] = True
    else:
        raise AssertionError(failure)


def _configs(setup, monkeypatch, server):
    """The page's config; in server mode also the global one, which
    load_project_context reads."""
    import shyfem_ui.config as cfg

    root = setup["root"]
    if not server:
        return cfg.Config(_env_file=None, work_dir=str(root / "work"), deployment_mode="local")
    config = cfg.Config(
        _env_file=None,
        database_url=cfg._config.database_url,
        work_dir=str(root / "work"),
        user_data_root=str(root / "users"),
        deployment_mode="server",
        default_admin_password="test-only-1234567",
    )
    monkeypatch.setattr(cfg, "_config", config)
    return config


def _identity(setup, monkeypatch, who, live):
    """The page's ``current_user``. ``live``: as ``LiveWSIdentity.current``,
    the user as the database has it now, or None when it cannot be read.
    After ``_break(..., "locked after the user read")`` the database fails
    just after the next read of the user."""
    if who is None:
        return None
    uid = setup["ids"][who]
    fixed = {"id": uid, "username": who, "role": "admin" if who == "boss" else "user"}

    def current_user():
        if live:
            try:
                with setup["base"].get_session_factory()() as s:
                    row = s.execute(
                        text("SELECT id, username, role FROM users WHERE id = :i"), {"i": uid}
                    ).one()
                user = {"id": row[0], "username": row[1], "role": row[2]}
            except Exception:
                user = None
        else:
            user = dict(fixed)
        if setup["lock_after_user_read"]:
            monkeypatch.setattr(setup["base"], "_SessionLocal", _refusing_factory)
        return user

    return current_user


async def _home(setup, monkeypatch, who, server=False):
    """Home with alice's project listed, started while the database can be
    read. Returns the page, the errors that reached Shiny, the active-project
    value and the pages navigated to."""
    from shiny import reactive

    from shyfem_ui.pages import home

    config = _configs(setup, monkeypatch, server)
    active = reactive.value(None)
    navs = []
    page = _Page("home", monkeypatch)
    errors = _watch(page, monkeypatch)
    pid = setup["ids"]["project"]
    page.start(
        home.home_server,
        [b.format(pid) for b in BUTTONS.values()],
        {},
        config,
        active_project=active,
        nav_callback=navs.append,
        current_user=_identity(setup, monkeypatch, who, live=server),
    )
    await _settle(page)
    assert errors == [], f"home did not start cleanly: {errors!r}"
    return page, errors, active, navs


async def _click(page, setup, entry):
    await page.click(BUTTONS[entry].format(setup["ids"]["project"]))


def _active(active):
    from shiny import reactive

    with reactive.isolate():
        return active.get()


def _modal_shown(page):
    return any(m.get("modal", {}).get("type") == "show" for m in page.sent)


def _offered(page):
    return any("download_file" in (m.get("custom") or {}) for m in page.sent)


def _projects(setup):
    """The project names, wherever the table is (one case renames it)."""
    with setup["db"]() as s:
        names = {r[0] for r in s.execute(text("SELECT name FROM sqlite_master"))}
        table = "projects" if "projects" in names else "projects_gone"
        return sorted(r[0] for r in s.execute(text(f"SELECT name FROM {table}")))


def _files(setup):
    root = setup["root"]
    return _tree(root / "users"), _tree(root / "work")


def _done(page, setup, entry, active, navs):
    """What the action did: the evidence of each button's success."""
    opened = _active(active) is not None or navs != []
    return {
        "open dialog": opened,
        "name link": opened,
        "load link": opened,
        "details": _modal_shown(page),
        "export": _offered(page),
        "clone": _projects(setup) != ["lagoon"],
    }[entry]


@pytest.mark.asyncio
@pytest.mark.parametrize("server", [False, True], ids=["local", "server"])
@pytest.mark.parametrize("entry", list(BUTTONS))
async def test_each_button_works_while_the_database_can_be_read(setup, monkeypatch, entry, server):
    """The cases below differ from these only in the failed read."""
    page, errors, active, navs = await _home(setup, monkeypatch, "alice", server=server)
    await _click(page, setup, entry)
    assert errors == [], errors
    assert _done(page, setup, entry, active, navs), page.notes
    if entry in ("open dialog", "name link", "load link"):
        assert _active(active)["name"] == "lagoon"
        assert navs == ["Grid Prep"]
        assert "Opened project: lagoon" in page.notes
    if entry == "details":
        # The folder as the page's config shows it: relative to the owner's
        # home in server mode, the full path in local mode.
        shown = json.dumps([m for m in page.sent if m.get("modal", {}).get("type") == "show"])
        folder = setup["root"] / "users" / "alice" / "lagoon"
        assert ("~/lagoon" in shown) == server and (str(folder) in shown) != server
    if entry == "export":
        assert "Exported 'lagoon'" in page.notes
    if entry == "clone":
        assert any(n.startswith("Cloned 'lagoon' as") for n in page.notes), page.notes
        assert len(_projects(setup)) == 2
        # The copy goes under the owner's home in server mode, the work folder
        # in local mode.
        copies = _tree(setup["root"] / ("users/alice" if server else "work"))
        assert any(
            c.endswith("INPUT/mesh.grd") and not c.startswith("lagoon/") for c in copies
        ), copies
    assert not any("Could not read the project" in n for n in page.notes), page.notes


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", list(BUTTONS))
async def test_server_mode_an_unreadable_database_still_shows_project_not_found(
    setup, monkeypatch, entry
):
    """Unchanged: the identity read fails first, and load_project_context
    refuses a None user in server mode without reading."""
    page, errors, active, navs = await _home(setup, monkeypatch, "alice", server=True)
    before = _files(setup)
    _break(setup, monkeypatch, "no session")
    await _click(page, setup, entry)
    assert errors == [], errors
    assert any("Project not found" in n for n in page.notes), page.notes
    assert not _done(page, setup, entry, active, navs)
    assert _files(setup) == before


# (who, failure, server mode with the identity read from the database)
CASES = [
    ("boss", "no session", False),
    ("boss", "no projects table", False),
    ("boss", "other error", False),
    (None, "no session", False),
    ("alice", "no grids table", False),
    ("alice", "locked after the user read", False),
    ("boss", "no projects table", True),
    ("boss", "locked after the user read", True),
    ("alice", "no grids table", True),
    ("alice", "locked after the user read", True),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("who, failure, server", CASES)
@pytest.mark.parametrize("entry", list(BUTTONS))
async def test_a_failed_project_read_is_a_refusal(
    setup, monkeypatch, caplog, entry, who, failure, server
):
    page, errors, active, navs = await _home(setup, monkeypatch, who, server=server)
    before = _files(setup)
    _break(setup, monkeypatch, failure)
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        await _click(page, setup, entry)
    assert errors == [], f"an error reached Shiny and closed the session: {errors!r}"
    assert any("Could not read the project" in n for n in page.notes), page.notes
    assert not any("Project not found" in n for n in page.notes), page.notes
    assert not _done(page, setup, entry, active, navs), "the action ran"
    assert _active(active) is None and navs == []
    assert not _modal_shown(page) and not _offered(page)
    assert _files(setup) == before, "a file was written or copied"
    assert _projects(setup) == ["lagoon"], "a project was recorded"
    logged = [r for r in caplog.records if r.name == "shyfem_ui.pages.home" and r.exc_info]
    assert logged, "the failed read is not logged with its traceback"


def test_details_reads_the_user_once():
    """The read and the folder shown judge one read of the user: in server mode
    each _user() call reads the database and is None when that read fails."""
    from shyfem_ui.pages import home

    tree = ast.parse(inspect.getsource(home))
    fn = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_show_details"
    )
    calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call)]
    assert [ast.unparse(c) for c in calls if ast.unparse(c.func) == "_user"] == ["_user()"]
    for name, arg in (("load_project_context", "user"), ("config.display_path", None)):
        found = [c for c in calls if ast.unparse(c.func) == name]
        assert len(found) == 1, (name, found)
        value = (
            next(k.value for k in found[0].keywords if k.arg == arg) if arg else found[0].args[1]
        )
        assert ast.unparse(value) == "_usr", (name, ast.unparse(value))
