"""Playwright tests for the partitioning project-file dropdowns."""

import re

import pytest
from playwright.sync_api import expect

from tests.conftest import expect_option, set_active_project, show_page


@pytest.mark.e2e
class TestPartitioningDropdownsNoProject:
    @pytest.fixture(autouse=True)
    def _reset_active_project(self, pw_page):
        set_active_project(pw_page, None)
        yield

    def test_prompts_to_open_project_and_no_free_text_boxes(self, pw_page, live_server):
        show_page(pw_page, "Partitioning")
        grd = pw_page.locator("#partitioning-grd_path_picker")
        expect(grd).to_contain_text("Open a project", timeout=15000)
        expect(pw_page.locator("#partitioning-output_dir_picker")).to_contain_text(
            "Open a project", timeout=15000
        )
        # The old free-text path boxes are gone.
        assert pw_page.locator("#partitioning-bas_path_picker").count() == 0
        assert pw_page.locator("input#partitioning-grd_path").count() == 0
        assert pw_page.locator("input#partitioning-output_dir").count() == 0

    def test_lists_project_grd_when_project_active(self, pw_page, live_server, tmp_path):
        (tmp_path / "mesh.bas").write_text("x")
        (tmp_path / "mesh.grd").write_text("x")
        set_active_project(
            pw_page,
            {
                "id": 1,
                "name": "p",
                "work_dir": str(tmp_path),
                "description": None,
                "grids": [],
                "simulations": [],
                "files": [],
            },
        )
        show_page(pw_page, "Partitioning")
        grd = pw_page.locator("select#partitioning-grd_path")
        expect_option(grd, "mesh.grd")
        out = pw_page.locator("select#partitioning-output_dir")
        expect_option(out, "same directory")
        expect_option(out, re.compile(r"^p/$"))
        expect(out).to_have_value("")
