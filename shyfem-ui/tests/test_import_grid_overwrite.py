"""SEC-8: the dashboard's Import Grid copies the chosen grid into the target
project's ``GRID/`` folder. A different file of the same name there is kept,
not silently replaced, as Grid Prep and Partitioning already do (#350).

The real ``home_server`` runs on a mock Shiny session (the page harness of
``test_page_choice_checks``); only the editor check and the project lookup's
mode are pinned.
"""

import os
from pathlib import Path

import pytest

from tests.test_page_choice_checks import _Page

_OLD = "old mesh: the project's own GRID/mesh.grd\n"
_NEW = "new mesh: INPUT/mesh.grd\n"
_REFUSED = (
    "The project's GRID folder already has a different mesh.grd; it was kept. "
    "To replace it, upload your grid into GRID on the Files page of that project. "
    "To keep both, rename your file before uploading it."
)


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    # A temp SQLite DB per test (as test_project_context.py does).
    import shyfem_ui.config as cfg_mod
    import shyfem_ui.db.base as db_mod

    monkeypatch.setenv("SHYFEM_UI_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("SHYFEM_UI_SHYFEM_DIR", str(tmp_path))
    monkeypatch.setenv("SHYFEM_UI_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("SHYFEM_UI_DEPLOYMENT_MODE", "local")
    cfg_mod._config = None
    db_mod._engine = None
    db_mod._SessionLocal = None
    db_mod.init_db()
    yield
    db_mod._engine = None
    db_mod._SessionLocal = None
    cfg_mod._config = None


@pytest.fixture
def proj(tmp_path):
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Project

    work = tmp_path / "work" / "proj"
    (work / "INPUT").mkdir(parents=True)
    (work / "INPUT" / "mesh.grd").write_text(_NEW)
    with db_session() as db:
        p = Project(name="proj", work_dir=str(work))
        db.add(p)
        db.flush()
        pid = p.id
    return pid, work


def _grid_rows(pid):
    from shyfem_ui.db.base import db_session
    from shyfem_ui.models.project import Grid

    with db_session() as db:
        return sorted((g.name, g.grd_file) for g in db.query(Grid).filter_by(project_id=pid).all())


async def _import(tmp_path, monkeypatch, pid, pick: Path, name=""):
    from shiny import ui

    from shyfem_ui.config import Config
    from shyfem_ui.pages import home
    from shyfem_ui.services import access_control, project_context

    real_load = project_context.load_project_context
    monkeypatch.setattr(access_control, "editor_denied_reason", lambda *a, **k: None)
    monkeypatch.setattr(
        project_context,
        "load_project_context",
        lambda project_id, user=None: real_load(project_id, user=user, is_server_mode=False),
    )
    removed = []
    monkeypatch.setattr(ui, "modal_remove", lambda *a, **k: removed.append(True))
    page = _Page("home", monkeypatch)
    page.start(
        home.home_server,
        ["import_confirm_btn"],
        {
            "import_grd_path": str(pick),
            "import_project_id": str(pid),
            "import_grid_name": name,
        },
        Config(_env_file=None, work_dir=str(tmp_path / "work"), deployment_mode="local"),
    )
    await page.click("import_confirm_btn")
    return page, removed


@pytest.mark.asyncio
async def test_a_different_grid_of_that_name_is_kept(tmp_path, monkeypatch, proj):
    pid, work = proj
    (work / "GRID").mkdir()
    (work / "GRID" / "mesh.grd").write_text(_OLD)
    page, removed = await _import(tmp_path, monkeypatch, pid, work / "INPUT" / "mesh.grd")
    assert (work / "GRID" / "mesh.grd").read_text() == _OLD
    assert _grid_rows(pid) == []
    assert _REFUSED in page.notes, page.notes
    assert removed == []  # the modal stays open: the user can pick another file


@pytest.mark.asyncio
async def test_a_new_grid_is_copied_and_registered(tmp_path, monkeypatch, proj):
    pid, work = proj
    page, removed = await _import(tmp_path, monkeypatch, pid, work / "INPUT" / "mesh.grd")
    assert (work / "GRID" / "mesh.grd").read_text() == _NEW
    assert _grid_rows(pid) == [("mesh", "GRID/mesh.grd")]
    assert removed == [True]


@pytest.mark.asyncio
async def test_the_grid_already_in_grid_is_registered_in_place(tmp_path, monkeypatch, proj):
    pid, work = proj
    (work / "GRID").mkdir()
    (work / "GRID" / "mesh.grd").write_text(_OLD)
    before = (work / "GRID" / "mesh.grd").stat().st_mtime_ns
    page, removed = await _import(tmp_path, monkeypatch, pid, work / "GRID" / "mesh.grd", "m")
    assert (work / "GRID" / "mesh.grd").read_text() == _OLD
    assert (work / "GRID" / "mesh.grd").stat().st_mtime_ns == before
    assert _grid_rows(pid) == [("m", "GRID/mesh.grd")]
    assert removed == [True]


@pytest.mark.asyncio
async def test_an_identical_copy_is_registered_without_copying(tmp_path, monkeypatch, proj):
    pid, work = proj
    (work / "GRID").mkdir()
    (work / "GRID" / "mesh.grd").write_text(_NEW)
    # copy2 copies the source's mtime: a recopy would show as this old time.
    os.utime(work / "INPUT" / "mesh.grd", (1_000_000_000, 1_000_000_000))
    before = (work / "GRID" / "mesh.grd").stat().st_mtime_ns
    page, removed = await _import(tmp_path, monkeypatch, pid, work / "INPUT" / "mesh.grd")
    assert (work / "GRID" / "mesh.grd").stat().st_mtime_ns == before
    assert _grid_rows(pid) == [("mesh", "GRID/mesh.grd")]
    assert removed == [True]
