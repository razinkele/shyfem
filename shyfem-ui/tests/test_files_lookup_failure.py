"""A failed database read in the Files page's Download and Delete is a
refusal, never an exception.

Download and Delete first look up the project that owns the clicked file, so
that ``editor_denied_reason`` judges the file's own project and not the
active one. That lookup had no error handling: when it failed ("database is
locked", a missing table) the exception left the effect, and Shiny closes the
session on an exception out of an effect. The two handlers now refuse with a
note and log the error; nothing is offered or deleted.

The lookup comes before any role logic, so while the database cannot be read
an administrator is refused as well (pinned below).
"""

import asyncio
import json
import logging

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tests.test_db_fk import _fresh_engine
from tests.test_editor_gate_read_failure import _user_row
from tests.test_forged_inputs import _watch
from tests.test_page_choice_checks import _config, _Page

FAILURES = ["no session", "no table", "other error"]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """alice owns a project with one file on disk; boss is an administrator."""
    base = _fresh_engine(tmp_path, monkeypatch)
    db = base.get_session_factory()
    work = tmp_path / "work"
    work.mkdir()
    (work / "grid.grd").write_text("1 1 0 0.0 0.0\n")
    ids = {n: _user_row(db, n, r) for n, r in (("alice", "user"), ("boss", "admin"))}
    with db() as s:
        s.execute(
            text("INSERT INTO projects (name, work_dir, owner_id) VALUES ('lagoon', :w, :o)"),
            {"w": str(work), "o": ids["alice"]},
        )
        ids["project"] = s.execute(text("SELECT id FROM projects")).scalar()
        s.execute(
            text(
                "INSERT INTO project_files (project_id, filename, rel_path, file_type, size_bytes) "
                "VALUES (:p, 'grid.grd', 'grid.grd', 'grid', 14)"
            ),
            {"p": ids["project"]},
        )
        s.commit()
        ids["file"] = s.execute(text("SELECT id FROM project_files")).scalar()
    return {"base": base, "db": db, "work": work, "ids": ids, "home": tmp_path}


def _refusing_factory():
    raise OperationalError("SELECT", {}, Exception("database is locked"))


def _failing_factory():
    raise RuntimeError("not a database error")


def _break(setup, monkeypatch, failure):
    """Make every later read fail. ``get_file_project_id`` reads only
    ``project_files``, so that is the table that goes."""
    if failure == "no table":
        with setup["db"]() as s:
            s.execute(text("ALTER TABLE project_files RENAME TO project_files_gone"))
            s.commit()
        return
    factory = _refusing_factory if failure == "no session" else _failing_factory
    monkeypatch.setattr(setup["base"], "_SessionLocal", factory)


async def _settle(page, rounds=20):
    from shiny import reactive

    send = getattr(page.session, "_output_flush", None) or page.session._flush
    for _ in range(rounds):
        await reactive.flush()
        await send()
        await asyncio.sleep(0.01)


async def _files_page(setup, monkeypatch, who="alice"):
    """The Files page, rendered while the database can be read, so the file's
    Download and Delete handlers are registered."""
    from shiny import reactive

    from shyfem_ui.pages import files

    ids, fid = setup["ids"], setup["ids"]["file"]
    role = "admin" if who == "boss" else "user"
    page = _Page("f", monkeypatch)
    errors = _watch(page, monkeypatch)
    page.start(
        files.files_server,
        [f"dl_{fid}", f"rm_{fid}", f"confirm_rm_{fid}"],
        {},
        _config(setup["home"]),
        visible=("files_content",),
        active_project=reactive.value(
            {"id": ids["project"], "name": "lagoon", "work_dir": str(setup["work"])}
        ),
        current_user=lambda: {"id": ids[who], "username": who, "role": role},
    )
    await _settle(page)
    assert f"f-dl_{fid}" in page.output_html("files_content"), "the file table did not render"
    return page, errors


def _offered(page):
    return [m for m in page.sent if "download_file" in json.dumps(m.get("custom", {}))]


async def _download(page, setup):
    await page.click(f"dl_{setup['ids']['file']}")


async def _delete(page, setup):
    fid = setup["ids"]["file"]
    await page.click(f"rm_{fid}")
    await page.click(f"confirm_rm_{fid}")


def _modal_removed(page):
    return any(m.get("modal", {}).get("type") == "remove" for m in page.sent)


@pytest.mark.asyncio
async def test_download_and_delete_work_while_the_database_can_be_read(setup, monkeypatch):
    """The cases below differ from these only in the failed read."""
    page, errors = await _files_page(setup, monkeypatch)
    await _download(page, setup)
    assert errors == [] and len(_offered(page)) == 1, (errors, page.notes)
    await _delete(page, setup)
    assert errors == [] and "Deleted: grid.grd" in page.notes, (errors, page.notes)
    assert not (setup["work"] / "grid.grd").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", FAILURES)
async def test_a_failed_lookup_in_download_is_a_refusal(setup, monkeypatch, failure, caplog):
    page, errors = await _files_page(setup, monkeypatch)
    _break(setup, monkeypatch, failure)
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.files"):
        await _download(page, setup)
    assert errors == [], f"an error reached Shiny and closed the session: {errors!r}"
    assert any("Could not check" in n for n in page.notes), page.notes
    assert _offered(page) == []
    logged = [r for r in caplog.records if r.name == "shyfem_ui.pages.files" and r.exc_info]
    assert logged, "the failed lookup is not logged with its traceback"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", FAILURES)
async def test_a_failed_lookup_in_delete_is_a_refusal(setup, monkeypatch, failure, caplog):
    page, errors = await _files_page(setup, monkeypatch)
    _break(setup, monkeypatch, failure)
    with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.files"):
        await _delete(page, setup)
    assert errors == [], f"an error reached Shiny and closed the session: {errors!r}"
    assert any("Could not check" in n for n in page.notes), page.notes
    assert not any(n.startswith("Deleted") for n in page.notes), page.notes
    assert (setup["work"] / "grid.grd").exists()
    assert _modal_removed(page), "the confirm dialog stays open"
    logged = [r for r in caplog.records if r.name == "shyfem_ui.pages.files" and r.exc_info]
    assert logged, "the failed lookup is not logged with its traceback"


@pytest.mark.asyncio
@pytest.mark.parametrize("action", [_download, _delete], ids=["download", "delete"])
async def test_an_administrator_is_refused_too_while_the_lookup_fails(setup, monkeypatch, action):
    """The file's project is unknown, so there is nothing to grant on."""
    page, errors = await _files_page(setup, monkeypatch, who="boss")
    _break(setup, monkeypatch, "no session")
    await action(page, setup)
    assert errors == [], errors
    assert any("Could not check" in n for n in page.notes), page.notes
    assert _offered(page) == [] and (setup["work"] / "grid.grd").exists()
