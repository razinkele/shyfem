"""Pure-helper tests for components.str_editor.

Covers:
- filter_sections: search-text filtering of STR sections
- validate_str_content: STR-text validation (structural, timing, boundary)
- generate_section_template: skeleton emission for a named section

The Shiny server function ``str_editor_server`` is NOT tested here — it
requires a reactive session and is exercised via Playwright.

Actual signatures confirmed from source:
    filter_sections(search_term: str, parsed: StrFile | None)
        -> dict[str, list[str]] | None
    validate_str_content(content: str, check_files: bool = False,
        working_dir: Path | None = None) -> list[str]
    generate_section_template(section_name: str) -> str
"""

import pytest

from shyfem_ui.components.str_editor import (
    filter_sections,
    generate_section_template,
    validate_str_content,
)
from shyfem_ui.services.parser_str import StrParser

# ---------------------------------------------------------------------------
# Shared fixtures / helpers
# ---------------------------------------------------------------------------

MINIMAL_VALID_STR = """\
$title
    Test simulation
    test_run
$end
$para
    itanf = '2020-01-01'
    itend = '2020-01-02'
    idt = 300
$end
"""


def _errors(results: list[str]) -> list[str]:
    return [r for r in results if not r.startswith("Warning")]


def _warnings(results: list[str]) -> list[str]:
    return [r for r in results if r.startswith("Warning")]


@pytest.fixture
def parsed_str():
    """A parsed STR with $para and $name sections."""
    return StrParser.parse("""\
$para
    itanf = '2020-01-01'
    itend = '2020-01-02'
    idt = 300
    idtout = 3600
    czdef = 2.5e-3
$end
$name
    wind = 'INPUT/wind.txt'
$end
""")


# ===========================================================================
# TestFilterSections
# ===========================================================================


class TestFilterSections:
    """Tests for the section search-filter helper."""

    def test_returns_none_when_query_empty(self, parsed_str):
        """Blank search_term means 'show all' — returns None, not {}."""
        assert filter_sections("", parsed_str) is None

    def test_returns_none_when_query_whitespace_only(self, parsed_str):
        """Whitespace-only search is treated the same as empty."""
        assert filter_sections("   ", parsed_str) is None

    def test_returns_empty_dict_when_parsed_is_none(self):
        """Non-blank search with parsed=None returns {} (no sections to search)."""
        result = filter_sections("idt", None)
        assert result == {}

    def test_substring_match_on_param_name(self, parsed_str):
        """Substring match on a parameter name returns that param."""
        result = filter_sections("idt", parsed_str)
        assert result is not None
        assert "para" in result
        assert "idt" in result["para"]

    def test_case_insensitive_match(self, parsed_str):
        """Match is case-insensitive."""
        result_lower = filter_sections("idt", parsed_str)
        result_upper = filter_sections("IDT", parsed_str)
        assert result_lower == result_upper

    def test_no_match_returns_empty_dict(self, parsed_str):
        """Search term with no matches returns {} (not None)."""
        result = filter_sections("xyznoexist_abc", parsed_str)
        assert result == {}

    def test_returns_dict_of_string_lists(self, parsed_str):
        """Return type is dict[str, list[str]] when there are matches."""
        result = filter_sections("idt", parsed_str)
        assert result is not None
        for section, params in result.items():
            assert isinstance(section, str)
            assert isinstance(params, list)
            assert all(isinstance(p, str) for p in params)

    def test_sections_without_matches_omitted(self, parsed_str):
        """Sections with no matching params do not appear in the result."""
        # 'wind' matches the name section but not para
        result = filter_sections("wind", parsed_str)
        assert "name" in result
        assert "para" not in result

    def test_underscore_params_skipped(self):
        """Params whose names start with _ (internal markers) are never returned."""
        parsed = StrParser.parse("""\
$extra
    1  'output node'
$end
""")
        # _standalone would match "standalone" but should be skipped
        result = filter_sections("standalone", parsed)
        assert result == {}


# ===========================================================================
# TestValidateStrContent
# ===========================================================================


class TestValidateStrContent:
    """Tests for STR content validation."""

    # --- Valid input ---

    def test_accepts_minimal_valid_str(self):
        """Minimal valid STR (title + para with timing) has no errors."""
        errors = _errors(validate_str_content(MINIMAL_VALID_STR))
        assert errors == []

    # --- Required section ---

    def test_flags_missing_para(self):
        """Content without $para yields a 'Missing required section' error."""
        content = "$title\n    Test\n$end\n"
        errors = _errors(validate_str_content(content))
        assert any("Missing required section: $para" in e for e in errors)

    # --- Structural: unclosed section ---

    def test_flags_unclosed_section(self):
        """A section that is never closed yields a 'not closed' error."""
        content = "$para\n    itanf = 0\n    itend = 100\n    idt = 10\n"
        # No $end — section is open at EOF
        errors = _errors(validate_str_content(content))
        assert any("not closed" in e for e in errors)

    # --- Structural: orphan $end ---

    def test_flags_unexpected_end(self):
        """An $end with no matching section start is flagged."""
        content = "$para\n    idt = 300\n$end\n$end\n"
        errors = _errors(validate_str_content(content))
        assert any("Unexpected $end" in e for e in errors)

    # --- Boundary section: ibtyp check ---

    def test_bound_section_missing_ibtyp_warns(self):
        """A $bound1/$bound2/$boundN section without ibtyp triggers a warning."""
        content = MINIMAL_VALID_STR + "$bound1\n    1  0  1  0.0\n$end\n"
        warns = _warnings(validate_str_content(content))
        assert any("ibtyp" in w for w in warns)

    def test_bound_section_with_ibtyp_no_ibtyp_warning(self):
        """A $bound1 section that supplies ibtyp does not trigger the ibtyp warning."""
        content = MINIMAL_VALID_STR + "$bound1\n    ibtyp = 1\n$end\n"
        warns = _warnings(validate_str_content(content))
        assert not any("ibtyp" in w for w in warns)

    def test_plain_bound_section_not_checked_for_ibtyp(self):
        """The base $bound section (== 'bound') is exempt from the ibtyp check."""
        content = MINIMAL_VALID_STR + "$bound\n    1  0  1  0.0\n$end\n"
        warns = _warnings(validate_str_content(content))
        assert not any("ibtyp" in w for w in warns)

    # --- check_files flag does not affect non-file content ---

    def test_check_files_false_skips_file_check(self, tmp_path):
        """check_files=False never warns about missing files."""
        content = MINIMAL_VALID_STR + "$name\n    wind = 'definitely_missing_file.txt'\n$end\n"
        warns = _warnings(validate_str_content(content, check_files=False, working_dir=tmp_path))
        assert not any("file not found" in w for w in warns)


# ===========================================================================
# TestGenerateSectionTemplate
# ===========================================================================


class TestGenerateSectionTemplate:
    """Tests for section template emission."""

    @pytest.mark.parametrize("section_name", ["para", "title", "extra", "name", "bound"])
    def test_known_section_contains_start_and_end(self, section_name):
        """Every known section template starts with its section marker and closes with $end."""
        out = generate_section_template(section_name)
        assert out.startswith(f"${section_name}")
        assert "$end" in out

    def test_para_template_has_timing_params(self):
        """The $para template includes all three required timing parameters."""
        out = generate_section_template("para")
        assert "itanf" in out
        assert "itend" in out
        assert "idt" in out

    def test_unknown_section_returns_generic_template(self):
        """An unrecognised section name returns a generic skeleton with a comment."""
        out = generate_section_template("foobar_unknown")
        assert "$foobar_unknown" in out
        assert "Add parameters here" in out
        assert "$end" in out

    def test_unknown_section_does_not_raise(self):
        """generate_section_template never raises for arbitrary section names."""
        # Should not raise even for weird names
        generate_section_template("!@#_weird_name_123")

    def test_output_is_string(self):
        """Return type is always str."""
        assert isinstance(generate_section_template("para"), str)
        assert isinstance(generate_section_template("unknown_xyz"), str)


class TestApplyFormSerializationFailure:
    """StrParser.generate raises ValueError on a value carrying both quote
    characters. In a Shiny effect an unhandled exception closes the
    session (shiny/session/_session.py _unhandled_error -> close), so the
    Apply Form handler must catch it — and must not push anything when it
    does."""

    def _handler_source(self):
        import inspect

        from shyfem_ui.components import str_editor

        src = inspect.getsource(str_editor)
        return src[src.index("def _apply_form_changes") : src.index("def _handle_load")]

    def test_generate_is_guarded(self):
        body = self._handler_source()
        gen = body.index("StrParser.generate(")
        assert "try:" in body[:gen], "serialization must run inside a try block"
        assert "except ValueError" in body[gen:], "the writer's ValueError must be caught"

    def test_failure_surfaces_to_the_user_and_logs(self):
        body = self._handler_source()
        tail = body[body.index("StrParser.generate(") :]
        assert "notification_show" in tail, "a failed apply must tell the user"
        assert "logger.exception" in tail, "a failed apply must be diagnosable"

    def test_failure_pushes_nothing(self):
        body = self._handler_source()
        tail = body[body.index("except ValueError") :]
        assert tail.index("return") < tail.index("_push_edit("), "a failed apply must not push text"


class TestRawPaneSurvivesReparse:
    """The textarea used to be built inside the render that read parsed_file:
    every re-parse -- including the one triggered by Apply's own echo --
    replaced it with an empty one, and a loaded file never reached it."""

    def _src(self):
        import inspect

        from shyfem_ui.components import str_editor

        return inspect.getsource(str_editor)

    def test_layout_render_does_not_depend_on_the_parse(self):
        src = self._src()
        body = src[src.index("def editor_view") : src.index("def form_view")]
        assert "parsed_file" not in body, "re-parsing must not rebuild the textarea"
        assert "value=current_text" in body, "a re-render must keep the current text"

    def test_echo_of_a_push_is_a_no_op(self):
        src = self._src()
        body = src[src.index("def _track_changes") : src.index("def _apply_form_changes")]
        assert body.index("== content.get()") < body.index("is_modified.set(True)")

    def test_loading_a_file_fills_the_raw_pane(self):
        src = self._src()
        body = src[src.index("def _load_file") : src.index("def _track_changes")]
        assert "_push_text(text)" in body


class TestListValuedFieldsInTheFormView:
    """The Form view is the third place a parsed value reaches a text field.
    A space-separated run (``$sedtr``'s ``sedgrs``, whose own description says
    "space-separated", so several values is the normal case) must be shown and
    read back as the .str spells it -- not as ``[0.1, 0.2, 0.3]``, which the
    Apply handler stored back as that literal string and a save then quoted
    into a file the core rejects.
    """

    STR = "$sedtr\n        sedgrs = 0.1 0.2 0.3\n        isedi = 1\n$end\n"

    def _field_value(self, html: str, field_id: str) -> str:
        import re

        m = re.search(rf'id="{field_id}"[^>]*value="([^"]*)"', html)
        assert m, f"{field_id} not found in the rendered panel"
        return m.group(1)

    def test_the_field_shows_the_str_spelling(self):
        from shyfem_ui.components.str_editor import _build_form_panel
        from shyfem_ui.services.parser_str import StrParser

        html = str(_build_form_panel(StrParser.parse(self.STR)))
        shown = self._field_value(html, "form_sedtr_sedgrs")
        assert shown == "0.1 0.2 0.3", shown
        assert "[" not in shown

    def test_applying_the_form_without_edits_changes_nothing(self):
        """The corruption needed no user edit at all: the round trip through
        the field had to differ from the parsed value for the guard to fire."""
        from shyfem_ui.components.str_editor import _build_form_panel
        from shyfem_ui.services.parser_str import (
            StrParser,
            parse_param_display,
        )

        parsed = StrParser.parse(self.STR)
        html = str(_build_form_panel(parsed))
        shown = self._field_value(html, "form_sedtr_sedgrs")
        read_back = parse_param_display(shown)
        assert read_back == parsed.get_param("sedtr", "sedgrs")
        # ... so the Apply handler's "did it change?" guard does not fire.
        assert StrParser.generate(parsed) == self.STR

    def test_an_edited_run_is_written_unquoted(self):
        from shyfem_ui.services.parser_str import StrParser, parse_param_display

        parsed = StrParser.parse(self.STR)
        parsed.set_param("sedtr", "sedgrs", parse_param_display("0.1 0.4"))
        out = StrParser.generate(parsed)
        assert "sedgrs = 0.1 0.4" in out
        assert "'" not in out and "[" not in out

    def test_the_form_view_uses_the_display_helpers_not_str(self):
        import inspect

        from shyfem_ui.components import str_editor

        src = inspect.getsource(str_editor)
        assert "value=str(param_val)" not in src
        assert "format_param_display(param_val)" in src
        assert "parse_param_display(" in src
        assert "StrParser._convert_value(str(new_val)" not in src


class TestApplyFormValuesWorksOnACopy:
    """parsed_file is the same object as the Simulation page's parsed_str.
    Apply used to set_param on it in place, so a regeneration that refused
    a value left the shared object half-edited with no invalidation."""

    STR = "$name\n        wind = 'old.win'\n$end\n"

    def test_original_is_untouched(self):
        from shyfem_ui.components.str_editor import _apply_form_values
        from shyfem_ui.services.parser_str import StrParser

        original = StrParser.parse(self.STR)
        before = StrParser.generate(original)
        edited = _apply_form_values(
            original, lambda fid: "new.win" if fid == "form_name_wind" else None
        )
        assert edited is not original
        assert edited.sections["name"].parameters["wind"] == "new.win"
        assert original.sections["name"].parameters["wind"] == "old.win"
        assert StrParser.generate(original) == before

    def test_a_refused_value_leaves_the_original_serializable(self):
        import pytest

        from shyfem_ui.components.str_editor import _apply_form_values
        from shyfem_ui.services.parser_str import StrParser

        original = StrParser.parse(self.STR)
        before = StrParser.generate(original)
        edited = _apply_form_values(
            original, lambda fid: """a'b"c""" if fid == "form_name_wind" else None
        )
        with pytest.raises(ValueError):
            StrParser.generate(edited)
        assert StrParser.generate(original) == before

    def test_fields_hidden_by_the_search_are_not_applied(self):
        """Shiny keeps a removed input's last value: a field the search hid
        returns a stale value, which Apply wrote over a raw edit."""
        from shyfem_ui.components.str_editor import _apply_form_values, filter_sections
        from shyfem_ui.services.parser_str import StrParser

        parsed = StrParser.parse("$para\n        idt = 600\n$end\n" + self.STR)
        stale = {"form_para_idt": "300", "form_name_wind": "new.win"}
        edited = _apply_form_values(
            parsed, stale.get, search_filter=filter_sections("wind", parsed)
        )
        assert edited.sections["para"].parameters["idt"] == 600
        assert edited.sections["name"].parameters["wind"] == "new.win"

    def test_a_hidden_field_in_a_shown_section_is_not_applied(self):
        from shyfem_ui.components.str_editor import _apply_form_values, filter_sections
        from shyfem_ui.services.parser_str import StrParser

        parsed = StrParser.parse("$name\n        wind = 'old.win'\n        rain = 'r.dat'\n$end\n")
        stale = {"form_name_wind": "new.win", "form_name_rain": "stale.dat"}
        edited = _apply_form_values(
            parsed, stale.get, search_filter=filter_sections("wind", parsed)
        )
        assert edited.sections["name"].parameters["rain"] == "r.dat"
        assert edited.sections["name"].parameters["wind"] == "new.win"


class TestInlineSaveIsWriteConfined:
    """Load only read-checks the path (confine_path without for_write), and the
    Save gate is the *active* project's editor role. A file reachable for
    reading -- a viewer grant's project, or any project for an admin -- must
    not become writable through the inline Save; writes go only into the
    user's own home, as on Save As and the physics Save."""

    def _body(self):
        import inspect

        from shyfem_ui.components import str_editor

        src = inspect.getsource(str_editor)
        return src[src.index("def _handle_save") : src.index("def _handle_validate")]

    def test_the_path_is_write_confined_before_the_write(self):
        body = self._body()
        assert "for_write=True" in body, "the save must confine the path for writing"
        assert body.index("confine_path(") < body.index("write_text_atomic(")

    def test_a_refused_path_writes_nothing(self):
        import ast
        import inspect

        from shyfem_ui.components import str_editor

        fn = next(
            n
            for n in ast.walk(ast.parse(inspect.getsource(str_editor)))
            if isinstance(n, ast.FunctionDef) and n.name == "_handle_save"
        )
        tries = [
            t
            for t in ast.walk(fn)
            if isinstance(t, ast.Try) and any("confine_path(" in ast.unparse(s) for s in t.body)
        ]
        assert tries, "confine_path must be called inside a try"
        for h in tries[0].handlers:
            assert isinstance(h.body[-1], ast.Return), "a refusal must return before the write"

    def test_the_refusal_shows_no_host_path(self):
        body = self._body()
        tail = body[body.index("confine_path(") : body.index("write_text_atomic(")]
        assert "str(e)" not in tail, "confine_path's message names host paths"
