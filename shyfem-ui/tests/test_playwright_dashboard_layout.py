"""A long project directory keeps the Dashboard's project actions usable.

A path has no spaces to wrap at, so it widened the projects table until the
Actions column (Load, Details, Export, Clone) ran under the Quick Start
card, which then took every click on those buttons.
"""

import pytest
from playwright.sync_api import expect
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from shyfem_ui.models.project import Project
from tests.conftest import wait_modal_shown

_NAME = "layout_project"


@pytest.fixture
def long_path_project(app_work_dir):
    proj_dir = app_work_dir / ("a_rather_long_project_folder_name_" * 3 + "end")
    proj_dir.mkdir(exist_ok=True)
    engine = create_engine(f"sqlite:///{app_work_dir.parent / 'test.db'}")
    with Session(engine) as db:
        proj = Project(name=_NAME, work_dir=str(proj_dir))
        db.add(proj)
        db.commit()
        pid = proj.id
    yield pid
    with Session(engine) as db:
        db.query(Project).filter_by(id=pid).delete()
        db.commit()
    engine.dispose()


def _right(page, selector: str, card: bool = False) -> float:
    return page.evaluate(
        """([sel, card]) => {
            const el = document.querySelector(sel);
            return (card ? el.closest('.card') : el).getBoundingClientRect().right;
        }""",
        [selector, card],
    )


@pytest.mark.e2e
def test_actions_stay_inside_the_projects_card(pw_page, live_server, long_path_project):
    pid = long_path_project
    pw_page.locator(".sf-nav-item[data-nav='Dashboard']").click(force=True)
    details = pw_page.locator(f"#home-details_{pid}")
    # The Dashboard re-reads the project list every IDENTITY_POLL_SECONDS.
    expect(details).to_be_visible(timeout=25000)

    card_right = _right(pw_page, "#home-projects_list", card=True)
    for action in ("load", "details", "export", "clone"):
        sel = f"#home-{action}_{pid}"
        assert _right(pw_page, sel) <= card_right + 1, f"{action} runs out of the card"

    # A real click (no force): nothing may sit on top of the button.
    details.click(timeout=5000)
    expect(pw_page.locator(".modal-dialog")).to_contain_text(f"Project: {_NAME}", timeout=15000)
    wait_modal_shown(pw_page)  # a Close during the show transition is ignored
    pw_page.locator(".modal-dialog button:has-text('Close')").click()
    # The backdrop goes only after the hide transition; the next test's forced
    # click must not land on it.
    expect(pw_page.locator(".modal-dialog")).to_have_count(0, timeout=5000)


@pytest.mark.e2e
def test_a_renamed_project_shows_the_current_name(pw_page, live_server, app_work_dir):
    """The Dashboard's per-id handlers are registered once per session, with
    the name the project had then. No id is given out twice (migration
    f088f3abfc03), but a record can change under its id: an action must use
    its current name."""
    engine = create_engine(f"sqlite:///{app_work_dir.parent / 'test.db'}")
    try:
        pw_page.locator(".sf-nav-item[data-nav='Dashboard']").click(force=True)
        d = app_work_dir / "rename_old"
        d.mkdir(exist_ok=True)
        with Session(engine) as db:
            p = Project(name="rename_old", work_dir=str(d))
            db.add(p)
            db.commit()
            pid = p.id
        expect(pw_page.locator(f"#home-clone_{pid}")).to_be_visible(timeout=25000)
        with Session(engine) as db:
            db.query(Project).filter_by(id=pid).update({"name": "rename_new"})
            db.commit()
        expect(pw_page.locator(f"#home-project_{pid}")).to_contain_text("rename_new", timeout=25000)
        pw_page.locator(f"#home-clone_{pid}").click()
        expect(
            pw_page.locator(".shiny-notification").filter(has_text="Cloned 'rename_new'")
        ).to_be_visible(timeout=15000)
    finally:
        with Session(engine) as db:
            for p in db.query(Project).filter(Project.name.like("rename_%")).all():
                db.delete(p)
            db.commit()
        engine.dispose()
