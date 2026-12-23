"""A failed database read in the job gates is a refusal, never an exception.

``job_cancel_denied_reason`` (Run: Cancel on the active job and on the
selected one; Ensemble: Cancel) and ``job_read_denied_reason`` (Run: the job
details, View log, the log viewer's Refresh and the automatic log refresh)
read the user's role on the job's project from the database when the user is
neither an administrator nor the job's owner. When that read failed
("database is locked", a missing table) the exception left the gate; out of
a Cancel, View log or Refresh effect it closed the session. The gates now
refuse with a note and log the error; nothing is cancelled or shown.

An administrator and the job's owner pass without a read, a tutorial
account is refused a cancel before any read, and a job with no project is
refused without one: those answers stay as they were.
"""

import logging

import pytest
from sqlalchemy import text

import shyfem_ui.services.access_control as access_control
from shyfem_ui.pages.ensemble import _cancel_jobs
from tests.test_db_fk import _fresh_engine
from tests.test_editor_gate_read_failure import FAILURES, _broken, _user_row
from tests.test_ensemble_helpers import _job, _MockJobQueue


@pytest.fixture
def db(tmp_path, monkeypatch):
    """The migrated schema with foreign keys on, as in production."""
    return _fresh_engine(tmp_path, monkeypatch).get_session_factory()


@pytest.fixture
def people(db):
    """alice owns the project and the job; bob may edit the project, carol may
    view it, erin has no role on it; boss is an administrator and tom a
    tutorial account with an editor grant."""
    roles = {
        "alice": "user",
        "bob": "user",
        "carol": "user",
        "erin": "user",
        "boss": "admin",
        "tom": "tutorial",
    }
    ids = {n: _user_row(db, n, r) for n, r in roles.items()}
    with db() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('lagoon', '/w', :o)"),
            {"o": ids["alice"]},
        )
        s.commit()
        ids["project"] = s.execute(text("SELECT id FROM projects")).scalar()
        for name, role in (("bob", "editor"), ("carol", "viewer"), ("tom", "editor")):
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


GATES = {
    "cancel": access_control.job_cancel_denied_reason,
    "read": access_control.job_read_denied_reason,
}


def _ask(gate, people, who, factory, *, project=True):
    """The gate's answer for ``who`` on alice's job (in alice's project)."""
    return GATES[gate](
        job_user_id=people["alice"],
        job_project_id=people["project"] if project else None,
        user=_as(people, who),
        is_server_mode=True,
        session_factory=factory,
    )


# Each gate is asked for one user its role read allows and one it refuses.
READS = [("cancel", "bob"), ("cancel", "carol"), ("read", "carol"), ("read", "erin")]


def test_the_answers_while_the_database_can_be_read(db, people):
    """The cases below differ from these only in the failed read."""
    assert _ask("cancel", people, "bob", db) is None
    assert _ask("cancel", people, "carol", db).startswith("Permission denied")
    assert _ask("read", people, "carol", db) is None
    assert _ask("read", people, "erin", db).startswith("Permission denied")


@pytest.mark.parametrize("gate, who", READS)
@pytest.mark.parametrize("failure", FAILURES)
def test_a_failed_read_in_a_job_gate_is_a_refusal_not_an_exception(
    db, people, gate, who, failure, caplog
):
    factory = _broken(db, failure)
    with caplog.at_level(logging.ERROR, logger=access_control.__name__):
        reason = _ask(gate, people, who, factory)
    assert reason and "Could not check" in reason
    logged = [r for r in caplog.records if r.name == access_control.__name__ and r.exc_info]
    assert logged, "the failed read is not logged with its traceback"


@pytest.mark.parametrize("failure", FAILURES)
def test_answers_given_without_a_read_are_unchanged(db, people, failure):
    """An administrator and the job's owner still pass, a tutorial cancel
    still gets the read-only note, and a job with no project is still
    refused: none of them waits for the database."""
    factory = _broken(db, failure)
    for gate in GATES:
        assert _ask(gate, people, "boss", factory) is None
        assert _ask(gate, people, "alice", factory) is None
    assert _ask("cancel", people, "tom", factory) == access_control._TUTORIAL_READONLY_MSG
    assert _ask("cancel", people, "bob", factory, project=False).startswith("Permission denied")
    assert _ask("read", people, "carol", factory, project=False).startswith("Permission denied")
    # Local (single-user) mode has no roles to read: both gates allow.
    for gate in GATES:
        assert (
            GATES[gate](
                job_user_id=people["alice"],
                job_project_id=people["project"],
                user=_as(people, "erin"),
                is_server_mode=False,
                session_factory=factory,
            )
            is None
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, *FAILURES])
async def test_stop_all_counts_a_job_whose_role_cannot_be_read_as_not_authorized(
    db, people, failure
):
    """Ensemble's Stop All Jobs: bob may cancel alice's job through his editor
    role. When the role cannot be read the job is not cancelled and is counted
    as not authorized (it used to be skipped without a count)."""
    queue = _MockJobQueue({"j1": _job("j1", user_id=people["alice"], project_id=people["project"])})
    factory = db if failure is None else _broken(db, failure)
    counts = await _cancel_jobs(
        queue, ["j1"], user=_as(people, "bob"), is_server_mode=True, session_factory=factory
    )
    if failure is None:
        assert counts == (1, 0) and queue.cancel_calls == ["j1"]
    else:
        assert counts == (0, 1) and queue.cancel_calls == []
