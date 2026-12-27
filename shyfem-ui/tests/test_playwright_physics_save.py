"""Playwright: a Physics-page save writes only what the user changed.

Unit tests feed the save loop hand-built input values; these drive the real
renders, so they also catch a render that shows something other than the
file's value (S-01) and inputs left over from a panel rendered earlier.
"""

import re
import time

import pytest
from playwright.sync_api import expect

from shyfem_ui.pages.physics import _IMETOUT_FIELDS, PHYSICS_PANELS, _imetout_encode
from tests.conftest import set_active_project, show_page, wait_modal_shown

# The render stamp of every panel the browser has bound, or null for a panel
# whose stamp input is not bound yet (a panel that failed to render has no
# stamp and is left out). Bound = its value is queued for the server, and
# the next event the page sends carries it.
_STAMPS_JS = """() => [...document.querySelectorAll("[id^='physics-panel_']")]
    .filter(o => !o.querySelector('.physics-panel-failed'))
    .map(o => {
        const s = o.querySelector("input[id^='physics-render_stamp_']");
        return s && s.classList.contains('shiny-bound-input') ? s.value : null;
    })"""

# What the page shows about a save: [key, text] of each notification and of
# an open dialog. The key is the notification's element id (a second one
# with the same text is a new one) or "dialog: " and the text.
_SHOWN_JS = """() => {
    const text = n => n.innerText.trim().replace(/\\s+/g, ' ').slice(0, 300);
    const notes = [...document.querySelectorAll('.shiny-notification')].map(n =>
        [n.id, text(n.querySelector('.shiny-notification-content') || n)]);
    const dialogs = [...document.querySelectorAll('.modal.show')].map(n => {
        const t = [...n.querySelectorAll('.modal-title, .modal-body')].map(text).join(': ');
        return ['dialog: ' + t, t];
    });
    return [...notes, ...dialogs].filter(([key, t]) => t);
}"""

# For the message of a save that did not write: whether the page is busy or
# has lost the server, the Save button, the file the select names, each
# panel's stamp, and the bound inputs of the open panels.
_STATE_JS = """() => ({
    busy: document.documentElement.classList.contains('shiny-busy'),
    disconnected: !!document.querySelector('#shiny-disconnected-overlay'),
    save_disabled: (document.querySelector('#physics-save_btn') || {}).disabled,
    file: (document.querySelector('select#physics-str_path') || {}).value,
    stamps: [...document.querySelectorAll("[id^='physics-panel_']")].map(o => {
        const s = o.querySelector("input[id^='physics-render_stamp_']");
        return o.id.replace('physics-panel_', '') + '=' + (s ? s.value : 'none')
            + (s && s.classList.contains('shiny-bound-input') ? '' : ' (not bound)');
    }),
    inputs: Object.fromEntries([...document.querySelectorAll(
            '#physics-physics_accordion .accordion-collapse.show .shiny-bound-input')]
        .filter(e => e.id && !e.id.startsWith('physics-render_stamp_'))
        .map(e => [e.id.replace('physics-', ''), e.type === 'checkbox' ? e.checked : e.value])),
})"""

_A = """$title
        save test
        sim_a
        grid
$end
$para
        itanf = 0       itend = 3600    idt = 60
        ilin = 0
        aapar = 0.
        iclin = 1.
        idtcon = 600
$end
$sedtr
        sedgrs = 0.1 0.2 0.3
$end
"""

_B = _A.replace("sim_a", "sim_b").replace("ilin = 0", "ilin = 1")
# vismol with a Fortran d exponent: the Turbulence panel cannot render it
_D = _A.replace("sim_a", "sim_d").replace("ilin = 0", "ilin = 0\n        vismol = 1.d-6")
# idtsyn as an interval string, as in mm_hyd_22a.str and venlag.str
_C = _A.replace("sim_a", "sim_c").replace("ilin = 0", "ilin = 1\n        idtsyn = '1h'")
# beachrate as one value, and per area code (shown as a note, not an input)
_SCALAR = _A.replace("sim_a", "sim_s").replace(
    "ilin = 0", "ilin = 0\n        ibeach = 3\n        beachrate = 0.3"
)
# assimilation needs a baroclinic run; $name carries a remapped input (name_wind)
_E = (
    _A.replace("sim_a", "sim_e").replace("ilin = 0", "ilin = 0\n        ibarcl = 3")
    + "$name\n        wind = 'w.dat'\n$end\n"
)
_ARRAY = _A.replace("sim_a", "sim_arr").replace(
    "ilin = 0", "ilin = 0\n        ibeach = 3\n        beachrate = 0.3, 0.25, 0.1"
)
# the core reads iwave and dtwave only in $waves (dtwave as a time string too)
_W = _A.replace("sim_a", "sim_w") + "$waves\n        iwave = 1\n        dtwave = '5m'\n$end\n"


@pytest.mark.e2e
class TestPhysicsSave:
    @pytest.fixture
    def project(self, pw_page, live_server, app_work_dir):
        wd = app_work_dir / "physics_save"
        wd.mkdir(exist_ok=True)
        (wd / "a.str").write_text(_A)
        (wd / "b.str").write_text(_B)
        (wd / "c.str").write_text(_C)
        (wd / "d.str").write_text(_D)
        (wd / "scalar.str").write_text(_SCALAR)
        (wd / "array.str").write_text(_ARRAY)
        (wd / "e.str").write_text(_E)
        (wd / "w.str").write_text(_W)
        set_active_project(
            pw_page,
            {
                "id": 1,
                "name": "p",
                "work_dir": str(wd),
                "description": None,
                "grids": [],
                "simulations": [{"name": "s", "str_file": "a.str"}],
                "files": [],
            },
        )
        # Both helpers wait until the page has drawn the picker for this
        # project. The previous test's picker lists the same files, but a
        # file picked in it is undone when the new one arrives: that one
        # preselects a.str and sends it, after a Load of another file, so
        # Save asks about a.str (#389).
        show_page(pw_page, "Physics")
        select = pw_page.locator("select#physics-str_path")
        assert select.input_value() == str(wd / "a.str")
        yield wd
        set_active_project(pw_page, None)

    def _stamps(self, page):
        """The current stamps, once every panel has one bound (never an empty list)."""
        page.wait_for_function(
            f"() => {{ const v = ({_STAMPS_JS})(); return v.length > 0 && !v.includes(null); }}",
            timeout=15000,
        )
        return page.evaluate(_STAMPS_JS)

    def _wait_rendered(self, page, before, timeout=15000):
        """Wait until every panel has bound a render newer than *before* (each
        render has its own stamp; the Load notice comes before the panels)."""
        page.wait_for_function(
            f"""(before) => {{
                const v = ({_STAMPS_JS})();
                return v.length > 0 && v.every(x => x !== null && !before.includes(x));
            }}""",
            arg=before,
            timeout=timeout,
        )

    def _load(self, page, wd, name):
        before = self._stamps(page)
        page.locator("select#physics-str_path").select_option(str(wd / name))
        page.locator("#physics-load_btn").click()
        page.get_by_text(f"Loaded {name}").first.wait_for(timeout=5000)
        self._wait_rendered(page, before)

    def _set_open(self, page, label, want_open):
        """Open or collapse a panel; the shared page keeps earlier tests' state."""
        button = page.locator("#physics-physics_accordion .accordion-button").filter(
            has_text=re.compile(rf"^\s*{re.escape(label)}\s*$")
        )
        if (button.get_attribute("aria-expanded") == "true") != want_open:
            button.click()
            page.wait_for_timeout(600)

    def _save(self, page, wd, name):
        """Click Save; True once the file was written and the panels show the saved state.

        A save that has not written after 10 s fails the test here, with what
        the page showed meanwhile (#389): the notifications and dialogs
        (collected during the wait: a notification is gone after 6 to 8 s),
        the console and page errors, whether the page is busy or has lost
        the server, the file select, the stamps, the inputs of the open
        panels, whether the file is written in the 20 s after (a slow save,
        not a refused one) and the end of the server log.
        """
        before = (wd / name).stat().st_mtime_ns
        stamps = self._stamps(page)
        on_page = page.evaluate(_SHOWN_JS)
        old = {key for key, _ in on_page}
        shown: dict[str, str] = {}
        errors: list[str] = []

        def on_console(msg):
            if msg.type in ("error", "warning"):
                errors.append(f"console {msg.type}: {msg.text[:300]}")

        def on_page_error(exc):
            errors.append(f"page error: {str(exc)[:300]}")

        page.on("console", on_console)
        page.on("pageerror", on_page_error)
        try:
            page.locator("#physics-save_btn").click()
            clicked = time.monotonic()
            for _ in range(100):  # up to 10 s
                if (wd / name).stat().st_mtime_ns != before:
                    break
                for key, text in page.evaluate(_SHOWN_JS):
                    if key not in old:
                        shown.setdefault(key, text)
                page.wait_for_timeout(100)
            else:
                state = page.evaluate(_STATE_JS)
                late = "still not written 20 s later"
                for _ in range(200):
                    if (wd / name).stat().st_mtime_ns != before:
                        late = f"written {time.monotonic() - clicked:.1f} s after the click"
                        break
                    page.wait_for_timeout(100)
                log = wd.parent.parent / "server.log"
                tail = (
                    log.read_text(errors="replace")[-1500:] if log.exists() else "(no server.log)"
                )
                pytest.fail(
                    f"save did not write {name} within 10 s ({late}).\n"
                    f"shown after the click: {list(shown.values())}\n"
                    f"on the page before the click: {[text for _, text in on_page]}\n"
                    f"console and page errors after the click: {errors}\n"
                    f"page at 10 s: {state}\n"
                    f"end of the server log:\n{tail}"
                )
        finally:
            page.remove_listener("console", on_console)
            page.remove_listener("pageerror", on_page_error)
        # A save sets a new file state, so the panels render again; the next
        # action must not land before they have.
        self._wait_rendered(page, stamps)
        return True

    def test_every_panel_opened_and_no_edit_leaves_the_file_unchanged(self, pw_page, project):
        self._load(pw_page, project, "a.str")
        for panel in PHYSICS_PANELS.values():
            self._set_open(pw_page, panel["label"], True)
        assert pw_page.locator("select#physics-ilin").input_value() == "0"
        assert self._save(pw_page, project, "a.str"), "save did not write"
        assert (project / "a.str").read_text() == _A

    def test_the_wave_panel_reads_and_writes_the_waves_section(self, pw_page, project):
        """iwave and dtwave live in $waves; the panel used to file them in $para,
        where the core stops on them ("wrong section")."""
        self._load(pw_page, project, "w.str")
        expect(pw_page.locator("#physics-module_badges")).to_contain_text("Waves")
        self._set_open(pw_page, "Wave Coupling", True)
        expect(pw_page.locator("select#physics-iwave")).to_have_value("1")
        expect(pw_page.locator("#physics-dtwave")).to_have_value("5m")
        assert self._save(pw_page, project, "w.str"), "untouched save did not write"
        assert (project / "w.str").read_text() == _W
        pw_page.locator("select#physics-iwave").select_option("2")
        pw_page.wait_for_timeout(500)
        assert self._save(pw_page, project, "w.str"), "save did not write"
        assert (project / "w.str").read_text() == _W.replace("iwave = 1", "iwave = 2")

    def test_a_panel_rendered_for_another_file_does_not_leak_into_the_next(self, pw_page, project):
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Hydrodynamics", True)  # renders ilin = 0
        self._set_open(pw_page, "Hydrodynamics", False)  # rendered for a.str, now hidden
        self._load(pw_page, project, "b.str")
        assert self._save(pw_page, project, "b.str"), "save did not write"
        assert "ilin = 1\n" in (project / "b.str").read_text()

    def test_a_second_save_keeps_an_edit_to_a_param_shown_twice(self, pw_page, project):
        """idtcon is in two panels; after a save the hidden copy must follow the file."""
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Temperature & Salinity", True)
        self._set_open(pw_page, "Output & Restart", True)
        self._set_open(pw_page, "Output & Restart", False)  # its copy is now hidden
        pw_page.locator("#physics-idtcon").fill("1200")
        pw_page.locator("#physics-idtcon").blur()
        pw_page.wait_for_timeout(500)
        assert self._save(pw_page, project, "a.str"), "first save did not write"
        assert "idtcon = 1200\n" in (project / "a.str").read_text()
        assert self._save(pw_page, project, "a.str"), "second save did not write"
        assert "idtcon = 1200\n" in (project / "a.str").read_text()

    def test_a_file_with_interval_strings_takes_no_values_from_the_previous_one(
        self, pw_page, project
    ):
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Hydrodynamics", True)
        self._load(pw_page, project, "c.str")
        assert self._save(pw_page, project, "c.str"), "save did not write"
        assert (project / "c.str").read_text() == _C

    def test_a_save_sent_before_the_panels_show_the_loaded_file_writes_nothing(
        self, pw_page, project
    ):
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Hydrodynamics", True)
        before = (project / "c.str").stat().st_mtime_ns
        stamps = self._stamps(pw_page)
        pw_page.locator("select#physics-str_path").select_option(str(project / "c.str"))
        # Load and Save in one browser task: the Save reaches the server
        # before the browser can have bound the panels rendered for c.str,
        # so the server still holds a.str's input values (ilin = 0).
        pw_page.evaluate("""() => {
                document.querySelector('#physics-load_btn').click();
                document.querySelector('#physics-save_btn').click();
            }""")
        expect(pw_page.get_by_text("panels are still updating").first).to_be_visible(timeout=10000)
        self._wait_rendered(pw_page, stamps)
        assert (project / "c.str").stat().st_mtime_ns == before, "the early save wrote"
        assert (project / "c.str").read_text() == _C
        # Once the panels show c.str, the save writes it unchanged.
        assert self._save(pw_page, project, "c.str"), "save did not write"
        assert (project / "c.str").read_text() == _C

    def test_a_preview_sent_before_the_panels_show_the_loaded_file_is_refused(
        self, pw_page, project
    ):
        self._load(pw_page, project, "a.str")
        stamps = self._stamps(pw_page)
        pw_page.locator("select#physics-str_path").select_option(str(project / "c.str"))
        pw_page.evaluate("""() => {
                document.querySelector('#physics-load_btn').click();
                document.querySelector('#physics-preview_btn').click();
            }""")
        expect(pw_page.get_by_text("panels are still updating").first).to_be_visible(timeout=10000)
        self._wait_rendered(pw_page, stamps)
        assert pw_page.locator(".modal.show").count() == 0, "the early preview opened"
        pw_page.locator("#physics-preview_btn").click()
        expect(pw_page.locator(".modal.show pre")).to_contain_text("idtsyn = '1h'", timeout=10000)
        wait_modal_shown(pw_page)
        pw_page.locator(".modal.show").get_by_role("button", name="Close").click()
        expect(pw_page.locator(".modal-dialog")).to_have_count(0, timeout=5000)

    def test_a_field_the_loaded_file_shows_as_a_note_keeps_its_value(self, pw_page, project):
        # The scalar beachrate input drawn for scalar.str is gone for
        # array.str (a per-area note instead), but Shiny keeps its value on
        # the server; a save wrote it over the array (live before #208).
        self._load(pw_page, project, "scalar.str")
        expect(pw_page.locator("#physics-beachrate")).to_have_count(1)
        self._load(pw_page, project, "array.str")
        expect(pw_page.locator("#physics-beachrate")).to_have_count(0)
        assert self._save(pw_page, project, "array.str"), "save did not write"
        assert (project / "array.str").read_text() == _ARRAY

    def test_typing_while_a_panel_is_redrawn_saves_what_the_panel_shows(self, pw_page, project):
        # A keystroke waits 250 ms before Shiny sends it. Typed into itend
        # just after Save, it used to be sent after the redrawn panel's
        # values: the panel showed 3600 and the next save wrote 36007.
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Simulation Timing", True)
        stamps = self._stamps(pw_page)
        pw_page.evaluate("""() => {
                document.querySelector('#physics-save_btn').click();
                const el = document.querySelector('#physics-itend');
                el.focus();
                el.value = el.value + '7';
                el.dispatchEvent(new Event('input', {bubbles: true}));
            }""")
        self._wait_rendered(pw_page, stamps)
        pw_page.wait_for_timeout(600)  # past the 250 ms debounce
        shown = pw_page.locator("#physics-itend").input_value()
        assert self._save(pw_page, project, "a.str"), "save did not write"
        written = re.search(r"itend = (\S+)", (project / "a.str").read_text())
        assert written and written.group(1) == shown, (shown, written and written.group(1))

    def test_a_key_in_a_field_left_before_a_load_does_not_resend_its_old_value(
        self, pw_page, project
    ):
        # An arrow key starts the 250 ms send without changing the value,
        # and leaving the field fires no "change" then. Load inside that
        # wait used to let the old value (idtsyn 0, a.str has none) arrive
        # after c.str's redrawn panel ('1h'), so the next save wrote 0.
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Simulation Timing", True)
        stamps = self._stamps(pw_page)
        pw_page.locator("select#physics-str_path").select_option(str(project / "c.str"))
        pw_page.evaluate("""() => {
                const el = document.querySelector('#physics-idtsyn');
                el.focus();
                el.dispatchEvent(new KeyboardEvent('keyup', {key: 'ArrowLeft', bubbles: true}));
                el.blur();
                document.querySelector('#physics-load_btn').click();
            }""")
        self._wait_rendered(pw_page, stamps)
        pw_page.wait_for_timeout(600)  # past the 250 ms debounce
        assert pw_page.locator("#physics-idtsyn").input_value() == "1h"
        assert self._save(pw_page, project, "c.str"), "save did not write"
        assert (project / "c.str").read_text() == _C

    def test_an_edit_of_each_kind_of_field_is_saved(self, pw_page, project):
        # The save reads only the ids the current renders drew; one edit of
        # each widget kind proves none of them is filtered out.
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Hydrodynamics", True)
        self._set_open(pw_page, "Simulation Timing", True)
        self._set_open(pw_page, "Heat Flux", True)
        pw_page.locator("select#physics-ilin").select_option("1")  # select
        pw_page.locator("#physics-itend").fill("7200")  # text
        pw_page.locator("#physics-itend").blur()
        pw_page.locator("#physics-idt").fill("30")  # numeric
        pw_page.locator("#physics-idt").blur()
        pw_page.locator("#physics-imetout_wind").check()  # checkbox
        pw_page.wait_for_timeout(500)
        assert self._save(pw_page, project, "a.str"), "save did not write"
        text = (project / "a.str").read_text()
        flags = {f: f == "wind" for f in _IMETOUT_FIELDS}
        for want in ("ilin = 1", "itend = 7200", "idt = 30", f"imetout = {_imetout_encode(flags)}"):
            assert re.search(rf"\b{re.escape(want)}\b", text), (want, text)

    def test_an_edit_of_each_remapped_selectize_and_assimilation_field_is_saved(
        self, pw_page, project
    ):
        # The ids the save reads come from the rendered HTML; one edit each
        # of a remapped id (name_wind, idtcon_out), a selectize and the
        # assimilation fields proves none of them is filtered out.
        self._load(pw_page, project, "e.str")
        for label in ("Input Files", "Output & Restart", "Data Assimilation"):
            self._set_open(pw_page, label, True)
        pw_page.locator("#physics-name_wind").fill("neww.dat")
        pw_page.locator("#physics-name_wind").blur()
        pw_page.locator("#physics-idtcon_out").fill("900")
        pw_page.locator("#physics-idtcon_out").blur()
        pw_page.locator("#physics-assim_t_on").check()
        pw_page.evaluate("""() => {
                for (const [id, v] of [['assim_t_fileobs', 'obs.dat'],
                                       ['assim_t_filecoords', 'coords.dat']]) {
                    const s = document.querySelector('#physics-' + id).selectize;
                    s.addOption({value: v, text: v});
                    s.setValue(v);
                }
            }""")
        for field, value in (("nobs", "2"), ("sigobs", "0.5"), ("sigback", "0.5")):
            pw_page.locator(f"#physics-assim_t_{field}").fill(value)
            pw_page.locator(f"#physics-assim_t_{field}").blur()
        pw_page.wait_for_timeout(500)
        assert self._save(pw_page, project, "e.str"), "save did not write"
        text = (project / "e.str").read_text()
        assert "wind = 'neww.dat'" in text
        assert re.search(r"\bidtcon = 900\b", text)
        assert "$assimil1" in text
        for want in (
            "nobs = 2",
            "sigobs = 0.5",
            "sigback = 0.5",
            "fileobs = 'obs.dat'",
            "filecoords = 'coords.dat'",
        ):
            assert want in text, (want, text)

    def test_saving_into_a_file_other_than_the_loaded_one_asks_first(self, pw_page, project):
        # Load a.str, pick c.str (as if to load it) and press Save: c.str
        # used to be replaced by a.str's settings without a word.
        self._load(pw_page, project, "a.str")
        before = (project / "c.str").stat().st_mtime_ns
        pw_page.locator("select#physics-str_path").select_option(str(project / "c.str"))
        pw_page.locator("#physics-save_btn").click()
        dialog = pw_page.locator(".modal.show")
        expect(dialog).to_contain_text(
            "The panels show the settings of a.str. Save them into c.str, replacing it?"
        )
        wait_modal_shown(pw_page)
        dialog.get_by_role("button", name="Cancel").click()
        expect(pw_page.locator(".modal-dialog")).to_have_count(0, timeout=5000)
        assert (project / "c.str").stat().st_mtime_ns == before, "Cancel wrote"

        stamps = self._stamps(pw_page)
        pw_page.locator("#physics-save_btn").click()
        wait_modal_shown(pw_page)
        pw_page.locator("#physics-save_other_confirm").click()
        expect(pw_page.locator(".modal-dialog")).to_have_count(0, timeout=5000)
        for _ in range(100):  # up to 10 s
            if (project / "c.str").stat().st_mtime_ns != before:
                break
            pw_page.wait_for_timeout(100)
        self._wait_rendered(pw_page, stamps)
        assert (project / "c.str").read_text() == _A, "the yes did not write a.str's settings"

        # c.str is now the file the panels show: Save writes it without asking.
        assert self._save(pw_page, project, "c.str"), "save did not write"
        assert pw_page.locator(".modal.show").count() == 0

    def test_a_confirmed_target_that_changes_before_the_yes_is_not_written(self, pw_page, project):
        # c.str becomes a symlink to b.str while the dialog is open: the yes
        # was for c.str, so nothing may be written (b.str least of all).
        self._load(pw_page, project, "a.str")
        pw_page.locator("select#physics-str_path").select_option(str(project / "c.str"))
        pw_page.locator("#physics-save_btn").click()
        wait_modal_shown(pw_page)
        (project / "c.str").unlink()
        (project / "c.str").symlink_to(project / "b.str")
        try:
            pw_page.locator("#physics-save_other_confirm").click()
            expect(pw_page.get_by_text("now points to another file").first).to_be_visible(
                timeout=10000
            )
            assert (project / "b.str").read_text() == _B, "the write followed the new symlink"
            assert (project / "c.str").is_symlink()
        finally:
            # The fixture writes through a left-over link (into b.str), and
            # later tests load c.str by name.
            (project / "c.str").unlink()
            (project / "c.str").write_text(_C)
            (project / "b.str").write_text(_B)

    def test_every_panel_renders_its_inputs(self, pw_page, project):
        for name in ("a.str", "c.str"):
            self._load(pw_page, project, name)
            for panel_id in PHYSICS_PANELS:
                out = pw_page.locator(f"#physics-panel_{panel_id}")
                assert out.locator(".shiny-output-error").count() == 0, (name, panel_id)
                # The hidden render stamp does not count as a rendered input.
                fields = out.locator("input:not([id^='physics-render_stamp_']), select")
                assert fields.count() > 0, (name, panel_id)

    def test_a_panel_that_cannot_render_saves_none_of_its_stale_inputs(self, pw_page, project):
        self._load(pw_page, project, "a.str")
        self._set_open(pw_page, "Turbulence & Mixing", True)
        self._load(pw_page, project, "d.str")
        assert (
            "cannot show the loaded file"
            in pw_page.locator("#physics-panel_turbulence").inner_text()
        )
        assert self._save(pw_page, project, "d.str"), "save did not write"
        assert (project / "d.str").read_text() == _D
