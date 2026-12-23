"""A failed database read in Home → Import Grid's project lookup is a
refusal, never an exception.

After the editor check, Import Grid reads the target project
(``load_project_context``: the user's role again, then the project with its
grids, simulations and files) to find its folder. That read had no error
handling: when it failed the exception left the effect, and Shiny closes the
session on an exception out of an effect. The handler now shows a note, logs
the error and returns; nothing is copied or recorded, and the dialog stays
open, as on the handler's other refusals.

A member's failed role read already ends at the editor check (#491), so the
cases below are the ones that get past it: an administrator, and local mode
without a user (neither reads before the project); a member whose project
read fails on a table the check does not read (``grids``); and a member for
whom the database fails just after the editor check.

In server mode the live identity is read from the database at each call and
is None when that read fails (``LiveWSIdentity.current``). The handler reads
it once and gives that user to the path check, the editor check and the
project read; a second read after the editor check turned a database that
failed in between into "Project not found". The server-mode cases model the
identity read; a wholly unreadable database is refused at the identity
check, as in #491.

The real ``home_server`` runs on a real Shiny session (the page harness of
``test_page_choice_checks``). The local-mode cases give a fixed user, so the
checks read roles but no identity is read.
"""

import logging

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tests.test_db_fk import _fresh_engine
from tests.test_editor_gate_read_failure import _user_row
from tests.test_files_lookup_failure import _settle
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _config, _Page, _tree

_MESH = "1 1 0 0.0 0.0\n"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """alice owns the project lagoon, whose INPUT holds mesh.grd; boss is an
    administrator."""
    base = _fresh_engine(tmp_path, monkeypatch)
    db = base.get_session_factory()
    work = tmp_path / "work" / "lagoon"
    (work / "INPUT").mkdir(parents=True)
    (work / "INPUT" / "mesh.grd").write_text(_MESH)
    ids = {n: _user_row(db, n, r) for n, r in (("alice", "user"), ("boss", "admin"))}
    with db() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('lagoon', :w, :o)"),
            {"w": str(work), "o": ids["alice"]},
        )
        s.commit()
        ids["project"] = s.execute(text("SELECT id FROM projects")).scalar()
    return {"base": base, "db": db, "work": work, "ids": ids, "home": tmp_path}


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
    elif failure == "locked after the editor check":
        from shyfem_ui.services import access_control

        real_gate = access_control.editor_denied_reason

        def gate_then_lock(*a, **k):
            reason = real_gate(*a, **k)
            monkeypatch.setattr(setup["base"], "_SessionLocal", _refusing_factory)
            return reason

        monkeypatch.setattr(access_control, "editor_denied_reason", gate_then_lock)
    else:
        raise AssertionError(failure)


def _grids(setup):
    """The Grid rows, wherever the table is (one case renames it)."""
    with setup["db"]() as s:
        names = {r[0] for r in s.execute(text("SELECT name FROM sqlite_master"))}
        table = "grids" if "grids" in names else "grids_gone"
        return s.execute(text(f"SELECT name, grd_file FROM {table}")).all()


def _server_mode(monkeypatch):
    """The global config, which the editor check and load_project_context
    read, in server mode."""
    import shyfem_ui.config as cfg

    monkeypatch.setattr(
        cfg,
        "_config",
        cfg.Config(
            _env_file=None,
            database_url=cfg._config.database_url,
            deployment_mode="server",
            default_admin_password="test-only-1234567",
        ),
    )


def _live_identity(setup, who):
    """As ``LiveWSIdentity.current``: the user as the database has it now, or
    None when it cannot be read."""
    uid = setup["ids"][who]

    def current_user():
        try:
            with setup["base"].get_session_factory()() as s:
                row = s.execute(
                    text("SELECT id, username, role FROM users WHERE id = :i"), {"i": uid}
                ).one()
            return {"id": row[0], "username": row[1], "role": row[2]}
        except Exception:
            return None

    return current_user


async def _home(setup, monkeypatch, who, live=False):
    """Home with the Import Grid form filled in, started while the database
    can be read. ``live``: read the identity from the database at each call."""
    from shyfem_ui.pages import home

    ids = setup["ids"]
    if who is None:
        current_user = None
    elif live:
        current_user = _live_identity(setup, who)
    else:
        role = "admin" if who == "boss" else "user"
        user = {"id": ids[who], "username": who, "role": role}

        def current_user():
            return user

    page = _Page("home", monkeypatch)
    errors = _watch(page, monkeypatch)
    page.start(
        home.home_server,
        ["import_confirm_btn"],
        {
            "import_grd_path": str(setup["work"] / "INPUT" / "mesh.grd"),
            "import_project_id": str(ids["project"]),
            "import_grid_name": "",
        },
        _config(setup["home"]),
        current_user=current_user,
    )
    await _settle(page)
    assert errors == [], f"home did not start cleanly: {errors!r}"
    return page, errors


def _modal_removed(page):
    return any(m.get("modal", {}).get("type") == "remove" for m in page.sent)


@pytest.mark.asyncio
async def test_import_grid_works_while_the_database_can_be_read(setup, monkeypatch):
    """The cases below differ from this one only in the failed read."""
    page, errors = await _home(setup, monkeypatch, "alice")
    await page.click("import_confirm_btn")
    assert errors == [], errors
    assert "Imported grid 'mesh' into project" in page.notes, page.notes
    assert _grids(setup) == [("mesh", "GRID/mesh.grd")]
    assert _modal_removed(page)


@pytest.mark.asyncio
async def test_a_members_failed_role_read_still_ends_at_the_editor_check(setup, monkeypatch):
    """Unchanged since #491: these cases never reach the project read."""
    page, errors = await _home(setup, monkeypatch, "alice")
    _break(setup, monkeypatch, "no session")
    await page.click("import_confirm_btn")
    assert errors == [], errors
    assert any("Could not check your access" in n for n in page.notes), page.notes
    assert not (setup["work"] / "GRID").exists()


@pytest.mark.asyncio
async def test_server_mode_an_unreadable_database_ends_at_the_identity_check(setup, monkeypatch):
    """Unchanged since #491: the identity read fails first."""
    _server_mode(monkeypatch)
    page, errors = await _home(setup, monkeypatch, "boss", live=True)
    _break(setup, monkeypatch, "no session")
    await page.click("import_confirm_btn")
    assert errors == [], errors
    assert any("Session identity could not be verified" in n for n in page.notes), page.notes
    assert not (setup["work"] / "GRID").exists()


# (who, failure, server mode with the identity read from the database)
CASES = [
    ("boss", "no session", False),
    ("boss", "no projects table", False),
    ("boss", "other error", False),
    (None, "no session", False),
    ("alice", "no grids table", False),
    ("alice", "locked after the editor check", False),
    ("boss", "no projects table", True),
    ("alice", "no grids table", True),
    ("boss", "locked after the editor check", True),
    ("alice", "locked after the editor check", True),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("who, failure, server", CASES)
async def test_a_failed_project_read_in_import_grid_is_a_refusal(
    setup, monkeypatch, caplog, who, failure, server
):
    if server:
        _server_mode(monkeypatch)
    page, errors = await _home(setup, monkeypatch, who, live=server)
    before = _tree(setup["work"])
    _break(setup, monkeypatch, failure)
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.home"):
        await page.click("import_confirm_btn")
    assert errors == [], f"an error reached Shiny and closed the session: {errors!r}"
    assert any("Could not read the project" in n for n in page.notes), page.notes
    assert _tree(setup["work"]) == before, "something was copied into the project"
    assert _grids(setup) == [], "a Grid row was recorded"
    assert not _modal_removed(page), "the dialog closed; the other refusals leave it open"
    logged = [r for r in caplog.records if r.name == "shyfem_ui.pages.home" and r.exc_info]
    assert logged, "the failed read is not logged with its traceback"
