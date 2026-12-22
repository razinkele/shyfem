"""#481: sharing a project record that was removed meanwhile is refused with
a note, and never closes the session.

An administrator passes the owner check without the project being read
(``check_project_access`` returns "admin"), so a Home share dialog opened
before another session removed the record went on to insert a permission
row for a project that is gone: the foreign key refused it, the exception
left the effect, and Shiny closed the session. The gate now reads the
record, and the write reports a failure instead of raising.

The handlers live inside ``@module.server home_server`` (driving run_server
deadlocks under pytest): the helpers are tested for behaviour, the
handler's use of them by source inspection (as tests/test_sharing_audit.py).
"""

import logging
import re

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

import shyfem_ui.pages.home as home_page
from tests._test_helpers import get_server_source
from tests.test_db_fk import _fresh_engine


@pytest.fixture
def db(tmp_path, monkeypatch):
    """The migrated schema with foreign keys on, as in production."""
    return _fresh_engine(tmp_path, monkeypatch).get_session_factory()


def _user_row(db, name, role="user"):
    with db() as s:
        s.execute(
            text(
                "INSERT INTO users (username, password_hash, role, is_active) "
                "VALUES (:n, 'h', :r, 1)"
            ),
            {"n": name, "r": role},
        )
        s.commit()
        return s.execute(text("SELECT id FROM users WHERE username = :n"), {"n": name}).scalar()


@pytest.fixture
def people(db):
    ids = {
        n: _user_row(db, n, "admin" if n == "boss" else "user") for n in ("boss", "alice", "bob")
    }
    with db() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('lagoon', '/w', :o)"),
            {"o": ids["alice"]},
        )
        s.commit()
        ids["project"] = s.execute(text("SELECT id FROM projects")).scalar()
    return ids


def _as(ids, name, role="user"):
    return {"id": ids[name], "username": name, "role": role}


def _remove_project(db, pid):
    with db() as s:
        s.execute(text("DELETE FROM project_permissions WHERE project_id = :p"), {"p": pid})
        s.execute(text("DELETE FROM projects WHERE id = :p"), {"p": pid})
        s.commit()


def test_an_admin_is_told_a_removed_project_is_gone(db, people):
    pid = people["project"]
    admin = _as(people, "boss", "admin")
    assert home_page._sharing_denied_reason(pid, admin, session_factory=db) is None
    _remove_project(db, pid)
    reason = home_page._sharing_denied_reason(pid, admin, session_factory=db)
    assert reason and "no longer exists" in reason


def test_a_non_admin_still_reads_not_authorized_for_a_removed_project(db, people):
    pid = people["project"]
    _remove_project(db, pid)
    reason = home_page._sharing_denied_reason(pid, _as(people, "alice"), session_factory=db)
    assert reason and "not authorized" in reason


def test_a_share_is_written(db, people):
    pid = people["project"]
    assert home_page._share_with_user(pid, people["bob"], "viewer", session_factory=db) is None
    with db() as s:
        assert (
            s.execute(
                text("SELECT role FROM project_permissions WHERE project_id = :p AND user_id = :u"),
                {"p": pid, "u": people["bob"]},
            ).scalar()
            == "viewer"
        )


def test_a_share_that_fails_is_reported_not_raised(db, people):
    """The record goes between the gate and the write: the foreign key
    refuses the row, and the caller gets a message, not an exception."""
    pid = people["project"]
    _remove_project(db, pid)
    reason = home_page._share_with_user(pid, people["bob"], "viewer", session_factory=db)
    assert reason and "not added" in reason
    with db() as s:
        assert s.execute(text("SELECT count(*) FROM project_permissions")).scalar() == 0


def _do_share_body() -> str:
    src = get_server_source(home_page, "home_server")
    start = src.index("def _do_share():")
    end = src.find("\n    def ", start)
    return src[start : end if end != -1 else None]


def test_the_share_handler_writes_through_the_helper_and_stops_on_its_message():
    body = _do_share_body()
    assert ".share_project(" not in body  # only through _share_with_user
    m = re.search(
        r"failed = _share_with_user\(pid, uid, role\)\n(\s+)if failed:\n\1    "
        r"ui\.notification_show\(failed, [^\n]*\n\1    return\n",
        body,
    )
    assert m, "_do_share does not stop on _share_with_user's message"
    assert m.end() < body.index("_audit_sharing(")  # no audit line for a failed share
    assert m.end() < body.index("ui.modal_remove()")  # the dialog stays


# The gate's own reads. An exception out of a Share/Unshare effect closes the
# session (Shiny's unhandled-error path), so a failed read must come back as a
# refusal: never None (that would let the write go on), never raised.


def _refusing_factory():
    raise OperationalError("SELECT", {}, Exception("database is locked"))


def _table_gone(db):
    with db() as s:
        s.execute(text("ALTER TABLE projects RENAME TO projects_gone"))
        s.commit()
    return db


@pytest.mark.parametrize(
    "who", ["boss", "alice"]
)  # boss: the existence check; alice: the access check
@pytest.mark.parametrize("failure", ["no session", "no table"])
def test_a_failed_read_in_the_gate_is_a_refusal_not_an_exception(db, people, who, failure, caplog):
    actor = _as(people, who, "admin" if who == "boss" else "user")
    factory = _refusing_factory if failure == "no session" else _table_gone(db)
    with caplog.at_level(logging.ERROR, logger=home_page.__name__):
        reason = home_page._sharing_denied_reason(people["project"], actor, session_factory=factory)
    assert reason and "Could not check" in reason
    logged = [r for r in caplog.records if r.name == home_page.__name__ and r.exc_info]
    assert logged, "the failed read is not logged with its traceback"
