"""Tests for physics configuration page."""

import logging

import pytest
from shiny.types import SilentException

from shyfem_ui.pages.physics import (
    PHYSICS_PANELS,
    _collect_panel_values,
    build_panel_params,
)
from shyfem_ui.services.parser_str import COMMON_PARAMS, StrFile, StrParser


class FakeInputs:
    """Stand-in for Shiny's ``Inputs``: ``fake[id]()`` returns a stored value.

    An id that was never registered raises ``SilentException``, which is
    exactly what an unrendered input does (``reactive.Value.get`` on an
    unset value). Ids in *raisers* raise the given exception instead,
    standing in for a real defect (input-id drift, namespace bug).
    """

    def __init__(self, values: dict | None = None, raisers: dict | None = None):
        self._values = values or {}
        self._raisers = raisers or {}

    def __getitem__(self, key: str):
        if key in self._raisers:
            exc = self._raisers[key]

            def _raise():
                raise exc

            return _raise
        if key in self._values:
            value = self._values[key]
            return lambda: value

        def _silent():
            raise SilentException()

        return _silent


def collect_errors(inputs, sf: StrFile) -> list[str]:
    """_collect_panel_values' error list, dropping the $nduge purge flag."""
    errors, _purged = _collect_panel_values(inputs, sf)
    return errors


class TestPhysicsPanels:
    """Physics panel definitions are complete and valid."""

    def test_all_21_panels_defined(self):
        assert len(PHYSICS_PANELS) == 21

    def test_each_panel_has_required_keys(self):
        for pid, panel in PHYSICS_PANELS.items():
            assert "label" in panel, f"Panel {pid} missing label"
            assert "icon" in panel, f"Panel {pid} missing icon"
            assert "params" in panel, f"Panel {pid} missing params"

    def test_hydrodynamics_panel_params(self):
        params = PHYSICS_PANELS["hydrodynamics"]["params"]
        assert "ilin" in params
        assert "icor" in params
        assert "hzmin" in params

    def test_friction_panel_params(self):
        params = PHYSICS_PANELS["friction"]["params"]
        assert "ireib" in params
        assert "czdef" in params

    def test_ecology_panel_params(self):
        params = PHYSICS_PANELS["ecology"]["params"]
        assert "ibio" in params

    def test_imetout_decode_encode_roundtrip(self):
        from shyfem_ui.pages.physics import _imetout_decode, _imetout_encode

        flags = _imetout_decode(10010)  # heat (10s) + heat-fluxes (10000s)
        assert flags == {
            "wind": False,
            "heat": True,
            "rain": False,
            "ice": False,
            "hflx": True,
        }
        assert _imetout_encode(flags) == 10010

    def test_imetout_decode_zero_and_encode_empty(self):
        from shyfem_ui.pages.physics import _imetout_decode, _imetout_encode

        allf = ("wind", "heat", "rain", "ice", "hflx")
        assert _imetout_decode(0) == {f: False for f in allf}
        assert _imetout_encode({}) == 0

    def test_imetout_normalizes_digit_gt_one(self):
        from shyfem_ui.pages.physics import _imetout_decode, _imetout_encode

        # heat place = 3 (>1) decodes as "on", re-encodes as 1 -> 10
        assert _imetout_encode(_imetout_decode(30)) == 10

    def test_imetout_decode_handles_garbage(self):
        from shyfem_ui.pages.physics import _imetout_decode

        allf = ("wind", "heat", "rain", "ice", "hflx")
        assert _imetout_decode("x") == {f: False for f in allf}

    def test_imetout_load_reflects_stored_value(self):
        """Checkboxes must initialize from the STR's imetout, not always 0 —
        exercises the same path panel_heat uses (StrFile.get_param -> decode)."""
        from shyfem_ui.pages.physics import _imetout_decode

        parsed = StrParser.parse("$para\n    imetout = 10010\n$end\n")
        flags = _imetout_decode(parsed.get_param("para", "imetout"))
        assert flags == {
            "wind": False,
            "heat": True,
            "rain": False,
            "ice": False,
            "hflx": True,
        }
        # absent imetout -> all off (None handled, no crash)
        assert _imetout_decode(StrFile().get_param("para", "imetout")) == {
            f: False for f in ("wind", "heat", "rain", "ice", "hflx")
        }

    def test_panel_heat_loads_imetout_from_strfile_not_registry(self):
        """Regression lock: the load must read imetout via get_param, not the
        panel-registry build_panel_params (which never returns imetout)."""
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        assert 'get_param("para", "imetout")' in src

    def test_panel_heat_renders_imetout_checkboxes(self):
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        for f in (
            "imetout_wind",
            "imetout_heat",
            "imetout_rain",
            "imetout_ice",
            "imetout_hflx",
        ):
            assert f'"{f}"' in src, f"{f} checkbox not rendered"

    def test_tracers_panel_has_beaching(self):
        params = PHYSICS_PANELS["tracers"]["params"]
        for p in ("ibeach", "beachrate", "burryrate"):
            assert p in params, f"Missing {p} in tracers panel"
            assert params[p] == "para"

    def test_tracers_beaching_roundtrip(self):
        content = (
            "$para\n    iconz = 2\n    ibeach = 3\n"
            "    beachrate = 0.3\n    burryrate = 0.1\n$end\n"
        )
        parsed = StrParser.parse(content)
        result = build_panel_params(parsed, "tracers")
        assert result["ibeach"] == 3
        assert result["beachrate"] == pytest.approx(0.3)
        assert result["burryrate"] == pytest.approx(0.1)

    def test_panel_tracers_renders_beaching_inputs(self):
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        assert '"ibeach"' in src, "ibeach input not rendered"
        assert '"beachrate"' in src, "beachrate input not rendered"
        assert '"burryrate"' in src, "burryrate input not rendered"

    def test_scalar_or_none_distinguishes_scalar_from_array(self):
        from shyfem_ui.pages.physics import _scalar_or_none

        assert _scalar_or_none(0.3) == pytest.approx(0.3)
        assert _scalar_or_none("0.5") == pytest.approx(0.5)
        assert _scalar_or_none(0) == 0.0
        # array truncated by the parser to "0.3," -> not a clean scalar
        assert _scalar_or_none("0.3,") is None
        assert _scalar_or_none(None) is None
        assert _scalar_or_none("abc") is None

    def test_rate_field_scalar_renders_editable_input(self):
        from shyfem_ui.pages.physics import _rate_field

        html = str(_rate_field("beachrate", "Beaching rate", 0.3))
        assert 'id="beachrate"' in html, "scalar value must render editable input"

    def test_rate_field_array_renders_note_not_input(self):
        from shyfem_ui.pages.physics import _rate_field

        # parser-truncated per-area array value
        html = str(_rate_field("beachrate", "Beaching rate", "0.3,"))
        assert 'id="beachrate"' not in html, "array must NOT render an editable input"
        assert "edit the file directly" in html

    def test_array_beachrate_survives_save_roundtrip(self):
        """Loading + re-serializing an STR with per-area beaching rates must
        preserve the full array (no flatten-to-scalar corruption)."""
        content = (
            "$para\n    iconz = 2\n    ibeach = 3\n"
            "    beachrate = 0.3, 0.25, 0.1\n    burryrate = 0.1, 0.05, 0.02\n$end\n"
        )
        parsed = StrParser.parse(content)
        # build_panel_params must not raise on the array values
        result = build_panel_params(parsed, "tracers")
        assert result["ibeach"] == 3
        # untouched -> generate preserves the raw array lines verbatim
        generated = StrParser.generate(parsed)
        assert "0.3, 0.25, 0.1" in generated
        assert "0.1, 0.05, 0.02" in generated

    def test_lagrangian_panel_has_section(self):
        panel = PHYSICS_PANELS["lagrangian"]
        assert panel.get("section") == "lagrg" or "ilagr" in panel["params"]

    def _assim_sf(self, extra=""):
        from shyfem_ui.services.parser_str import StrParser

        return StrParser.parse(
            "$para\n        ibarcl = 3\n$end\n\n"
            "$assimil7\n"
            "        nobs = 2\n"
            "        ivar = 12\n"
            "        mode = 1\n"
            "        tau = 1800.\n"
            "        corlength = 2000.\n"
            "        sigobs = 0.1\n"
            "        sigback = 1.0\n"
            "        filecoords = 'mm_assim_coords.dat'\n"
            "        fileobs = 'mm_assim_obs.dat'\n"
            "$end\n" + extra
        )

    def test_assimil_find_adopts_by_ivar_not_number(self):
        from shyfem_ui.pages.physics import _assimil_find

        sf = self._assim_sf()
        assert _assimil_find(sf, 12) == "assimil7"
        assert _assimil_find(sf, 11) is None

    def test_assimil_nobs_corrupt_reads_as_zero(self):
        from shyfem_ui.pages.physics import _assimil_nobs
        from shyfem_ui.services.parser_str import StrParser

        sf = StrParser.parse("$assimil1\n        nobs = 2, 3\n        ivar = 12\n$end\n")
        assert _assimil_nobs(sf, "assimil1") == 0  # "2," is not a clean int

    def test_assimil_new_name_skips_taken_numbers(self):
        from shyfem_ui.pages.physics import _assimil_new_name
        from shyfem_ui.services.parser_str import StrParser

        sf = StrParser.parse("$assimil1\n        ivar = 30\n$end\n")
        assert _assimil_new_name(sf, 1) == "assimil2"
        assert _assimil_new_name(sf, 2) == "assimil2"

    def test_assimil_is_array_detects_space_form(self):
        """Space-separated per-station arrays parse to a clean first-token
        scalar (PARAM_PATTERN truncation), so detection must come from the
        section's raw line, not the parsed value."""
        from shyfem_ui.pages.physics import _assimil_is_array
        from shyfem_ui.services.parser_str import StrParser

        sf = StrParser.parse(
            "$assimil1\n        corlength = 2000. 3000.\n        tau = 1800.\n$end\n"
        )
        assert _assimil_is_array(sf, "assimil1", "corlength") is True
        assert _assimil_is_array(sf, "assimil1", "tau") is False
        assert _assimil_is_array(sf, None, "corlength") is False
        assert _assimil_is_array(sf, "missing", "corlength") is False

    def test_assimil_apply_creates_wellformed_section(self):
        from shyfem_ui.pages.physics import _assimil_apply
        from shyfem_ui.services.parser_str import StrFile, StrParser

        sf = StrFile()
        name, errors = _assimil_apply(
            sf,
            11,
            2,
            True,
            {
                "nobs": 1,
                "mode": "0",
                "tau": 1800.0,
                "corlength": 2000.0,
                "sigobs": 0.1,
                "sigback": 1.0,
                "filecoords": "coords.dat",
                "fileobs": "obs.dat",
            },
        )
        assert errors == []
        assert name == "assimil2"
        assert sf.get_param("assimil2", "ivar") == 11
        assert sf.get_param("assimil2", "nobs") == 1
        assert sf.get_param("assimil2", "mode") == 0  # "0" coerced to int
        assert sf.get_param("assimil2", "filecoords") == "'coords.dat'"
        out = StrParser.generate(sf)
        assert "$assimil2" in out
        assert "filecoords = 'coords.dat'" in out  # quoted, not bare

    def test_assimil_apply_disable_touches_only_nobs(self):
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._assim_sf()
        name, errors = _assimil_apply(sf, 12, 1, False, {"corlength": 9999.0})
        assert (name, errors) == ("assimil7", [])
        assert sf.get_param("assimil7", "nobs") == 0
        assert sf.get_param("assimil7", "corlength") == 2000.0  # untouched
        assert sf.sections["assimil7"]._modified_params == {"nobs"}
        # disabled + no section for this ivar -> no-op, nothing created
        from shyfem_ui.services.parser_str import StrFile

        empty = StrFile()
        assert _assimil_apply(empty, 12, 1, False, {}) == (None, [])
        assert empty.get_section_names() == []

    def test_assimil_apply_skips_missing_fields(self):
        """A field absent from values (array-note case: no input was
        created) must not be written, so its raw line survives."""
        from shyfem_ui.pages.physics import _assimil_apply
        from shyfem_ui.services.parser_str import StrParser

        sf = self._assim_sf()
        _, errors = _assimil_apply(sf, 12, 1, True, {"nobs": 2, "tau": 900.0})
        assert errors == []  # required fields satisfied by existing raw lines
        out = StrParser.generate(sf)
        assert "        corlength = 2000." in out.splitlines()
        assert sf.get_param("assimil7", "tau") == 900.0
        # write-back went to the adopted section's own name — no spurious
        # $assimil1 created alongside it
        assert "assimil1" not in sf.get_section_names()

    def test_assimil_apply_file_field_rejects_quotes_and_newlines(self):
        """A file-field value carrying a quote or newline could smuggle
        STR structure (fake $end/$section) or emit an unbalanced quote;
        such values must be reported as errors with nothing written."""
        from shyfem_ui.pages.physics import _assimil_apply
        from shyfem_ui.services.parser_str import StrFile, StrParser

        sf = StrFile()
        name, errors = _assimil_apply(
            sf,
            12,
            1,
            True,
            {
                "nobs": 1,
                "filecoords": "evil'\n$end\n$para",
                "fileobs": "ok.dat",
            },
        )
        assert any("filecoords" in e and "quote" in e for e in errors)
        # nothing written at all — no smuggled structure can reach the STR
        assert sf.get_section_names() == []
        assert "$para" not in StrParser.generate(sf)

    def test_assimil_apply_nonfinite_numeric_is_error(self):
        """inf/nan must not crash the coercion (OverflowError on
        int(float('inf'))) and must be reported, with nothing written."""
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._assim_sf()
        name, errors = _assimil_apply(
            sf, 12, 1, True, {"nobs": "inf", "tau": "nan", "corlength": 2000.0}
        )
        assert name == "assimil7"
        assert any("nobs" in e for e in errors)
        assert any("tau" in e for e in errors)
        assert sf.get_param("assimil7", "nobs") == 2  # unchanged, not written
        assert sf.get_param("assimil7", "tau") == 1800.0  # unchanged, not written
        assert sf.sections["assimil7"]._modified_params == set()

    def test_purge_nduge(self):
        from shyfem_ui.pages.physics import _purge_nduge
        from shyfem_ui.services.parser_str import StrParser

        sf = StrParser.parse("$nduge\n        nvars = 3\n$end\n\n$para\n        idt = 300\n$end\n")
        assert _purge_nduge(sf) is True
        assert "nduge" not in StrParser.generate(sf)
        assert _purge_nduge(sf) is False  # second call: nothing to do

    def test_ibarcl_assim_remap_removed(self):
        """The baroclinic panel owns ibarcl; a duplicate select here was
        a last-writer-wins footgun (and offered only the wrong modes)."""
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        assert "ibarcl_assim" not in src

    def test_panel_assimilation_renders_block_inputs(self):
        """Behavioral: render both blocks and check the namespaced ids in
        the HTML (the ids are f-string-built, so source-grepping for
        literals like "assim_t_on" would never match)."""
        from shyfem_ui.pages.physics import _assimil_block
        from shyfem_ui.services.parser_str import StrFile

        html = str(_assimil_block(StrFile(), "Temperature", "t", 12)) + str(
            _assimil_block(StrFile(), "Salinity", "s", 11)
        )
        for input_id in ("assim_t_on", "assim_s_on", "assim_t_nobs", "assim_s_fileobs"):
            assert input_id in html, f"missing {input_id}"

    def test_assimil_blocks_reflect_stored_values(self):
        """Spec test 1: an mm_hyd_assim-shaped STR (T + S sections) fills
        both blocks — checkbox from nobs, numerics and filenames from the
        adopted section."""
        from shyfem_ui.pages.physics import _assimil_block

        sf = self._assim_sf(
            "\n$assimil2\n        nobs = 0\n        ivar = 11\n        tau = 600.\n$end\n"
        )
        t_html = str(_assimil_block(sf, "Temperature", "t", 12))
        assert "checked" in t_html  # nobs = 2 -> enabled
        assert 'value="1800.0"' in t_html  # tau from $assimil7
        assert "mm_assim_coords.dat" in t_html  # filecoords, unquoted on load
        s_html = str(_assimil_block(sf, "Salinity", "s", 11))
        assert "checked" not in s_html  # nobs = 0 -> disabled
        assert 'value="600.0"' in s_html  # stored tuning still shown

    def test_assimil_block_space_separated_array_renders_note(self):
        """Spec test 4, space form: the parser truncates space-separated
        per-station values to a clean scalar, so the block must classify
        the field from its raw line and render the note, not an input."""
        from shyfem_ui.pages.physics import _assimil_block
        from shyfem_ui.services.parser_str import StrParser

        sf = StrParser.parse(
            "$assimil1\n        nobs = 2\n        ivar = 12\n"
            "        corlength = 2000. 3000.\n$end\n"
        )
        html = str(_assimil_block(sf, "Temperature", "t", 12))
        assert "assim_t_corlength" not in html
        assert "set in the STR" in html

    def test_module_badges_key_assimilation_not_nduge(self):
        """The sidebar badge must reflect real $assimil sections, not the
        dead $nduge (which would advertise a guaranteed-fatal STR)."""
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        assert '"nduge" in sf.sections' not in src
        assert '("Assimilation",' in src

    def test_assimil_block_reads_strfile_not_registry(self):
        """Slice-2 lesson: composite params must come from the StrFile
        (build_panel_params only returns registered params -> always 0)."""
        import inspect

        from shyfem_ui.pages.physics import _assimil_block

        sig = inspect.signature(_assimil_block)
        assert list(sig.parameters)[0] == "sf"

    def test_assimil_num_field_array_renders_note_not_input(self):
        from shyfem_ui.pages.physics import _assimil_num_field

        note = _assimil_num_field("t", "corlength", "Correlation length (m)", "2000.,")
        assert "assim_t_corlength" not in str(note)
        assert "set in the STR" in str(note)

    def test_assimil_num_field_scalar_renders_input(self):
        from shyfem_ui.pages.physics import _assimil_num_field

        tag = _assimil_num_field("t", "corlength", "Correlation length (m)", 2000.0)
        assert "assim_t_corlength" in str(tag)

    def test_assimil_num_field_absent_uses_default(self):
        from shyfem_ui.pages.physics import _assimil_num_field

        tag = str(_assimil_num_field("s", "sigback", "Background error sigma", None))
        assert "assim_s_sigback" in tag
        assert 'value="1.0"' in tag  # _ASSIMIL_DEFAULTS["sigback"]

    def test_collect_panel_values_wires_assimil_and_nduge_purge(self):
        """Regression locks on the composite save step: per-block guarded
        checkbox read, per-field guarded input reads feeding
        _assimil_apply, and the unconditional $nduge purge."""
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        collect = src[src.index("def _collect_panel_values") : src.index("def _read_edit")]
        assert "_assimil_apply(" in collect
        assert "_purge_nduge(" in collect
        assert '_read_input(inputs, f"assim_{prefix}_on"' in collect
        assert '_read_input(inputs, f"assim_{prefix}_{param}"' in collect
        assert (
            '("t", 12, 1, "Temperature")' in collect and '("s", 11, 2, "Salinity")' in collect
        )  # T=ivar 12, S=ivar 11 — order is load-bearing
        assert "return errors" in collect  # apply errors must reach the caller


class TestInputReadErrors:
    """A panel input read that fails for any reason other than "never
    rendered" is a defect (input-id drift after a rename, module-namespace
    bug). Swallowing it makes the save a silent no-op: the user edits the
    panel, the save reports success, the sections never change. Every such
    read must be logged with a traceback and reported to the caller."""

    def _assim_sf(self):
        return StrParser.parse(
            "$para\n        ibarcl = 3\n$end\n\n"
            "$assimil7\n"
            "        nobs = 2\n"
            "        ivar = 12\n"
            "        mode = 1\n"
            "        tau = 1800.\n"
            "        corlength = 2000.\n"
            "        sigobs = 0.1\n"
            "        sigback = 1.0\n"
            "        filecoords = 'mm_assim_coords.dat'\n"
            "        fileobs = 'mm_assim_obs.dat'\n"
            "$end\n"
        )

    def test_unrendered_inputs_are_not_errors(self):
        """SilentException is Shiny's "never rendered" signal — the whole
        point of the guard; it must stay silent and write nothing."""
        sf = StrFile()
        assert collect_errors(FakeInputs(), sf) == []
        assert sf.get_section_names() == []

    def test_checkbox_read_failure_is_reported_and_logged(self, caplog):
        sf = self._assim_sf()
        inputs = FakeInputs(raisers={"assim_t_on": RuntimeError("input id drift")})
        with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.physics"):
            errors = collect_errors(inputs, sf)
        assert any("assim_t_on" in e for e in errors), errors
        assert any(r.exc_info for r in caplog.records), "must log with a traceback"
        # the block's sections stay untouched — a half-read panel is never applied
        assert sf.sections["assimil7"]._modified_params == set()

    def test_field_read_failure_reported_and_block_not_applied(self, caplog):
        sf = self._assim_sf()
        inputs = FakeInputs(
            values={"assim_t_on": True, "assim_t_nobs": 3},
            raisers={"assim_t_corlength": RuntimeError("input id drift")},
        )
        with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.physics"):
            errors = collect_errors(inputs, sf)
        assert any("assim_t_corlength" in e for e in errors), errors
        assert any(r.exc_info for r in caplog.records), "must log with a traceback"
        # nobs read fine, but the panel state is incomplete -> write nothing
        assert sf.sections["assimil7"]._modified_params == set()
        assert sf.get_param("assimil7", "nobs") == 2

    def test_imetout_read_failure_is_reported_and_writes_nothing(self, caplog):
        """imetout is one packed integer: a partial read must never be
        encoded, or streams the user never touched are silently zeroed."""
        sf = StrParser.parse("$para\n        imetout = 10010\n$end\n")
        values = {f"imetout_{f}": True for f in ("heat", "rain", "ice", "hflx")}
        inputs = FakeInputs(values=values, raisers={"imetout_wind": RuntimeError("boom")})
        with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.physics"):
            errors = collect_errors(inputs, sf)
        assert any("imetout_wind" in e for e in errors), errors
        assert any(r.exc_info for r in caplog.records), "must log with a traceback"
        assert sf.get_param("para", "imetout") == 10010  # untouched, not re-encoded

    def test_imetout_all_rendered_still_writes(self):
        sf = StrParser.parse("$para\n        imetout = 0\n$end\n")
        inputs = FakeInputs(
            values={f"imetout_{f}": (f in ("heat", "hflx")) for f in _IMETOUT_ALL},
        )
        assert collect_errors(inputs, sf) == []
        assert sf.get_param("para", "imetout") == 10010

    def test_plain_param_read_failure_is_reported_and_logged(self, caplog):
        sf = StrFile()
        inputs = FakeInputs(raisers={"itanf": RuntimeError("input id drift")})
        with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.physics"):
            errors = collect_errors(inputs, sf)
        assert any("itanf" in e for e in errors), errors
        assert any(r.exc_info for r in caplog.records), "must log with a traceback"
        assert sf.get_param("para", "itanf") is None


class TestAssimilArrayDetection:
    """A per-station array must never render as an editable scalar: the
    save would rewrite station 1 and drop the rest, which is exactly the
    partial rewrite _assimil_is_array's docstring guarantees cannot
    happen. The core takes every unnamed number after an assignment as a
    further value of that parameter, on the same line or a following one
    (nls.f90 nls_next_item/nls_next_line), so line-anchored detection is
    not enough."""

    def _is_array(self, body: str, param: str) -> bool:
        from shyfem_ui.pages.physics import _assimil_is_array

        sf = StrParser.parse(f"$assimil1\n{body}$end\n")
        return _assimil_is_array(sf, "assimil1", param)

    def test_multi_assign_line_array_is_detected(self):
        body = "        nobs = 2  corlength = 100. 200.\n"
        assert self._is_array(body, "corlength") is True
        assert self._is_array(body, "nobs") is False  # value ends at the next key

    def test_continuation_line_array_is_detected(self):
        body = "        corlength = 2000.\n                    3000.\n"
        assert self._is_array(body, "corlength") is True

    def test_continuation_survives_blank_and_comment_lines(self):
        # nls_next_line skips blanks and comment-only lines, so neither
        # terminates a value list.
        body = "        corlength = 2000.\n\n! per-station\n                    3000.\n"
        assert self._is_array(body, "corlength") is True

    def test_next_assignment_is_not_a_continuation(self):
        body = "        corlength = 2000.\n        sigobs = 0.1\n"
        assert self._is_array(body, "corlength") is False
        assert self._is_array(body, "sigobs") is False

    def test_continuation_belongs_to_the_last_assignment_only(self):
        body = "        corlength = 2000.  nobs = 2\n        3\n"
        assert self._is_array(body, "nobs") is True
        assert self._is_array(body, "corlength") is False

    def test_trailing_comment_scalar_stays_editable(self):
        for body in (
            "        corlength = 2000.  ! meters\n",
            "        corlength = 2000.  # meters, was 3000. 4000.\n",
        ):
            assert self._is_array(body, "corlength") is False, body

    def test_longer_param_name_does_not_leak(self):
        # "corlength" occurs inside "vcorlength": a scan without a word
        # boundary would make every vcorlength array freeze corlength too.
        body = "        vcorlength = 1. 2.\n        corlength = 2000.\n"
        assert self._is_array(body, "corlength") is False
        assert self._is_array(body, "vcorlength") is True

    def test_comma_separated_array_is_detected(self):
        assert self._is_array("        corlength = 100., 200.\n", "corlength") is True

    def test_multi_assign_array_renders_note_and_survives_roundtrip(self):
        from shyfem_ui.pages.physics import _assimil_block

        content = (
            "$assimil1\n        ivar = 12\n"
            "        nobs = 2  corlength = 100. 200.\n"
            "        sigobs = 0.1\n        sigback = 1.0\n$end\n"
        )
        sf = StrParser.parse(content)
        html = str(_assimil_block(sf, "Temperature", "t", 12))
        assert "assim_t_corlength" not in html, "array must not render an editable input"
        assert "assim_t_nobs" in html, "the scalar on the same line stays editable"
        assert "        nobs = 2  corlength = 100. 200." in StrParser.generate(sf).splitlines()

    def test_disable_refuses_to_rewrite_a_multi_token_nobs(self):
        """Disabling writes nobs = 0 through the span-exact overlay, which
        would turn "nobs = 2 3" into "nobs = 0 3" — a partial rewrite of a
        value list. Malformed to begin with, but the guarantee is absolute:
        report it instead."""
        from shyfem_ui.pages.physics import _assimil_apply

        sf = StrParser.parse("$assimil1\n        ivar = 12\n        nobs = 2 3\n$end\n")
        name, errors = _assimil_apply(sf, 12, 1, False, {})
        assert any("nobs" in e for e in errors), errors
        assert sf.sections["assimil1"]._modified_params == set()

    def test_continuation_array_renders_note(self):
        from shyfem_ui.pages.physics import _assimil_block

        sf = StrParser.parse(
            "$assimil1\n        ivar = 12\n        nobs = 2\n"
            "        corlength = 100.\n                    200.\n$end\n"
        )
        html = str(_assimil_block(sf, "Temperature", "t", 12))
        assert "assim_t_corlength" not in html


class TestAssimilOtherSections:
    """A hand-written $assimil / $assimil0 is core-fatal (read_assimil
    error-stops on num <= 0) but matched no panel regex, so the panel
    neither listed it nor said anything — it just offered to create a
    parallel $assimil1 next to a section the user believed was live."""

    def _others(self, sf, adopted=frozenset()):
        from shyfem_ui.pages import physics

        helper = getattr(physics, "_assimil_other_sections", None)
        assert helper is not None, "the panel must be able to list unmanaged sections"
        return helper(sf, adopted)

    def test_unnumbered_and_zero_sections_are_listed_as_invalid(self):
        sf = StrParser.parse(
            "$assimil\n        ivar = 12\n$end\n\n"
            "$assimil0\n        ivar = 11\n$end\n\n"
            "$assimil3\n        ivar = 30\n$end\n"
        )
        others, invalid = self._others(sf)
        assert invalid == ["assimil", "assimil0"]
        assert others == ["assimil3"]

    def test_adopted_sections_are_not_listed(self):
        sf = StrParser.parse("$assimil3\n        ivar = 12\n$end\n")
        others, invalid = self._others(sf, adopted={"assimil3"})
        assert others == []
        assert invalid == []

    def test_panel_names_the_invalid_section(self):
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        panel = src[src.index("def panel_assimilation") : src.index("def panel_output")]
        assert "_assimil_other_sections(" in panel, "the panel must use the listing helper"


class TestAssimilModeField:
    """A stored mode outside (0, 1) is fatal in the core, which says so
    and points at the real mistake. Rendering it as "0 - Nudging" and
    writing 0 back replaces the user's value with one they never chose
    and hides the mistake."""

    def _sf(self, mode_line: str):
        return StrParser.parse(
            "$assimil1\n        ivar = 12\n        nobs = 2\n"
            f"{mode_line}"
            "        corlength = 2000.\n        sigobs = 0.1\n        sigback = 1.0\n$end\n"
        )

    def _html(self, mode_line: str) -> str:
        from shyfem_ui.pages.physics import _assimil_block

        return str(_assimil_block(self._sf(mode_line), "Temperature", "t", 12))

    def test_valid_mode_renders_the_dropdown(self):
        html = self._html("        mode = 1\n")
        assert 'id="assim_t_mode"' in html
        assert '<option value="1" selected' in html

    def test_absent_mode_defaults_to_nudging(self):
        html = self._html("")
        assert 'id="assim_t_mode"' in html
        assert '<option value="0" selected' in html

    def test_out_of_range_mode_is_surfaced_not_coerced(self):
        # Offered as its own preselected choice: an untouched save writes
        # 2 back verbatim (no silent rewrite), but the user can still pick
        # a valid mode — without a control, validate_str's error on this
        # value would block every save the page makes.
        html = self._html("        mode = 2\n")
        assert 'value="2"' in html and "selected" in html
        assert "invalid" in html.lower(), "the stored value must be called out"
        assert 'value="0"' in html and 'value="1"' in html, "must be repairable in-page"
        assert "assim_t_nobs" in html  # the rest of the block still edits

    def test_unparseable_mode_is_surfaced_not_coerced(self):
        html = self._html("        mode = later\n")
        assert "assim_t_mode" not in html

    def test_array_mode_renders_a_note(self):
        html = self._html("        mode = 0 1\n")
        assert "assim_t_mode" not in html

    def test_out_of_range_mode_survives_a_save(self):
        """No control means no value in the panel dict, so the raw line is
        kept and validate_str is what tells the user to fix it."""
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._sf("        mode = 2\n")
        name, errors = _assimil_apply(
            sf, 12, 1, True, {"nobs": 2, "filecoords": "c.dat", "fileobs": "o.dat"}
        )
        assert errors == []
        assert sf.get_param("assimil1", "mode") == 2
        assert "mode" not in sf.sections["assimil1"]._modified_params
        assert "        mode = 2" in StrParser.generate(sf).splitlines()


class TestNdugePurgeReporting:
    """The "$nduge removed" notice must describe a write that happened.
    It used to fire inside _collect_panel_values, which also runs on
    Preview and on the save-abort path: the user was told the core-fatal
    section was gone while it was still on disk — and since it had been
    dropped from the in-memory StrFile, the later successful save removed
    it with no notice at all."""

    _NDUGE_STR = "$nduge\n        nvars = 3\n$end\n\n$para\n        idt = 300\n$end\n"

    def test_collect_returns_errors_and_purge_flag(self):
        sf = StrParser.parse("$para\n        idt = 300\n$end\n")
        result = _collect_panel_values(FakeInputs(), sf)
        assert isinstance(result, tuple), "collect must report the purge to its caller"
        errors, purged = result
        assert errors == []
        assert purged is False

    def test_collect_reports_purge_without_announcing_it(self):
        """ui.notification_show needs a live session, so a collect that
        still announces cannot even run outside one."""
        sf = StrParser.parse(self._NDUGE_STR)
        errors, purged = _collect_panel_values(FakeInputs(), sf)
        assert errors == []
        assert purged is True
        assert "nduge" not in sf.sections

    def test_purge_is_announced_only_after_a_successful_write(self):
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        notice = "Removed dead $nduge"
        collect = src[src.index("def _collect_panel_values") : src.index("def _read_edit")]
        assert notice not in collect, "collect must not notify — it writes nothing"
        preview = src[src.index("def preview_str") : src.index("def module_badges")]
        assert notice not in preview, "Preview writes nothing — it must not announce a purge"
        save = src[src.index("def save_file") : src.index("def preview_str")]
        assert save.index("StrParser.save") < save.index(notice), "notify only after the write"


_IMETOUT_ALL = ("wind", "heat", "rain", "ice", "hflx")


class TestTimingPanel:
    """Simulation timing panel with itanf/itend/idt."""

    def test_panel_exists(self):
        assert "timing" in PHYSICS_PANELS

    def test_timing_params_present(self):
        params = PHYSICS_PANELS["timing"]["params"]
        for p in ("itanf", "itend", "idt", "date", "time", "tz"):
            assert p in params, f"Missing param {p}"

    def test_build_timing_defaults(self):
        result = build_panel_params(StrFile(), "timing")
        assert "itanf" in result
        assert "itend" in result
        assert "idt" in result


class TestBuildPanelParams:
    """build_panel_params extracts params from StrFile."""

    def test_extracts_known_param(self):
        from shyfem_ui.services.parser_str import StrParser

        content = "$para\n    ireib = 5\n    czdef = 2.5e-3\n$end\n"
        parsed = StrParser.parse(content)
        result = build_panel_params(parsed, "friction")
        assert result["ireib"] == 5

    def test_returns_defaults_for_missing(self):
        result = build_panel_params(StrFile(), "friction")
        assert "ireib" in result

    def test_hydrodynamics_panel_all_keys(self):
        params = build_panel_params(StrFile(), "hydrodynamics")
        expected_keys = set(PHYSICS_PANELS["hydrodynamics"]["params"].keys())
        assert set(params.keys()) == expected_keys

    def test_lagrangian_includes_dedicated_section(self):
        content = "$lagrg\n    nbdy = 100\n    rwhpar = 5.0\n$end\n"
        sf = StrParser.parse(content)
        params = build_panel_params(sf, "lagrangian")
        assert params["nbdy"] == 100
        assert params["rwhpar"] == pytest.approx(5.0)
        assert "ilagr" in params

    def test_sediment_includes_dedicated_section(self):
        params = build_panel_params(StrFile(), "sediment")
        assert "issedi" in params
        if "sedtr" in COMMON_PARAMS and "isedi" in COMMON_PARAMS["sedtr"]:
            assert "isedi" in params

    def test_output_panel_keys(self):
        params = build_panel_params(StrFile(), "output")
        assert "idtout" in params
        assert "netcdf" in params
        assert "itrst" in params


class TestTracerPanel:
    """Tracer/concentration panel exists and has correct params."""

    def test_panel_exists(self):
        assert "tracers" in PHYSICS_PANELS

    def test_tracer_params_present(self):
        params = PHYSICS_PANELS["tracers"]["params"]
        for p in ("iconz", "iage", "idecay", "conref", "chpar", "wsettl"):
            assert p in params, f"Missing param {p}"

    def test_tracer_params_in_common(self):
        for p in ("iconz", "iage", "idecay", "conref", "chpar", "wsettl"):
            assert p in COMMON_PARAMS["para"], f"{p} not in COMMON_PARAMS"

    def test_build_tracer_defaults(self):
        result = build_panel_params(StrFile(), "tracers")
        assert result["iconz"] == 0
        assert result["conref"] == 0.0


class TestBoundaryPanel:
    """Boundary conditions panel exists and has correct section."""

    def test_panel_exists(self):
        assert "boundary" in PHYSICS_PANELS

    def test_boundary_section(self):
        assert PHYSICS_PANELS["boundary"]["section"] == "bound"

    def test_build_boundary_defaults(self):
        result = build_panel_params(StrFile(), "boundary")
        assert "ibtyp" in result
        assert "boundn" in result
        assert "zfact" in result

    def test_output_has_idtrst(self):
        params = PHYSICS_PANELS["output"]["params"]
        assert "idtrst" in params


class TestPhysicsPanelsConfig:
    """Validate the PHYSICS_PANELS dictionary structure."""

    def test_all_params_reference_known_sections(self):
        known_sections = set(COMMON_PARAMS.keys())
        for pid, panel in PHYSICS_PANELS.items():
            for param, section in panel["params"].items():
                assert section in known_sections, (
                    f"Panel {pid}, param {param} references unknown " f"section '{section}'"
                )

    def test_dedicated_sections_exist_in_common_params(self):
        for pid, panel in PHYSICS_PANELS.items():
            dedicated = panel.get("section")
            if dedicated:
                assert dedicated in COMMON_PARAMS, (
                    f"Panel {pid} has dedicated section '{dedicated}' " f"not in COMMON_PARAMS"
                )

    def test_assimilation_panel_registry_is_composite(self):
        """No 1:1 registered params and no dedicated section: the old
        registry wrote a $nduge section the core hard-rejects."""
        from shyfem_ui.pages.physics import PHYSICS_PANELS

        panel = PHYSICS_PANELS["assimilation"]
        assert panel["params"] == {}
        assert "section" not in panel


class TestPhysicsIntegration:
    """End-to-end: parse STR -> extract panel params -> modify -> serialize -> re-parse."""

    def test_full_roundtrip(self):
        content = """$para
        idt = 300
        ireib = 5
        czdef = 2.5e-3
        iturb = 1
        ibarcl = 1
$end
$lagrg
        ilagr = 2
        nbdy = 100
$end
"""
        parsed = StrParser.parse(content)

        friction = build_panel_params(parsed, "friction")
        assert friction["ireib"] == 5

        lagr = build_panel_params(parsed, "lagrangian")
        # ilagr lives in $lagrg, the panel's dedicated section
        assert lagr["ilagr"] == 2
        # nbdy comes from the dedicated "lagrg" section
        assert lagr["nbdy"] == 100

        # Modify a value
        parsed.set_param("para", "ireib", 6)
        generated = StrParser.generate(parsed)
        reparsed = StrParser.parse(generated)
        assert reparsed.get_param("para", "ireib") == 6
        assert reparsed.get_param("para", "iturb") == 1
        assert reparsed.get_param("lagrg", "nbdy") == 100

    def test_roundtrip_preserves_floats(self):
        content = "$para\n    czdef = 0.0025\n    coumax = 1.5\n$end\n"
        parsed = StrParser.parse(content)
        params = build_panel_params(parsed, "friction")
        assert params["czdef"] == pytest.approx(0.0025)

        parsed.set_param("para", "czdef", 0.003)
        generated = StrParser.generate(parsed)
        reparsed = StrParser.parse(generated)
        assert reparsed.get_param("para", "czdef") == pytest.approx(0.003)

    def test_roundtrip_multiple_panels(self):
        content = """$para
        iturb = 3
        iheat = 2
        ibarcl = 3
$end
$waves
        iwave = 1
$end
"""
        parsed = StrParser.parse(content)

        turb = build_panel_params(parsed, "turbulence")
        assert turb["iturb"] == 3

        heat = build_panel_params(parsed, "heat")
        assert heat["iheat"] == 2

        ts = build_panel_params(parsed, "temperature_salinity")
        assert ts["ibarcl"] == 3

        waves = build_panel_params(parsed, "waves")
        assert waves["iwave"] == 1

    def test_set_param_creates_section_if_missing(self):
        sf = StrFile()
        sf.set_param("lagrg", "nbdy", 50)
        assert sf.get_param("lagrg", "nbdy") == 50

        generated = StrParser.generate(sf)
        reparsed = StrParser.parse(generated)
        assert reparsed.get_param("lagrg", "nbdy") == 50

    def test_collect_remap_ids_are_valid(self):
        """Verify the remapped input IDs point to valid params."""
        remap = {
            "idtcon_out": ("para", "idtcon"),
            "icon_av_out": ("para", "icon_av"),
        }
        for input_id, (section, param) in remap.items():
            assert section in COMMON_PARAMS, (
                f"Remap {input_id} -> {section}.{param}: " f"section not in COMMON_PARAMS"
            )
            assert param in COMMON_PARAMS[section], (
                f"Remap {input_id} -> {section}.{param}: " f"param not in COMMON_PARAMS[{section}]"
            )


class TestWindPanel:
    def test_panel_exists(self):
        assert "wind" in PHYSICS_PANELS

    def test_wind_params(self):
        params = PHYSICS_PANELS["wind"]["params"]
        for p in ("iwtype", "dragco", "wsmax", "rfact"):
            assert p in params

    def test_rfact_is_the_rain_factor(self):
        """rfact converts the rain data to mm/day (meteo_forcing.f90,
        meteo_set_rain_data): it is not a wind setting, whatever panel shows it."""
        import inspect
        import re

        from shyfem_ui.pages import physics

        desc = COMMON_PARAMS["para"]["rfact"][0].lower()
        assert "rain" in desc and "wind" not in desc, desc
        m = re.search(r'input_numeric\(\s*"rfact",\s*"([^"]*)"', inspect.getsource(physics))
        assert m, "the rfact input of the physics page was not found"
        label = m.group(1).lower()
        assert "rain" in label and "wind" not in label, label

    def test_build_wind_defaults(self):
        result = build_panel_params(StrFile(), "wind")
        assert result["dragco"] == 2.5e-3
        assert result["wsmax"] == 50.0


class TestInputFilesPanel:
    def test_panel_exists(self):
        assert "input_files" in PHYSICS_PANELS

    def test_has_name_section(self):
        assert PHYSICS_PANELS["input_files"].get("section") == "name"

    def test_build_includes_name_params(self):
        result = build_panel_params(StrFile(), "input_files")
        assert "wind" in result
        assert "restrt" in result


class TestAdvancedHydroPanel:
    def test_panel_exists(self):
        assert "advanced_hydro" in PHYSICS_PANELS

    def test_semi_implicit_params(self):
        params = PHYSICS_PANELS["advanced_hydro"]["params"]
        for p in ("azpar", "ampar", "afpar", "atpar", "adpar", "aapar"):
            assert p in params

    def test_depth_params(self):
        params = PHYSICS_PANELS["advanced_hydro"]["params"]
        for p in ("href", "hmin", "hmax"):
            assert p in params

    def test_build_defaults(self):
        result = build_panel_params(StrFile(), "advanced_hydro")
        assert result["azpar"] == 0.5
        assert result["href"] == 0.0


class TestWrtPanel:
    def test_panel_exists(self):
        assert "renewal_time" in PHYSICS_PANELS

    def test_has_wrt_section(self):
        assert PHYSICS_PANELS["renewal_time"].get("section") == "wrt"

    def test_wrt_in_common(self):
        assert "wrt" in COMMON_PARAMS
        for p in ("idtwrt", "c0", "iaout", "percmin", "iret"):
            assert p in COMMON_PARAMS["wrt"]

    def test_build_defaults(self):
        result = build_panel_params(StrFile(), "renewal_time")
        assert result["idtwrt"] == -1
        assert result["c0"] == 1.0


class TestEcologyExpanded:
    def test_ecology_has_bfmsc_section(self):
        assert PHYSICS_PANELS["ecology"].get("section") == "bfmsc"

    def test_build_has_bfm(self):
        result = build_panel_params(StrFile(), "ecology")
        assert "ibfm" in result


class TestLagrangianConnectivity:
    def test_connectivity_params(self):
        params = PHYSICS_PANELS["lagrangian"]["params"]
        for p in ("icnn", "radcnn", "ppscnn", "pldcnn"):
            assert p in params

    def test_build_has_connectivity(self):
        result = build_panel_params(StrFile(), "lagrangian")
        assert "icnn" in result


class TestNonhydPanel:
    def test_panel_exists(self):
        assert "nonhydrostatic" in PHYSICS_PANELS

    def test_has_nonhyd_section(self):
        assert PHYSICS_PANELS["nonhydrostatic"].get("section") == "nonhyd"

    def test_nonhyd_in_common(self):
        assert "nonhyd" in COMMON_PARAMS
        assert "inohyd" in COMMON_PARAMS["nonhyd"]

    def test_build_defaults(self):
        result = build_panel_params(StrFile(), "nonhydrostatic")
        assert result["inohyd"] == 0


class TestPhysicalConstants:
    def test_constants_in_common(self):
        for p in ("rowass", "roluft"):
            assert p in COMMON_PARAMS["para"]

    def test_constants_in_advanced_hydro(self):
        params = PHYSICS_PANELS["advanced_hydro"]["params"]
        assert "rowass" in params
        assert "roluft" in params

    def test_build_has_constants(self):
        result = build_panel_params(StrFile(), "advanced_hydro")
        assert result["rowass"] == 1025.0
        assert result["roluft"] == 1.225


class TestAssimilApplyErrors:
    """_assimil_apply must notify-and-fail, never keep-old-value silently:
    a save whose STR differs from the panel state is the top-severity
    failure class for this codebase (run completes with parameters the
    user never saw)."""

    def _assim_sf(self):
        return StrParser.parse(
            "$para\n        ibarcl = 3\n$end\n\n"
            "$assimil7\n"
            "        nobs = 2\n"
            "        ivar = 12\n"
            "        mode = 1\n"
            "        tau = 1800.\n"
            "        corlength = 2000.\n"
            "        sigobs = 0.1\n"
            "        sigback = 1.0\n"
            "        filecoords = 'mm_assim_coords.dat'\n"
            "        fileobs = 'mm_assim_obs.dat'\n"
            "$end\n"
        )

    def _valid_values(self):
        return {
            "nobs": 1,
            "mode": 0,
            "tau": 1800.0,
            "corlength": 2000.0,
            "sigobs": 0.1,
            "sigback": 1.0,
            "filecoords": "coords.dat",
            "fileobs": "obs.dat",
        }

    def test_valid_apply_returns_name_and_no_errors(self):
        from shyfem_ui.pages.physics import _assimil_apply

        sf = StrFile()
        name, errors = _assimil_apply(sf, 12, 1, True, self._valid_values())
        assert name == "assimil1"
        assert errors == []
        assert sf.get_param("assimil1", "nobs") == 1

    def test_invalid_file_field_is_error_and_nothing_written(self):
        from shyfem_ui.pages.physics import _assimil_apply

        sf = StrFile()
        vals = self._valid_values()
        vals["filecoords"] = "evil'\n$end\n$para"
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert any("filecoords" in e for e in errors)
        # no partial section may be created on error
        assert sf.get_section_names() == []

    def test_cleared_file_field_is_error_when_enabled(self):
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._assim_sf()
        vals = self._valid_values()
        vals["fileobs"] = ""
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert any("fileobs" in e for e in errors)
        # old value untouched, no partial write of the good fields
        assert sf.get_param("assimil7", "fileobs") == "mm_assim_obs.dat"
        assert sf.sections["assimil7"]._modified_params == set()

    def test_nobs_zero_when_enabled_is_error(self):
        # Re-enabling a block disabled via the checkbox prefills nobs with
        # the stored 0; writing it through would silently disable
        # assimilation while the UI shows it on.
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._assim_sf()
        vals = self._valid_values()
        vals["nobs"] = 0
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert any("nobs" in e for e in errors)
        assert sf.get_param("assimil7", "nobs") == 2  # untouched

    def test_unparseable_and_nonfinite_numerics_are_errors(self):
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._assim_sf()
        vals = self._valid_values()
        vals["corlength"] = "abc"
        vals["tau"] = "inf"
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert any("corlength" in e for e in errors)
        assert any("tau" in e for e in errors)
        assert sf.sections["assimil7"]._modified_params == set()

    def test_mode0_with_zero_tau_is_error(self):
        # The core error-stops MID-RUN on mode=0 with tau<=0
        # (assimil.f90) — potentially hours into a simulation.
        from shyfem_ui.pages.physics import _assimil_apply

        sf = StrFile()
        vals = self._valid_values()
        vals["mode"] = 0
        vals["tau"] = 0.0
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert any("tau" in e for e in errors)
        assert sf.get_section_names() == []

    def test_new_section_missing_required_numeric_is_error(self):
        from shyfem_ui.pages.physics import _assimil_apply

        sf = StrFile()
        vals = self._valid_values()
        del vals["corlength"]  # input absent AND no raw line to fall back on
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert any("corlength" in e for e in errors)
        assert sf.get_section_names() == []

    def test_existing_section_absent_field_keeps_raw_line_no_error(self):
        # The array-note case: no input was created, the section's raw
        # line must survive and satisfy the required-field check.
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._assim_sf()
        vals = self._valid_values()
        del vals["corlength"]
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert errors == []
        assert sf.get_param("assimil7", "corlength") == 2000.0

    def test_cleared_optional_numeric_stages_zero(self):
        # Optional tuning (maxlength/layer/vcorlength) cleared in the UI
        # means "unset" -> explicit 0, the core default.
        from shyfem_ui.pages.physics import _assimil_apply

        sf = self._assim_sf()
        vals = self._valid_values()
        vals["mode"] = 1  # tau not required in direct-insertion mode
        vals["tau"] = ""
        vals["vcorlength"] = ""
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert errors == []
        assert sf.get_param("assimil7", "vcorlength") == 0.0
        assert sf.get_param("assimil7", "tau") == 0.0

    def test_nonintegral_value_for_an_int_field_is_rejected(self):
        # int(float("2.7")) used to store 2 with no feedback: the run then
        # assimilates a different number of stations than the user typed.
        from shyfem_ui.pages.physics import _assimil_apply

        sf = StrFile()
        vals = self._valid_values()
        vals["nobs"] = "2.7"
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert any("nobs" in e for e in errors), errors
        assert sf.get_section_names() == []

    def test_integral_int_field_values_still_accepted(self):
        from shyfem_ui.pages.physics import _assimil_apply

        for raw, expected in (("2", 2), ("2.0", 2), (3, 3), (3.0, 3)):
            sf = StrFile()
            vals = self._valid_values()
            vals["nobs"] = raw
            name, errors = _assimil_apply(sf, 12, 1, True, vals)
            assert errors == [], (raw, errors)
            assert sf.get_param("assimil1", "nobs") == expected
            assert isinstance(sf.get_param("assimil1", "nobs"), int)

    def test_defaults_are_core_safe(self):
        # A freshly enabled block saved with untouched defaults must not
        # produce a config the core rejects (the old tau=0 default
        # error-stopped mid-run in nudging mode).
        from shyfem_ui.pages.physics import _ASSIMIL_DEFAULTS, _assimil_apply

        assert _ASSIMIL_DEFAULTS["tau"] > 0
        sf = StrFile()
        vals = dict(_ASSIMIL_DEFAULTS)
        vals["filecoords"] = "coords.dat"
        vals["fileobs"] = "obs.dat"
        name, errors = _assimil_apply(sf, 12, 1, True, vals)
        assert errors == []

    def test_save_file_blocks_on_assimil_errors(self):
        # save_file must abort before StrParser.save when the panel
        # collection reports errors — the write must never happen.
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        save = src[src.index("def save_file") : src.index("def preview_str")]
        collect_pos = save.index("_collect_into_copy(")
        write_pos = save.index("StrParser.save")
        assert collect_pos < write_pos
        # Scope the span to THIS guard: the wider collect->write span also
        # contains the validate_str guard's return, so a deleted
        # panel_errors check would still find a `return` and pass.
        gate = save[save.index("if panel_errors", collect_pos) : save.index("validate_str(")]
        assert "return" in gate  # abort path between collect and write


class TestSaveIsolatesPartialState:
    """_collect_panel_values mutates the StrFile in place, so an aborted
    save (or a Preview) used to leave the shared model half-updated — the
    next successful save then persisted whatever the failure left behind.
    Collect into a copy and adopt it only once the write has happened."""

    def _save_src(self) -> str:
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        return src[src.index("def save_file") : src.index("def preview_str")]

    def test_collect_into_copy_leaves_the_shared_model_untouched(self):
        from shyfem_ui.pages import physics

        helper = getattr(physics, "_collect_into_copy", None)
        assert helper is not None, "save/preview must collect into a copy"
        sf = StrParser.parse("$para\n        idt = 300\n$end\n\n$nduge\n        nvars = 3\n$end\n")
        drawn = physics._PanelInputs(FakeInputs(values={"idt": 600}), frozenset({"idt"}))
        working, errors, purged = helper(drawn, sf)
        assert errors == []
        assert purged is True
        assert working.get_param("para", "idt") == 600
        assert sf.get_param("para", "idt") == 300, "shared model must not be touched"
        assert "nduge" in sf.sections, "the purge belongs to the copy until a write"

    def test_save_swaps_the_copy_in_only_after_the_write(self):
        save = self._save_src()
        assert "_collect_into_copy(" in save
        assert save.index("StrParser.save") < save.index("str_data.set(")

    def test_save_logs_the_traceback_of_an_unexpected_failure(self):
        save = self._save_src()
        catch_all = save[save.rindex("except Exception") :]
        assert "logger.exception" in catch_all, "a failed save must be diagnosable"

    def test_preview_does_not_mutate_the_shared_model(self):
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        preview = src[src.index("def preview_str") : src.index("def module_badges")]
        assert "_collect_into_copy(" in preview
        assert "str_data.set(" not in preview, "Preview writes nothing — it owns no state"


class TestPreviewGeneratesSafely:
    """_format_value raises ValueError for a value the core's reader could
    never read back (both quote characters, no escape mechanism). Preview
    called StrParser.generate bare inside a reactive effect, where an
    unhandled exception kills the session."""

    def _unwritable_sf(self) -> StrFile:
        sf = StrParser.parse("$name\n        wind = 'wind.txt'\n$end\n")
        sf.set_param("name", "wind", "a'b\"c.dat")  # only modified params are re-emitted
        return sf

    def test_generate_really_rejects_the_value(self):
        with pytest.raises(ValueError):
            StrParser.generate(self._unwritable_sf())

    def test_preview_content_reports_the_failure_instead_of_raising(self, caplog):
        from shyfem_ui.pages import physics

        helper = getattr(physics, "_preview_content", None)
        assert helper is not None, "preview must route generate through a guarded helper"
        with caplog.at_level(logging.ERROR, logger="shyfem_ui.pages.physics"):
            content, error = helper(self._unwritable_sf())
        assert content is None
        assert error and "wind" in error, error
        assert any(r.exc_info for r in caplog.records), "must log with a traceback"

    def test_preview_content_returns_the_str_when_writable(self):
        from shyfem_ui.pages import physics

        helper = getattr(physics, "_preview_content", None)
        assert helper is not None, "preview must route generate through a guarded helper"
        content, error = helper(StrParser.parse("$para\n        idt = 300\n$end\n"))
        assert error is None
        assert "$para" in content

    def test_unwritable_fields_names_the_offending_field(self):
        from shyfem_ui.pages import physics

        assert physics._unwritable_fields(self._unwritable_sf()) == ["$name wind"]
        assert physics._unwritable_fields(StrParser.parse("$para\n        idt = 300\n$end\n")) == []

    def test_save_error_message_names_the_offending_field(self):
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        save = src[src.index("def save_file") : src.index("def preview_str")]
        catch_all = save[save.rindex("except Exception") :]
        assert "_unwritable_fields(" in catch_all, "echoing the raw exception is not actionable"

    def test_preview_does_not_open_the_modal_on_a_failure(self):
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        preview = src[src.index("def preview_str") : src.index("def module_badges")]
        assert "_preview_content(" in preview
        assert "StrParser.generate(" not in preview, "generate must stay behind the guard"
        assert preview.index("return") < preview.index("ui.modal_show"), "abort before the modal"


class TestSaveValidationOrdering:
    def test_save_file_validates_before_write(self):
        """Error-level validate_str findings must block the write, not be
        reported after the invalid file is already on disk (mirrors the
        str_editor convention of validate-then-write)."""
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        save = src[src.index("def save_file") : src.index("def preview_str")]
        validate_pos = save.index("validate_str(")
        write_pos = save.index("StrParser.save")
        assert validate_pos < write_pos
        assert "return" in save[validate_pos:write_pos]  # errors abort the save


class TestModeOutOfRangeIsRepairable:
    """An out-of-range `mode` must not be silently coerced (L3) — but it
    must still be fixable from this page. The validator errors on it, and
    save_file aborts on any error-level finding, so rendering a bare note
    with no control leaves the user unable to save ANY panel edit while
    that value is in the file."""

    def _field(self, raw, is_array=False):
        from shyfem_ui.pages.physics import _assimil_mode_field

        return str(_assimil_mode_field("t", raw, is_array))

    def test_out_of_range_mode_still_offers_a_control(self):
        assert "assim_t_mode" in self._field(2), "the user must be able to correct it"

    def test_out_of_range_value_is_offered_and_preselected(self):
        # Preselecting the stored value keeps the no-silent-rewrite
        # guarantee: an untouched save writes back exactly what was there.
        html = self._field(2)
        assert 'value="2"' in html and "selected" in html

    def test_out_of_range_mode_is_labelled_invalid(self):
        assert "invalid" in self._field(2).lower()

    def test_valid_modes_are_selectable(self):
        html = self._field(2)
        assert 'value="0"' in html and 'value="1"' in html

    def test_in_range_mode_renders_normally(self):
        html = self._field(1)
        assert "assim_t_mode" in html and "invalid" not in html.lower()

    def test_per_station_array_still_renders_a_note(self):
        # A value list cannot be rewritten without clobbering station 1.
        assert "assim_t_mode" not in self._field(0, is_array=True)

    def test_unparseable_mode_still_renders_a_note(self):
        assert "assim_t_mode" not in self._field("abc")


class TestPurgeNdugeWithRepeats:
    """The core hard-stops on $nduge, so the purge must remove EVERY
    block. Once repeated sections stopped collapsing into one dict entry,
    deleting the bare name left any later block in the file — and the
    save still reported the section as removed, shipping a core-fatal STR.
    """

    _TWO = (
        "$para\n        idt = 300\n$end\n\n"
        "$nduge\n        nvars = 3\n$end\n\n"
        "$nduge\n        nvars = 4\n$end\n"
    )

    def test_every_nduge_block_is_removed(self):
        from shyfem_ui.pages.physics import _purge_nduge

        sf = StrParser.parse(self._TWO)
        assert _purge_nduge(sf) is True
        assert "$nduge" not in StrParser.generate(sf)

    def test_unrelated_repeated_sections_are_untouched(self):
        from shyfem_ui.pages.physics import _purge_nduge

        sf = StrParser.parse(
            self._TWO + "\n$color\n        colfil = 'a.dat'\n$end\n"
            "\n$color\n        colfil = 'b.dat'\n$end\n"
        )
        _purge_nduge(sf)
        out = StrParser.generate(sf)
        assert "a.dat" in out and "b.dat" in out
        assert "$nduge" not in out

    def test_single_nduge_still_removed(self):
        from shyfem_ui.pages.physics import _purge_nduge

        sf = StrParser.parse("$nduge\n        nvars = 3\n$end\n\n$para\n        idt = 300\n$end\n")
        assert _purge_nduge(sf) is True
        assert "$nduge" not in StrParser.generate(sf)

    def test_no_nduge_reports_nothing_purged(self):
        from shyfem_ui.pages.physics import _purge_nduge

        sf = StrParser.parse("$para\n        idt = 300\n$end\n")
        assert _purge_nduge(sf) is False


class TestListValuedParamRoundTrip:
    """`kbound` is an int_list in COMMON_PARAMS, and the parser now returns
    one. The boundary panel rendered it with `str(...)` -- "[1855, 1856]" in
    the field -- and the save read that text straight back: `int()`/`float()`
    both fail, so it became a *string*, and `_format_value` quotes a string
    that is not a bare number. The panel therefore rewrote

        kbound = 1855 1856   ->   kbound = '[1855, 1856]'

    which the core hard-stops on. Opening the panel and touching nothing
    must leave the file byte-identical."""

    _CONTENT = "$bound\n        kbound = 1855 1856 1882 1883\n        ibtyp = 1\n$end\n"

    def test_the_panel_shows_the_nodes_space_separated(self):
        from shyfem_ui.services.parser_str import format_param_display

        sf = StrParser.parse(self._CONTENT)
        params = build_panel_params(sf, "boundary")
        assert params["kbound"] == [1855, 1856, 1882, 1883]
        assert format_param_display(params["kbound"]) == "1855 1856 1882 1883"

    def test_the_boundary_panel_renders_kbound_through_the_shared_formatter(self):
        """Lock the render site: `str(params.get("kbound"...))` is the bug."""
        import inspect

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        assert 'format_param_display(params.get("kbound"' in src
        assert 'str(params.get("kbound"' not in src

    def test_an_untouched_node_list_field_leaves_the_file_unchanged(self):
        from shyfem_ui.services.parser_str import format_param_display

        sf = StrParser.parse(self._CONTENT)
        shown = format_param_display(build_panel_params(sf, "boundary")["kbound"])
        errors = collect_errors(FakeInputs({"kbound": shown, "ibtyp": "1"}), sf)
        assert errors == []
        out = StrParser.generate(sf)
        assert "'" not in out, out
        assert out == self._CONTENT, out

    # The Boundary panel refuses to save (an unnumbered $bound stops the
    # core), so an edited value run is exercised on $sedtr sedgrs.
    _SEDTR = "$sedtr\n        sedgrs = 0.1 0.2 0.3\n$end\n"

    def test_an_edited_value_run_field_saves_a_valid_run_of_numbers(self):
        sf = StrParser.parse(self._SEDTR)
        errors = collect_errors(FakeInputs({"sedgrs": "0.1 0.2 0.4"}), sf)
        assert errors == []
        out = StrParser.generate(sf)
        assert "sedgrs = 0.1 0.2 0.4" in out
        assert "'" not in out and "[" not in out
        assert StrParser.parse(out).get_param("sedtr", "sedgrs") == [0.1, 0.2, 0.4]

    def test_a_single_value_field_still_saves_as_a_scalar(self):
        sf = StrParser.parse("$sedtr\n        sedgrs = 0.1\n$end\n")
        assert collect_errors(FakeInputs({"sedgrs": "0.2"}), sf) == []
        assert StrParser.parse(StrParser.generate(sf)).get_param("sedtr", "sedgrs") == 0.2

    def test_text_fields_render_through_the_shared_formatter(self):
        """`str()` shows a value run as `[0.1, 0.2]`, which a save writes back."""
        import inspect

        from shyfem_ui.pages import physics

        assert "str(_shown(" not in inspect.getsource(physics)

    def test_a_non_numeric_multi_token_field_stays_a_quoted_string(self):
        """The list conversion must not swallow a genuine character value:
        a per-area array (`0.3, 0.25, 0.1`) has non-numeric tokens and a file
        name may hold spaces, so both stay strings and keep their quotes."""
        sf = StrParser.parse("$para\n        beachrate = 0.3\n$end\n")
        assert collect_errors(FakeInputs({"beachrate": "0.3, 0.25, 0.1"}), sf) == []
        out = StrParser.generate(sf)
        assert "beachrate = '0.3, 0.25, 0.1'" in out, out


class TestKeysTheModelDoesNotRead:
    """netcdf, tz, idtvol and bfmini are accepted by the model but not read
    (def_para.f90): netcdf = 1 still writes SHY files, tz changes nothing,
    idtvol writes no VOL file, bfmini is never opened. The UI must not
    present them as working settings."""

    def test_descriptions_say_not_read(self):
        for section, key in (
            ("para", "netcdf"),
            ("para", "tz"),
            ("para", "idtvol"),
            ("name", "bfmini"),
        ):
            desc = COMMON_PARAMS[section][key][0].lower()
            assert "not read" in desc, (key, desc)

    def test_volume_section_says_it_stops_the_run(self):
        """The STR editor offers COMMON_SECTIONS in its Insert Section menu;
        the model stops at start-up on a $volume section ("Cannot handle
        section : volume", exit 33)."""
        from shyfem_ui.services.parser_str import COMMON_SECTIONS

        desc = COMMON_SECTIONS["volume"].lower()
        assert "stops the run" in desc, desc

    def test_options_are_unchanged(self):
        """The options field is parsed (choices, range checks): only the
        descriptions change."""
        assert COMMON_PARAMS["para"]["netcdf"][1:] == ("int", 0, "", "0=Fortran, 1=NetCDF")
        assert COMMON_PARAMS["para"]["tz"][1:] == ("int", 0, "", "0=GMT, 1=MET, 2=MEST")
        assert COMMON_PARAMS["para"]["idtvol"][1:] == ("string", "0", "s", "")

    def test_physics_labels_say_not_read(self):
        import inspect
        import re

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        for widget, key in (
            ("input_numeric", "tz"),
            ("input_text", "idtvol"),
            ("_select", "netcdf"),
        ):
            m = re.search(rf'{widget}\(\s*"{key}",\s*"([^"]*)"', src)
            assert m, f"the {key} input of the physics page was not found"
            assert "not read" in m.group(1).lower(), (key, m.group(1))


class TestItmsedStartsTheModel:
    """itmsed is not only the start of the sediment output: sedi returns
    before doing anything until the first time step that ends at
    t >= itmsed (sedim_admin.f90; documented in #522). With itmsed = 3600 a
    reset at adjtime = 1800 never happens, one at 5400 does. The UI must not
    present itmsed as an output setting only. It gates the full sediment
    transport ($sedtr, isedi) only: the simple module of the same panel
    (issedi, simple_sedi.f90) starts at its first call whatever itmsed is,
    so the text names full sediment transport, not "sediment" alone."""

    def test_description_names_full_sediment_transport(self):
        desc = COMMON_PARAMS["sedtr"]["itmsed"][0].lower()
        assert "full sediment transport" in desc, desc
        assert "output" in desc, desc

    def test_options_are_unchanged(self):
        """Only the description changes; the rest is parsed."""
        assert COMMON_PARAMS["sedtr"]["itmsed"][1:] == ("int", -1, "s", "")

    def test_physics_label_names_full_sediment_transport(self):
        import inspect
        import re

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        m = re.search(r'input_text\(\s*"itmsed",\s*"([^"]*)"', src)
        assert m, "the itmsed input of the physics page was not found"
        assert "full sediment transport" in m.group(1).lower(), m.group(1)


class TestIdtsedBelongsToFullSedimentTransport:
    """idtsed is read only by full sediment transport (sedim_admin.f90,
    init_output_d('itmsed','idtsed',...)). The simple module of the same
    panel (issedi, simple_sedi.f90) takes its output interval from idtcon,
    so "Sediment output interval" alone could be read as covering it."""

    def test_description_names_full_sediment_transport(self):
        desc = COMMON_PARAMS["sedtr"]["idtsed"][0].lower()
        assert "full sediment transport" in desc, desc
        assert "output interval" in desc, desc

    def test_options_are_unchanged(self):
        """Only the description changes; the rest is parsed."""
        assert COMMON_PARAMS["sedtr"]["idtsed"][1:] == ("int", 0, "s", "")

    def test_physics_label_names_full_sediment_transport(self):
        import inspect
        import re

        from shyfem_ui.pages import physics

        src = inspect.getsource(physics)
        m = re.search(r'input_text\(\s*"idtsed",\s*"([^"]*)"', src)
        assert m, "the idtsed input of the physics page was not found"
        assert "full sediment transport" in m.group(1).lower(), m.group(1)
