"""Sentinel for the file-picker path-traversal E2E tests (review H5).

The 7 ``test_playwright_*_picker.py`` suites check the pages' project-file
dropdowns. They open a project through conftest's ``set_active_project`` and
``show_page``, which call the debug hooks ``window.__test_set_active_project``
and ``window.__test_sync`` in ``_test_app.py`` and fail when one is missing.
(The suites used to probe for the hook and skip, so a rename would have
skipped them all while the suite stayed green.)

This sentinel runs in the DEFAULT suite (the picker suites are Playwright and
excluded via addopts), so a rename breaks the fast unit run too, not only the
browser suite. Mirrors test_pages_access_control's
``test_step2_handler_table_is_complete`` sentinel.
"""

import pathlib

_TESTS_DIR = pathlib.Path(__file__).parent
_TEST_APP = _TESTS_DIR / "_test_app.py"

# The hooks conftest's set_active_project / show_page call, as _test_app.py
# defines them (the names alone also appear in its comments).
_HOOKS = ("window.__test_set_active_project = function", "window.__test_sync = function")

# Keep this list in sync with the picker suites; each opens a project.
_PICKER_SUITES = [
    "test_playwright_run_picker.py",
    "test_playwright_ibm_picker.py",
    "test_playwright_postprocess_picker.py",
    "test_playwright_simulation_picker.py",
    "test_playwright_physics_picker.py",
    "test_playwright_grid_prep_picker.py",
    "test_playwright_partitioning_picker.py",
]


def test_test_app_exposes_active_project_hooks():
    """_test_app.py must define the hooks the picker traversal tests depend on."""
    src = _TEST_APP.read_text()
    for hook in _HOOKS:
        assert hook in src, (
            f"{_TEST_APP} no longer defines {hook!r}. conftest's "
            f"set_active_project / show_page call it, and every picker "
            f"suite opens its project through them. "
            f"Restore the hook or update conftest, this sentinel and the suites."
        )


def test_picker_suites_present():
    """Each picker suite that relies on the hook must still exist (so a deleted
    suite is noticed rather than silently reducing coverage)."""
    missing = [name for name in _PICKER_SUITES if not (_TESTS_DIR / name).exists()]
    assert not missing, f"picker traversal suites missing: {missing}"
