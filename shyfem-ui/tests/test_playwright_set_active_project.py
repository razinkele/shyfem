"""conftest's set_active_project() and show_page() return only after the page
has drawn what they changed.

The page is shared by all Playwright tests, so the element a test waits for is
often on the page already, drawn for the previous test's project. A check that
it is "attached" passes at once, and the redraw that arrives later replaces it
under the test (#389). These tests hold the server's replies back in the page,
so every redraw is late, and read the Physics file picker straight after each
helper returns. Each test first shows that the hold bites: without the helper,
a read straight after the change still sees the previous project's picker.
"""

import time

import pytest

from tests.conftest import set_active_project, show_page

_HOLD_MS = 1500

# Keep the server's messages from the page for `ms`, then hand them over in
# order. What the page sends is not held.
_HOLD_JS = """(ms) => {
    const s = Shiny.shinyapp.$socket;
    const handle = s.onmessage;
    const held = [];
    s.onmessage = e => held.push(e);
    setTimeout(() => {
        s.onmessage = handle;
        for (const e of held) handle(e);
    }, ms);
}"""

_PICKER_FILES_JS = """() => {
    const s = document.querySelector('select#physics-str_path');
    return s ? [...s.options].map(o => o.value.split('/').pop()).filter(Boolean) : null;
}"""


def _project(work_dir, str_file):
    work_dir.mkdir()
    (work_dir / str_file).write_text("$title\n$end\n")
    return {
        "id": 1,
        "name": "p",
        "work_dir": str(work_dir),
        "description": None,
        "grids": [],
        "simulations": [{"name": "s", "str_file": str_file}],
        "files": [],
    }


def _hold(page):
    page.evaluate(_HOLD_JS, _HOLD_MS)
    return time.monotonic()


def _held_ms(start):
    return 1000 * (time.monotonic() - start)


@pytest.mark.e2e
class TestSetActiveProject:
    def test_set_active_project_returns_after_the_redraw(self, pw_page, tmp_path):
        show_page(pw_page, "Physics")
        set_active_project(pw_page, _project(tmp_path / "x", "x.str"))
        assert pw_page.evaluate(_PICKER_FILES_JS) == ["x.str"]

        # Control: the hook on its own returns before the redraw.
        _hold(pw_page)
        pw_page.evaluate(
            "(p) => { window.__test_set_active_project(p); }",
            _project(tmp_path / "y", "y.str"),
        )
        assert pw_page.evaluate(_PICKER_FILES_JS) == ["x.str"]
        pw_page.wait_for_function(
            "(f) => { const s = document.querySelector('select#physics-str_path');"
            " return !!s && [...s.options].some(o => o.value.endsWith(f)); }",
            arg="/y.str",
            timeout=_HOLD_MS + 15000,
        )

        start = _hold(pw_page)
        set_active_project(pw_page, _project(tmp_path / "z", "z.str"))
        assert _held_ms(start) >= _HOLD_MS - 50
        assert pw_page.evaluate(_PICKER_FILES_JS) == ["z.str"]

    def test_show_page_returns_after_a_hidden_page_is_redrawn(self, pw_page, tmp_path):
        show_page(pw_page, "Physics")
        set_active_project(pw_page, _project(tmp_path / "x", "x.str"))
        assert pw_page.evaluate(_PICKER_FILES_JS) == ["x.str"]

        # A hidden page is not redrawn: it shows what it drew last.
        show_page(pw_page, "Dashboard")
        set_active_project(pw_page, _project(tmp_path / "y", "y.str"))
        assert pw_page.evaluate(_PICKER_FILES_JS) == ["x.str"]

        # Control: a click on the menu item returns before the redraw.
        _hold(pw_page)
        pw_page.locator(".sf-nav-item[data-nav='Physics']").click(force=True)
        assert pw_page.evaluate(_PICKER_FILES_JS) == ["x.str"]
        pw_page.wait_for_function(
            "(f) => { const s = document.querySelector('select#physics-str_path');"
            " return !!s && [...s.options].some(o => o.value.endsWith(f)); }",
            arg="/y.str",
            timeout=_HOLD_MS + 15000,
        )

        show_page(pw_page, "Dashboard")
        set_active_project(pw_page, _project(tmp_path / "z", "z.str"))
        start = _hold(pw_page)
        show_page(pw_page, "Physics")
        assert _held_ms(start) >= _HOLD_MS - 50
        assert pw_page.evaluate(_PICKER_FILES_JS) == ["z.str"]

    def test_setting_no_project_when_there_is_none_returns(self, pw_page):
        # conftest's reset does this before every test: the server changes
        # nothing, and must still answer.
        set_active_project(pw_page, None)
        set_active_project(pw_page, None)
        start = _hold(pw_page)
        set_active_project(pw_page, None)
        assert _held_ms(start) >= _HOLD_MS - 50
