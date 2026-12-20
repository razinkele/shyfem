"""Uploads still land after moving their work off the event loop (F-05).

Runs against the real files_server and grid_prep_server: an upload on the
Files page is written into the project and recorded, and a GRD uploaded on
Grid Prep is parsed and reported.
"""

import shutil
import uuid
from pathlib import Path

import pytest
from playwright.sync_api import expect
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from shyfem_ui.models.project import Project, ProjectFile
from tests.conftest import set_active_project, show_page

_GRD = Path(__file__).resolve().parents[2] / "testcases/examples/mar_menor/GRID/MM_coarse.grd"


@pytest.fixture
def upload_project(app_work_dir):
    # A folder of its own for every test, removed afterwards: the tests
    # shared one, so a later test found the files of an earlier one. It
    # stays directly in app_work_dir: _upload_report finds the server log
    # from it.
    proj_dir = app_work_dir / f"upload_project_{uuid.uuid4().hex[:8]}"
    proj_dir.mkdir()
    engine = create_engine(f"sqlite:///{app_work_dir.parent / 'test.db'}")
    with Session(engine) as db:
        proj = Project(name="upload_project", work_dir=str(proj_dir))
        db.add(proj)
        db.commit()
        pid = proj.id
    yield pid, proj_dir, engine
    with Session(engine) as db:
        db.query(ProjectFile).filter_by(project_id=pid).delete()
        db.query(Project).filter_by(id=pid).delete()
        db.commit()
    engine.dispose()
    shutil.rmtree(proj_dir, ignore_errors=True)


def _assert_empty(proj_dir):
    """The project folder holds no file of an earlier test, so a file the
    test finds there is one it uploaded."""
    left = sorted(str(p.relative_to(proj_dir)) for p in proj_dir.rglob("*"))
    assert not left, f"the project folder is not empty at the start: {left}"


@pytest.mark.e2e
def test_files_page_upload_is_saved(pw_page, live_server, upload_project, tmp_path):
    pid, proj_dir, engine = upload_project
    _assert_empty(proj_dir)
    src = tmp_path / "forcing.dat"
    payload = b"0 1.5\n3600 1.7\n" * 20000
    src.write_bytes(payload)
    set_active_project(
        pw_page,
        {
            "id": pid,
            "name": "upload_project",
            "work_dir": str(proj_dir),
            "description": None,
            "grids": [],
            "simulations": [],
            "files": [],
        },
    )
    show_page(pw_page, "Files")
    pw_page.locator("#files-file_upload-file_input").set_input_files(str(src))

    expect(
        pw_page.locator(".shiny-notification").filter(has_text="Uploaded: forcing.dat")
    ).to_be_visible(timeout=15000)
    saved = list(proj_dir.rglob("forcing.dat"))
    assert len(saved) == 1 and saved[0].read_bytes() == payload
    with Session(engine) as db:
        assert db.query(ProjectFile).filter_by(project_id=pid, filename="forcing.dat").count() == 1


@pytest.mark.e2e
def test_grid_prep_upload_is_parsed(pw_page, live_server):
    if not _GRD.is_file():
        pytest.skip(f"sample grid missing: {_GRD}")
    show_page(pw_page, "Grid Prep")
    pw_page.locator("#grid_prep-grd_file-file_input").set_input_files(str(_GRD))
    # The log sits in the "Log" tab; a hidden output never re-renders.
    pw_page.locator("#sf-page-Grid-Prep a[role='tab']:has-text('Log')").click()
    expect(pw_page.locator("#grid_prep-command_log-log_content_all")).to_contain_text(
        "Loaded grid: MM_coarse.grd", timeout=15000
    )


def _upload_report(page, proj_dir, pid, engine) -> str:
    """Where the uploads went and what the page sent, for a failure message:
    CI keeps no server log or browser trace."""
    files = sorted(str(p.relative_to(proj_dir)) for p in proj_dir.rglob("*") if p.is_file())
    with Session(engine) as db:
        rows = [
            (f.filename, f.rel_path, f.file_type)
            for f in db.query(ProjectFile).filter_by(project_id=pid)
        ]
    events = page.evaluate("() => window.__upload_events || []")
    log = proj_dir.parent.parent / "server.log"
    tail = log.read_text(errors="replace").splitlines()[-80:] if log.is_file() else ["(none)"]
    return "\n".join(
        [
            f"files under the project: {files}",
            f"ProjectFile rows (filename, rel_path, file_type): {rows}",
            "page events (ms, what, value; 'sent' = Shiny.shinyapp.$inputValues):",
            *(f"  {e}" for e in events),
            "server.log tail:",
            *tail,
        ]
    )


@pytest.mark.e2e
def test_files_page_type_and_subdir_hold_across_uploads(
    pw_page, live_server, upload_project, tmp_path
):
    """F-10: the type and subdirectory inputs sat in the output each upload
    re-renders, so after the first upload they reset and the next file went
    to the project root with an auto-detected type."""
    pid, proj_dir, engine = upload_project
    _assert_empty(proj_dir)
    first, second = tmp_path / "wind_a.dat", tmp_path / "wind_b.dat"
    first.write_bytes(b"0 1.5\n")
    second.write_bytes(b"0 2.5\n")
    set_active_project(
        pw_page,
        {
            "id": pid,
            "name": "upload_project",
            "work_dir": str(proj_dir),
            "description": None,
            "grids": [],
            "simulations": [],
            "files": [],
        },
    )
    show_page(pw_page, "Files")
    expect(pw_page.locator("#files-upload_type")).to_be_attached(timeout=15000)
    pw_page.wait_for_function(
        "() => { const el = document.getElementById('files-upload_subdir');"
        " return el && el.selectize; }",
        timeout=15000,
    )
    # Record what the inputs fire and what the page has sent, for the report.
    pw_page.evaluate("""() => {
        window.__upload_events = [];
        jQuery(document).off('shiny:inputchanged.uploadreport');
        jQuery(document).on('shiny:inputchanged.uploadreport', (e) => {
            if (String(e.name).startsWith('files-upload'))
                window.__upload_events.push(
                    [Math.round(performance.now()), 'changed ' + e.name, e.value]);
        });
    }""")
    pw_page.locator("#files-upload_type").select_option("forcing")
    pw_page.evaluate("""() => {
        const s = document.getElementById('files-upload_subdir').selectize;
        s.addOption({value: 'meteo', label: 'meteo'});
        s.setValue('meteo');
    }""")
    pw_page.wait_for_timeout(500)

    for src in (first, second):
        pw_page.evaluate(
            """(name) => { const v = window.Shiny.shinyapp.$inputValues;
                window.__upload_events.push([Math.round(performance.now()), 'upload ' + name,
                    'sent type=' + JSON.stringify(v['files-upload_type'])
                    + ' subdir=' + JSON.stringify(v['files-upload_subdir'])]); }""",
            src.name,
        )
        pw_page.locator("#files-file_upload-file_input").set_input_files(str(src))
        expect(
            pw_page.locator(".shiny-notification").filter(has_text=f"Uploaded: {src.name}")
        ).to_be_visible(timeout=15000)
        # Let the post-upload re-render land before the next file.
        pw_page.wait_for_timeout(1500)

    # The new folder is listed and still picked for the next upload.
    assert pw_page.evaluate("""() => {
        const s = document.getElementById('files-upload_subdir').selectize;
        return [s.getValue(), Object.keys(s.options).includes('meteo')];
    }""") == ["meteo", True]
    assert pw_page.locator("#files-upload_type").input_value() == "forcing"
    pw_page.evaluate("() => jQuery(document).off('shiny:inputchanged.uploadreport')")
    misplaced = [
        src.name
        for src in (first, second)
        if not (proj_dir / "meteo" / src.name).is_file() or (proj_dir / src.name).exists()
    ]
    assert not misplaced, f"not (only) in meteo/: {misplaced}\n" + _upload_report(
        pw_page, proj_dir, pid, engine
    )
    with Session(engine) as db:
        rows = db.query(ProjectFile).filter_by(project_id=pid).all()
        assert sorted((r.filename, r.file_type) for r in rows) == [
            ("wind_a.dat", "forcing"),
            ("wind_b.dat", "forcing"),
        ]


@pytest.mark.e2e
def test_files_page_upload_failure_says_why(pw_page, live_server, upload_project, tmp_path):
    """F-09: a refused upload read only 'Failed to upload: x', whatever the reason."""
    pid, proj_dir, engine = upload_project
    _assert_empty(proj_dir)
    reserved = tmp_path / "0f8fad5b-d9cb-469f-a165-70867728950e.stdout"
    reserved.write_bytes(b"not a job log\n")
    set_active_project(
        pw_page,
        {
            "id": pid,
            "name": "upload_project",
            "work_dir": str(proj_dir),
            "description": None,
            "grids": [],
            "simulations": [],
            "files": [],
        },
    )
    show_page(pw_page, "Files")
    expect(pw_page.locator("#files-upload_type")).to_be_attached(timeout=15000)
    # Leave the type and folder as a fresh page has them (the test above sets both).
    pw_page.locator("#files-upload_type").select_option("")
    pw_page.evaluate("""() => {
        const el = document.getElementById('files-upload_subdir');
        if (el && el.selectize) el.selectize.setValue('');
    }""")
    pw_page.wait_for_timeout(500)
    pw_page.locator("#files-file_upload-file_input").set_input_files(str(reserved))

    expect(
        pw_page.locator(".shiny-notification").filter(has_text="Reserved filename")
    ).to_be_visible(timeout=15000)
    assert not list(proj_dir.rglob(reserved.name))
    with Session(engine) as db:
        assert db.query(ProjectFile).filter_by(project_id=pid).count() == 0
    show_page(pw_page, "Dashboard")
