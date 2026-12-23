"""Clone judges the session as it stands at the write, not at the read.

Clone reads the project first (``load_project_context``, a viewer-level read
gate), then writes a new project owned by the user. The write is admitted by
``identity_denied_reason``, which refuses an unresolved identity in server
mode and a read-only tutorial account. That check, the target folder and the
owner come from a fresh read of the session taken after the project read,
with no ``await`` before the copy starts, so a logout, a deactivation or a
demotion to a tutorial account that lands between the two reads is refused.

The identity is the real one: an ``AuthService`` login session, a WS-auth
token minted from it, and ``LiveWSIdentity`` re-validating that token at each
read, in server mode with the project under the owner's home. The change is
made just after the project read, by wrapping ``load_project_context``.
"""

import pytest
from sqlalchemy import text

from tests.test_db_fk import _fresh_engine
from tests.test_editor_gate_read_failure import _user_row
from tests.test_files_lookup_failure import _settle
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _Page, _tree

_IDENTITY_MSG = "Session identity could not be verified"
_TUTORIAL_MSG = "Tutorial accounts are read-only"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    return _alice_lagoon(tmp_path, monkeypatch)


def _alice_lagoon(tmp_path, monkeypatch):
    """alice owns the project lagoon, in her home under user_data_root; the
    app runs in server mode."""
    import shyfem_ui.config as cfg

    base = _fresh_engine(tmp_path, monkeypatch)
    db = base.get_session_factory()
    folder = tmp_path / "users" / "alice" / "lagoon"
    (folder / "INPUT").mkdir(parents=True)
    (folder / "INPUT" / "mesh.grd").write_text("1 1 0 0.0 0.0\n")
    (tmp_path / "work").mkdir()
    uid = _user_row(db, "alice", "user")
    with db() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('lagoon', :w, :o)"),
            {"w": str(folder), "o": uid},
        )
        s.commit()
        pid = s.execute(text("SELECT id FROM projects")).scalar()
    config = cfg.Config(
        _env_file=None,
        database_url=cfg._config.database_url,
        work_dir=str(tmp_path / "work"),
        user_data_root=str(tmp_path / "users"),
        deployment_mode="server",
        default_admin_password="test-only-1234567",
    )
    monkeypatch.setattr(cfg, "_config", config)
    return {"db": db, "root": tmp_path, "uid": uid, "pid": pid, "config": config}


def _signed_in(setup):
    """alice's login session, and the live identity of a WS bound to it."""
    from shyfem_ui.services.auth_service import AuthService
    from shyfem_ui.services.ws_identity import LiveWSIdentity

    svc = AuthService(session_factory=setup["db"])
    session_token = svc.create_session(setup["uid"])
    identity = LiveWSIdentity(svc)
    identity.bind(svc.create_ws_token(setup["uid"], session_token))
    return svc, session_token, identity


def _change(setup, monkeypatch, svc, session_token, change):
    """Make ``change`` happen just after Clone's project read."""
    from shyfem_ui.services import project_context

    def logged_out():
        assert svc.delete_session(session_token)

    def deactivated():
        assert svc.update_user(setup["uid"], is_active=False) is not None

    def made_tutorial():
        assert svc.update_user(setup["uid"], role="tutorial") is not None

    def made_admin():
        assert svc.update_user(setup["uid"], role="admin") is not None

    def session_read_fails_once():
        real = svc.validate_ws_token

        def fail_once(token):
            monkeypatch.setattr(svc, "validate_ws_token", real)
            raise RuntimeError("database is locked")

        monkeypatch.setattr(svc, "validate_ws_token", fail_once)

    act = {
        "logged out": logged_out,
        "deactivated": deactivated,
        "made a tutorial account": made_tutorial,
        "made an administrator": made_admin,
        "session read fails once": session_read_fails_once,
    }[change]
    real_load = project_context.load_project_context

    def load_then_change(*a, **k):
        ctx = real_load(*a, **k)
        act()
        return ctx

    monkeypatch.setattr(project_context, "load_project_context", load_then_change)


async def _clone(setup, monkeypatch, change=None):
    """Home started while alice is signed in; ``change`` after the project
    read; then Clone. Returns the notes and the errors that reached Shiny."""
    from shyfem_ui.pages import home

    svc, session_token, identity = _signed_in(setup)
    page = _Page("home", monkeypatch)
    errors = _watch(page, monkeypatch)
    button = f"clone_{setup['pid']}"
    page.start(home.home_server, [button], {}, setup["config"], current_user=identity.current)
    await _settle(page)
    assert errors == [], f"home did not start cleanly: {errors!r}"
    if change:
        _change(setup, monkeypatch, svc, session_token, change)
    await page.click(button)
    return page.notes, errors


def _files(setup):
    """The users' homes and the work folder (not the database files)."""
    return _tree(setup["root"] / "users"), _tree(setup["root"] / "work")


def _projects(setup):
    with setup["db"]() as s:
        return s.execute(text("SELECT name, owner_id FROM projects ORDER BY id")).all()


@pytest.mark.asyncio
async def test_clone_works_while_the_session_holds(setup, monkeypatch):
    notes, errors = await _clone(setup, monkeypatch)
    assert errors == [], errors
    assert any(n.startswith("Cloned 'lagoon' as") for n in notes), notes
    rows = _projects(setup)
    assert len(rows) == 2 and rows[1][1] == setup["uid"], rows
    copies = _tree(setup["root"] / "users" / "alice")
    assert any(c.endswith("INPUT/mesh.grd") and not c.startswith("lagoon/") for c in copies)


@pytest.mark.asyncio
async def test_a_change_that_keeps_the_write_allowed_still_clones(setup, monkeypatch):
    """The fresh read is a check, not a refusal of any change: alice made an
    administrator after the read still clones, as alice."""
    notes, errors = await _clone(setup, monkeypatch, "made an administrator")
    assert errors == [], errors
    assert any(n.startswith("Cloned 'lagoon' as") for n in notes), notes
    rows = _projects(setup)
    assert len(rows) == 2 and rows[1][1] == setup["uid"], rows


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change, message",
    [
        ("logged out", _IDENTITY_MSG),
        ("deactivated", _IDENTITY_MSG),
        ("session read fails once", _IDENTITY_MSG),
        ("made a tutorial account", _TUTORIAL_MSG),
    ],
)
async def test_a_session_lost_after_the_project_read_is_refused_at_the_write(
    setup, monkeypatch, change, message
):
    before = _files(setup)
    notes, errors = await _clone(setup, monkeypatch, change)
    assert errors == [], errors
    assert any(message in n for n in notes), notes
    # Refused by the identity check, not later by the folder or the copy.
    assert not any(n.startswith(("Cloned", "Clone failed")) for n in notes), notes
    assert [r[0] for r in _projects(setup)] == ["lagoon"], "a project was recorded"
    assert _files(setup) == before, "a copy was written"
