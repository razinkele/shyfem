"""E2E: a job's end reaches the Run page by push, with no refresh.

The local job queue publishes every status change and each session is woken
through Shiny 1.9's ``run_once_when_idle`` (``components/job_feed.py``). Until
this test nothing exercised that path through a real browser: the unit tests
stub the session, and no E2E submitted a job. (The cross-page toast lives in
``app._build_server``, which the E2E app does not use, so it is not checked
here; the Run page's own feed is.)

The job is built to end at once whatever the environment: ``shypre`` handed an
STR file is not a grid, and where no SHYFEM binary is built (CI) the tool is
missing; either way the job ends FAILED within seconds. No Refresh button is
clicked: only a pushed event can update the history table and raise the toast.

The active project is a real row of the app's database (the ``project``
fixture): a job carries the id of its project, and the job's row refers to
that row. With a made-up id every write of the job's row failed, and the
jobs of these tests lived in the queue's memory only (#420).

Named to sort after test_playwright_run_picker.py; it leaves the Run page open.
"""

import itertools
import time

import pytest
from playwright.sync_api import expect
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from shyfem_ui.models.project import Job, Project
from shyfem_ui.services.job_queue import JobStatus

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("live_server")]

# The ids of this file's projects, far above those the database hands out.
# The table has no AUTOINCREMENT: once the row with the largest id is removed,
# the next project gets that id again. The queue keeps this file's jobs in
# memory under their project's id, so an id of the database's own could later
# belong to another test's project.
_project_ids = itertools.count(420_000_001)


@pytest.fixture
def project(app_work_dir, tmp_path):
    """A project row in the live app's own database: ``(id, engine)``.

    The row and the rows of its jobs are removed afterwards, so the database
    is left as the next test expects it.
    """
    engine = create_engine(f"sqlite:///{app_work_dir.parent / 'test.db'}")
    pid = next(_project_ids)
    with Session(engine) as db:
        db.add(Project(id=pid, name=f"push_{tmp_path.name}", work_dir=str(tmp_path)))
        db.commit()
    yield pid, engine
    with Session(engine) as db:
        db.query(Job).filter_by(project_id=pid).delete()
        db.query(Project).filter_by(id=pid).delete()
        db.commit()
    engine.dispose()


def _set_project(pw_page, work_dir, pid: int) -> None:
    result = pw_page.evaluate(
        """([wd, pid]) => {
            if (typeof window.__test_set_active_project !== 'function') return 'no-hook';
            window.__test_set_active_project({
                id: pid, name: 'p', work_dir: wd, description: null,
                grids: [], simulations: [], files: [],
            });
            return 'set';
        }""",
        [str(work_dir), pid],
    )
    if result == "no-hook":
        pytest.skip("test_app.py does not expose __test_set_active_project")


def _ended_row(engine, name: str, pid: int, timeout: float = 15.0) -> JobStatus:
    """The status in the ended row of the project's job ``name``.

    Waits, with a limit that fails the test: the queue ends a job in memory
    before it writes the end to the row (#412), so a page fed from memory can
    show the end first.
    """
    deadline = time.monotonic() + timeout
    seen = "no row"
    while time.monotonic() < deadline:
        with Session(engine) as db:
            row = db.query(Job).filter_by(name=name, project_id=pid).one_or_none()
            if row is not None:
                if row.completed_at is not None:
                    return row.status
                seen = f"a row with status {row.status.value} and no end time"
        time.sleep(0.2)
    pytest.fail(f"job {name!r} of project {pid}: {seen} after {timeout} s")


def test_a_finished_job_reaches_the_history_without_refresh(pw_page, tmp_path, project):
    pid, engine = project
    (tmp_path / "push_probe.str").write_text(
        "$title\n  push probe\n  push_probe\n  nobasin\n$end\n"
    )
    _set_project(pw_page, tmp_path, pid)
    pw_page.locator(".sf-nav-item[data-nav='Run']").click(force=True)

    sel = pw_page.locator("select#run-input_file")
    expect(sel).to_be_attached(timeout=10000)
    expect(sel.locator("option", has_text="push_probe.str")).to_have_count(1, timeout=10000)
    sel.select_option(str(tmp_path / "push_probe.str"))
    pw_page.locator("select#run-tool_select").select_option("shypre")
    pw_page.locator("input#run-job_name").fill("push_probe_job")
    pw_page.locator("#run-submit_btn").click()

    # Open the Job History tab first: a hidden output is suspended by Shiny
    # (shown as "recalculating") and only recomputes once visible.
    pw_page.locator("a[role='tab']:has-text('Job History')").click()
    # Pushed: the history row appears without any Refresh click (the Run page
    # has no poll when the queue publishes events). 30 s covers a slow CI
    # runner; the push itself is sub-second once the tool exits.
    history = pw_page.locator("#run-job_history")
    expect(history).to_contain_text("push_probe_job", timeout=30000)
    expect(history).to_contain_text("failed", ignore_case=True)
    # The job went the queue's usual way: its row has the end (#420).
    assert _ended_row(engine, "push_probe_job", pid) == JobStatus.FAILED


def _submit_probe(pw_page, tmp_path, name: str) -> None:
    sel = pw_page.locator("select#run-input_file")
    expect(sel.locator("option", has_text="sort_probe.str")).to_have_count(1, timeout=10000)
    sel.select_option(str(tmp_path / "sort_probe.str"))
    pw_page.locator("select#run-tool_select").select_option("shypre")
    pw_page.locator("input#run-job_name").fill(name)
    pw_page.locator("#run-submit_btn").click()


def test_a_sorted_history_keeps_its_sort_when_a_job_finishes(pw_page, tmp_path, project):
    """Job History is a grid that renders once and takes later jobs through
    update_data. Re-rendering it on every job event would drop the user's sort
    each time a job finished. Default order is newest first, so after sorting
    by Name a newer "zulu" job must still land below the older "alpha" one."""
    (tmp_path / "sort_probe.str").write_text(
        "$title\n  sort probe\n  sort_probe\n  nobasin\n$end\n"
    )
    pid, engine = project
    _set_project(pw_page, tmp_path, pid)
    pw_page.locator(".sf-nav-item[data-nav='Run']").click(force=True)
    _submit_probe(pw_page, tmp_path, "alpha_sort_job")
    pw_page.locator("a[role='tab']:has-text('Job History')").click()
    grid = pw_page.locator("#run-job_history")
    expect(grid).to_contain_text("alpha_sort_job", timeout=30000)

    name_header = grid.locator("thead th", has_text="Name").first
    name_header.click()
    expect(name_header.locator("svg.sort-arrow")).to_have_count(1, timeout=5000)

    _submit_probe(pw_page, tmp_path, "zulu_sort_job")
    expect(grid).to_contain_text("zulu_sort_job", timeout=30000)
    # The sort survived the update ...
    expect(name_header.locator("svg.sort-arrow")).to_have_count(1)
    # ... and is applied to the new row: ascending Name, not newest first.
    names = [r.split("\t")[0] for r in grid.locator("tbody tr").all_inner_texts()]
    ours = [n for n in names if n.endswith("_sort_job")]
    assert ours == ["alpha_sort_job", "zulu_sort_job"], names
    for name in ("alpha_sort_job", "zulu_sort_job"):
        assert _ended_row(engine, name, pid) == JobStatus.FAILED
