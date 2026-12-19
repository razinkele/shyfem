"""Playwright tests for the Physics page's project-file STR dropdown."""

import re

import pytest
from playwright.sync_api import expect

from tests.conftest import expect_option, set_active_project, show_page


@pytest.mark.e2e
class TestPhysicsStrDropdown:
    @pytest.fixture(autouse=True)
    def _reset_active_project(self, pw_page):
        set_active_project(pw_page, None)
        yield

    def test_prompts_to_open_project_and_has_no_free_text_box(self, pw_page, live_server):
        show_page(pw_page, "Physics")
        picker = pw_page.locator("#physics-str_path_picker")
        assert "Open a project" in picker.inner_text()
        # The old free-text path box and companion picker are gone.
        assert pw_page.locator("input#physics-str_path").count() == 0
        assert pw_page.locator("#physics-fp_str-file_select").count() == 0

    def test_lists_and_preselects_project_str_when_project_active(
        self, pw_page, live_server, tmp_path
    ):
        (tmp_path / "sim.str").write_text("$title\n$end\n")
        (tmp_path / "other.str").write_text("$title\n$end\n")
        set_active_project(
            pw_page,
            {
                "id": 1,
                "name": "p",
                "work_dir": str(tmp_path),
                "description": None,
                "grids": [],
                "simulations": [{"name": "s", "str_file": "sim.str"}],
                "files": [],
            },
        )
        show_page(pw_page, "Physics")
        select = pw_page.locator("select#physics-str_path")
        expect_option(select, "sim.str")
        expect_option(select, "other.str")
        # Parity with the old auto-fill: the first simulation's STR is preselected.
        expect(select).to_have_value(re.compile(r".*sim\.str$"))
