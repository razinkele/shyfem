"""A failed database read in ``editor_denied_reason`` is a refusal, never an
exception.

Every write handler, and the viewer-level reads of Files (Download) and
Visualize (Load data, Load comparison), asks ``editor_denied_reason`` first
and returns with its reason when it gives one. For a project member the gate
reads the member's role from the database. When that read failed ("database
is locked", a missing table) the exception left the gate and the handler,
and Shiny closes the session on an exception out of an effect. The gate now
refuses with a note and logs the error; nothing is written or read.

An administrator passes on the role alone (``check_project_access`` returns
"admin" without a read), and a tutorial account is refused a write before
any read: their answers do not depend on the database, and stay as they were.
"""

import logging

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

import shyfem_ui.services.access_control as access_control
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
    """alice owns the project, carol may view it, boss is an administrator and
    tom a tutorial account with an editor grant."""
    roles = {"alice": "user", "carol": "user", "boss": "admin", "tom": "tutorial"}
    ids = {n: _user_row(db, n, r) for n, r in roles.items()}
    with db() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('lagoon', '/w', :o)"),
            {"o": ids["alice"]},
        )
        s.commit()
        ids["project"] = s.execute(text("SELECT id FROM projects")).scalar()
        for name, role in (("carol", "viewer"), ("tom", "editor")):
            s.execute(
                text(
                    "INSERT INTO project_permissions (project_id, user_id, role) "
                    "VALUES (:p, :u, :r)"
                ),
                {"p": ids["project"], "u": ids[name], "r": role},
            )
        s.commit()
    ids["roles"] = roles
    return ids


def _as(people, name):
    return {"id": people[name], "username": name, "role": people["roles"][name]}


def _refusing_factory():
    raise OperationalError("SELECT", {}, Exception("database is locked"))


def _table_gone(db):
    with db() as s:
        s.execute(text("ALTER TABLE projects RENAME TO projects_gone"))
        s.commit()
    return db


def _failing_factory():
    raise RuntimeError("not a database error")


def _broken(db, failure):
    if failure == "no session":
        return _refusing_factory
    if failure == "no table":
        return _table_gone(db)
    return _failing_factory


FAILURES = ["no session", "no table", "other error"]


def test_the_answers_hold_while_the_database_can_be_read(db, people):
    """The cases below differ from these only in the failed read."""
    for who, min_role in (("alice", "editor"), ("carol", "viewer")):
        assert (
            access_control.editor_denied_reason(
                people["project"],
                _as(people, who),
                min_role=min_role,
                is_server_mode=True,
                session_factory=db,
            )
            is None
        )


# alice: a write (editor) by the owner; carol: a viewer-level read (Download,
# Visualize). Both are project members, so the gate reads their role.
@pytest.mark.parametrize("who, min_role", [("alice", "editor"), ("carol", "viewer")])
@pytest.mark.parametrize("failure", FAILURES)
def test_a_failed_read_in_the_gate_is_a_refusal_not_an_exception(
    db, people, who, min_role, failure, caplog
):
    factory = _broken(db, failure)
    with caplog.at_level(logging.ERROR, logger=access_control.__name__):
        reason = access_control.editor_denied_reason(
            people["project"],
            _as(people, who),
            min_role=min_role,
            is_server_mode=True,
            session_factory=factory,
        )
    assert reason and "Could not check" in reason
    logged = [r for r in caplog.records if r.name == access_control.__name__ and r.exc_info]
    assert logged, "the failed read is not logged with its traceback"


@pytest.mark.parametrize("failure", FAILURES)
def test_answers_given_without_a_read_are_unchanged(db, people, failure):
    """An administrator still passes and a tutorial write still gets the
    read-only note: neither waits for the database."""
    factory = _broken(db, failure)
    assert (
        access_control.editor_denied_reason(
            people["project"],
            _as(people, "boss"),
            min_role="editor",
            is_server_mode=True,
            session_factory=factory,
        )
        is None
    )
    assert (
        access_control.editor_denied_reason(
            people["project"],
            _as(people, "tom"),
            min_role="editor",
            is_server_mode=True,
            session_factory=factory,
        )
        == access_control._TUTORIAL_READONLY_MSG
    )
