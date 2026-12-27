"""Tests for STR cross-parameter validation."""

import re

import pytest

from shyfem_ui.services.str_validator import validate_str


class TestBasicValidation:
    """Core timing and required params."""

    def test_missing_itend_is_error(self):
        msgs = validate_str({"para": {"itanf": "0", "idt": "300"}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("itend" in m.message for m in errors)

    def test_missing_idt_is_error(self):
        msgs = validate_str({"para": {"itanf": "0", "itend": "86400"}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("idt" in m.message for m in errors)

    def test_valid_minimal_no_errors(self):
        msgs = validate_str({"para": {"itanf": "0", "itend": "86400", "idt": "300"}})
        errors = [m for m in msgs if m.level == "error"]
        assert len(errors) == 0

    def test_idt_zero_is_error(self):
        msgs = validate_str({"para": {"itanf": "0", "itend": "86400", "idt": "0"}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("idt" in m.message and "> 0" in m.message for m in errors)

    def test_itend_lte_itanf_is_error(self):
        msgs = validate_str({"para": {"itanf": "100", "itend": "50", "idt": "10"}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("itend" in m.message and "itanf" in m.message for m in errors)


class TestDependencyValidation:
    """Parameter dependency checks."""

    def test_iturb_gotm_needs_gotmpa_file(self):
        msgs = validate_str({"para": {"itanf": "0", "itend": "86400", "idt": "300", "iturb": 1}})
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("gotm" in m.message.lower() for m in warnings)

    def test_ibarcl_prognostic_needs_ts(self):
        msgs = validate_str(
            {
                "para": {
                    "itanf": "0",
                    "itend": "86400",
                    "idt": "300",
                    "ibarcl": 1,
                    "itemp": 0,
                    "isalt": 0,
                }
            }
        )
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("temp" in m.message.lower() or "salt" in m.message.lower() for m in warnings)

    def test_iheat_nonzero_needs_ibarcl(self):
        msgs = validate_str(
            {"para": {"itanf": "0", "itend": "86400", "idt": "300", "iheat": 3, "ibarcl": 0}}
        )
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("ibarcl" in m.message.lower() or "barcl" in m.message.lower() for m in warnings)

    def test_sediment_active_needs_sedtr(self):
        msgs = validate_str({"para": {"itanf": "0", "itend": "86400", "idt": "300", "issedi": 1}})
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("sedtr" in m.message.lower() or "isedi" in m.message.lower() for m in warnings)

    def test_lagrangian_active_needs_lagrg(self):
        msgs = validate_str({"para": {"itanf": "0", "itend": "86400", "idt": "300", "ilagr": 3}})
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("lagrg" in m.message.lower() for m in warnings)

    def test_no_false_positive_with_valid_gotm(self):
        msgs = validate_str(
            {
                "para": {"itanf": "0", "itend": "86400", "idt": "300", "iturb": 1},
                "name": {"gotmpa": "gotmturb.nml"},
            }
        )
        warnings = [m for m in msgs if m.level == "warning"]
        assert not any("gotm" in m.message.lower() for m in warnings)

    def test_no_false_positive_with_valid_sedtr(self):
        msgs = validate_str(
            {
                "para": {"itanf": "0", "itend": "86400", "idt": "300", "issedi": 1},
                "sedtr": {"isedi": 1},
            }
        )
        warnings = [m for m in msgs if m.level == "warning"]
        assert not any("sedtr" in m.message.lower() for m in warnings)


class TestRangeValidation:
    """Parameter range checks from Fortran source."""

    _VALID = {"itanf": "0", "itend": "86400", "idt": "300"}

    def test_iturb_invalid_value(self):
        msgs = validate_str({"para": {**self._VALID, "iturb": 7}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("iturb" in m.message for m in errors)

    def test_iturb_valid_values(self):
        for val in (0, 1, 2, 3):
            msgs = validate_str({"para": {**self._VALID, "iturb": val}})
            errors = [
                m
                for m in msgs
                if m.level == "error" and "iturb" in m.message and "invalid" in m.message
            ]
            assert len(errors) == 0, f"iturb={val} should be valid"

    def test_ibarcl_invalid_value(self):
        msgs = validate_str({"para": {**self._VALID, "ibarcl": 9}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("ibarcl" in m.message for m in errors)

    def test_iwave_invalid_value(self):
        msgs = validate_str({"para": self._VALID, "waves": {"iwave": 8}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("iwave=8 is invalid" in m.message for m in errors)

    def test_iwave_11_ww3_is_valid(self):
        """def_para.f90 lists iwave = 11 (WW3); a run with it ends normally."""
        msgs = validate_str({"para": self._VALID, "waves": {"iwave": 11}})
        assert [m for m in msgs if m.level == "error"] == []

    def test_itdrag_3_without_waves(self):
        msgs = validate_str({"para": {**self._VALID, "itdrag": 3}, "waves": {"iwave": 0}})
        errors = [m for m in msgs if m.level == "error"]
        assert any("itdrag" in m.message for m in errors)

    def test_itdrag_3_with_waves_ok(self):
        msgs = validate_str({"para": {**self._VALID, "itdrag": 3}, "waves": {"iwave": 2}})
        assert [m for m in msgs if m.level == "error"] == []

    @pytest.mark.parametrize("iwave", [2, 2.0, 5.0, 3.4])
    def test_itdrag_3_takes_a_wwmiii_mode_as_the_model_reads_it(self, iwave):
        """The model reads nint(iwave): 2.0 is mode 2, 3.4 is mode 3."""
        msgs = validate_str({"para": {**self._VALID, "itdrag": 3}, "waves": {"iwave": iwave}})
        assert [m for m in msgs if m.level == "error"] == []

    @pytest.mark.parametrize(
        "iwave, refused",
        [
            (6.0, True),
            (11.0, False),
            (2.0, False),
            (10.6, False),
            (10.4999999, False),
            (10.4, True),
            (1e39, True),
        ],
    )
    def test_an_iwave_written_as_a_real_is_judged_by_its_mode(self, iwave, refused):
        msgs = validate_str({"para": self._VALID, "waves": {"iwave": iwave}})
        assert any(m.param == "iwave" for m in msgs if m.level == "error") is refused

    @pytest.mark.parametrize("iwave", [0, 1, 1.0, "two"])
    def test_itdrag_3_below_wwmiii_is_refused(self, iwave):
        """iwave below 2 stops the model (waves_admin.f90:191)."""
        msgs = validate_str({"para": {**self._VALID, "itdrag": 3}, "waves": {"iwave": iwave}})
        assert any("itdrag=3" in m.message for m in msgs if m.level == "error")

    @pytest.mark.parametrize("iwave", [11, 11.0])
    def test_itdrag_3_with_ww3_is_a_warning(self, iwave):
        """WW3 never reads itdrag: the model runs, with a drag nothing updates."""
        msgs = validate_str({"para": {**self._VALID, "itdrag": 3}, "waves": {"iwave": iwave}})
        assert not [m for m in msgs if m.level == "error"]
        assert any("itdrag=3" in m.message for m in msgs if m.level == "warning")

    def test_itdrag_3_with_iwave_only_in_para_is_refused(self):
        """iwave in $para is not read as the wave mode (the core stops on it there)."""
        msgs = validate_str({"para": {**self._VALID, "itdrag": 3, "iwave": 2}})
        errors = [m.message for m in msgs if m.level == "error"]
        assert any("itdrag=3" in e for e in errors)
        assert any(e.startswith("iwave is in $para") for e in errors)

    @pytest.mark.parametrize("key", ["iwave", "dtwave", "idtwav", "itmwav"])
    def test_a_waves_key_in_para_is_an_error(self, key):
        """The core stops on these keys in $para ("nls_insert_variable: wrong section")."""
        msgs = validate_str({"para": {**self._VALID, key: 1}})
        errors = [m for m in msgs if m.level == "error" and m.param == key]
        assert len(errors) == 1
        assert "$waves" in errors[0].message

    def test_waves_keys_in_waves_are_not_errors(self):
        msgs = validate_str(
            {
                "para": self._VALID,
                "waves": {"iwave": 1, "dtwave": "5m", "idtwav": 0, "itmwav": "2009-01-01"},
            }
        )
        assert [m for m in msgs if m.level == "error"] == []

    @pytest.mark.parametrize("seed", [1, 0, -2147483647, 2147483647, 42])
    def test_lgrseed_in_range_is_accepted(self, seed):
        msgs = validate_str({"para": self._VALID, "lagrg": {"ilagr": 1, "lgrseed": seed}})
        assert not [m for m in msgs if m.param == "lgrseed"]

    @pytest.mark.parametrize("seed", ["inf", "-inf", "nan"])
    def test_lgrseed_non_finite_is_an_error_not_an_exception(self, seed):
        msgs = validate_str({"para": self._VALID, "lagrg": {"ilagr": 1, "lgrseed": seed}})
        errors = [m for m in msgs if m.level == "error" and m.param == "lgrseed"]
        assert len(errors) == 1

    @pytest.mark.parametrize("seed", ["1" * 400, 10**400, -(10**400)])
    def test_lgrseed_huge_integer_is_an_error_not_an_exception(self, seed):
        msgs = validate_str({"para": self._VALID, "lagrg": {"ilagr": 1, "lgrseed": seed}})
        # a 400-digit text also trips the 80-column STR line rule: count the range error only
        errors = [m for m in msgs if m.param == "lgrseed" and "is invalid" in m.message]
        assert len(errors) == 1

    @pytest.mark.parametrize("seed", ["abc", [1, 2], ["a", 2], "1 2", ""])
    def test_lgrseed_present_but_not_a_number_is_one_error(self, seed):
        msgs = validate_str({"para": self._VALID, "lagrg": {"ilagr": 1, "lgrseed": seed}})
        errors = [m for m in msgs if m.level == "error" and m.param == "lgrseed"]
        assert len(errors) == 1

    def test_lgrseed_absent_is_valid(self):
        msgs = validate_str({"para": self._VALID, "lagrg": {"ilagr": 1}})
        assert not [m for m in msgs if m.param == "lgrseed"]

    @pytest.mark.parametrize("seed", [2147483648, -2147483648, 1.5, 1e10])
    def test_lgrseed_out_of_range_or_fractional_is_rejected(self, seed):
        msgs = validate_str({"para": self._VALID, "lagrg": {"ilagr": 1, "lgrseed": seed}})
        errors = [m for m in msgs if m.level == "error" and m.param == "lgrseed"]
        assert len(errors) == 1


class TestLevelSystemValidation:
    """Level system consistency checks (initialize.f90:476-555)."""

    _VALID = {"itanf": "0", "itend": "86400", "idt": "300"}

    def test_dzreg_with_explicit_levels_is_error(self):
        msgs = validate_str(
            {
                "para": {**self._VALID, "dzreg": 5.0},
                "levels": {"_standalone": [1, 2, 5, 10]},
            }
        )
        errors = [m for m in msgs if m.level == "error"]
        assert any("dzreg" in m.message for m in errors)

    def test_nsigma_with_levels_needs_hsigma(self):
        msgs = validate_str(
            {
                "para": {**self._VALID, "nsigma": 5},
                "levels": {"_standalone": [10, 20, 50]},
            }
        )
        errors = [m for m in msgs if m.level == "error"]
        assert any("hsigma" in m.message for m in errors)

    def test_nsigma_with_levels_and_hsigma_ok(self):
        msgs = validate_str(
            {
                "para": {**self._VALID, "nsigma": 5, "hsigma": 10.0},
                "levels": {"_standalone": [10, 20, 50]},
            }
        )
        errors = [m for m in msgs if m.level == "error" and "hsigma" in m.message]
        assert len(errors) == 0

    def test_hybrid_nsigma_dzreg_without_hsigma(self):
        msgs = validate_str(
            {
                "para": {**self._VALID, "nsigma": 5, "dzreg": 2.0},
            }
        )
        errors = [m for m in msgs if m.level == "error"]
        assert any("hsigma" in m.message for m in errors)

    def test_hybrid_nsigma_dzreg_with_hsigma_ok(self):
        msgs = validate_str(
            {
                "para": {**self._VALID, "nsigma": 5, "dzreg": 2.0, "hsigma": 10.0},
            }
        )
        errors = [m for m in msgs if m.level == "error" and "hsigma" in m.message]
        assert len(errors) == 0

    def test_plain_dzreg_without_levels_ok(self):
        msgs = validate_str({"para": {**self._VALID, "dzreg": 5.0}})
        errors = [m for m in msgs if m.level == "error" and "dzreg" in m.message]
        assert len(errors) == 0


class TestGotmTurbulenceWarning:
    """GOTM without T/S gradients warning."""

    _VALID = {"itanf": "0", "itend": "86400", "idt": "300"}

    def test_gotm_without_ts_warns(self):
        msgs = validate_str({"para": {**self._VALID, "iturb": 1, "itemp": 0, "isalt": 0}})
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("gotm" in m.message.lower() or "gradient" in m.message.lower() for m in warnings)

    def test_gotm_with_temp_no_warning(self):
        msgs = validate_str(
            {
                "para": {**self._VALID, "iturb": 1, "itemp": 1, "isalt": 0},
                "name": {"gotmpa": "gotmturb.nml"},
            }
        )
        warnings = [m for m in msgs if m.level == "warning" and "gradient" in m.message.lower()]
        assert len(warnings) == 0


class TestPhysicalConstantsValidation:
    """Sanity checks for physical constants."""

    _VALID = {"itanf": "0", "itend": "86400", "idt": "300"}

    def test_normal_rowass_no_warning(self):
        msgs = validate_str({"para": {**self._VALID, "rowass": 1025.0}})
        warnings = [m for m in msgs if m.level == "warning" and "rowass" in m.message]
        assert len(warnings) == 0

    def test_extreme_rowass_warns(self):
        msgs = validate_str({"para": {**self._VALID, "rowass": 500.0}})
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("rowass" in m.message for m in warnings)

    def test_extreme_roluft_warns(self):
        msgs = validate_str({"para": {**self._VALID, "roluft": 50.0}})
        warnings = [m for m in msgs if m.level == "warning"]
        assert any("roluft" in m.message for m in warnings)

    def test_normal_roluft_no_warning(self):
        msgs = validate_str({"para": {**self._VALID, "roluft": 1.225}})
        warnings = [m for m in msgs if m.level == "warning" and "roluft" in m.message]
        assert len(warnings) == 0


class TestOutputConsistency:
    """Output interval vs active module checks."""

    _VALID = {"itanf": "0", "itend": "86400", "idt": "300"}

    def test_idtcon_without_scalars_info(self):
        msgs = validate_str({"para": {**self._VALID, "idtcon": 3600, "iconz": 0, "ibarcl": 0}})
        infos = [m for m in msgs if m.level == "info"]
        assert any("idtcon" in m.message for m in infos)

    def test_idtcon_with_tracers_no_info(self):
        msgs = validate_str({"para": {**self._VALID, "idtcon": 3600, "iconz": 1}})
        infos = [m for m in msgs if m.level == "info" and "idtcon" in m.message]
        assert len(infos) == 0

    def test_idtcon_with_baroclinic_no_info(self):
        msgs = validate_str({"para": {**self._VALID, "idtcon": 3600, "ibarcl": 1}})
        infos = [m for m in msgs if m.level == "info" and "idtcon" in m.message]
        assert len(infos) == 0


class TestQuotedTimingValues:
    """apply_quick_settings writes timing params QUOTED (e.g. "'0'"); the
    numeric sanity checks must still apply after stripping the quotes (M7)."""

    def test_quoted_zero_idt_is_caught(self):
        msgs = validate_str({"para": {"itend": "'100'", "idt": "'0'"}})
        assert any(m.param == "idt" and "> 0" in m.message for m in msgs)

    def test_quoted_negative_idt_is_caught(self):
        msgs = validate_str({"para": {"itend": "'100'", "idt": "'-5'"}})
        assert any(m.param == "idt" and "> 0" in m.message for m in msgs)

    def test_quoted_itend_le_itanf_is_caught(self):
        msgs = validate_str({"para": {"itanf": "'20'", "itend": "'10'", "idt": "'1'"}})
        assert any(m.param == "itend" and "itanf" in m.message for m in msgs)

    def test_quoted_valid_timing_has_no_timing_error(self):
        msgs = validate_str({"para": {"itanf": "'0'", "itend": "'100'", "idt": "'300'"}})
        timing_errs = [m for m in msgs if m.param in ("idt", "itend") and m.level == "error"]
        assert timing_errs == []


class TestParsedStrFileCompat:
    """validate_str must accept StrFile.sections (name -> StrSection
    dataclass) — the shape every page call site actually passes. It used
    to TypeError on it, making validation an app-wide no-op."""

    def _parse(self, text):
        from shyfem_ui.services.parser_str import StrParser

        return StrParser.parse(text)

    def test_accepts_parsed_sections_without_raising(self):
        sf = self._parse("$para\n        itanf = 0  itend = 86400  idt = 300\n$end\n")
        msgs = validate_str(sf.sections)
        assert [m for m in msgs if m.level == "error"] == []

    def test_parsed_missing_itend_is_error(self):
        sf = self._parse("$para\n        itanf = 0  idt = 300\n$end\n")
        msgs = validate_str(sf.sections)
        assert any("itend" in m.message for m in msgs if m.level == "error")

    def test_parsed_levels_section_detected_for_dzreg_conflict(self):
        # $levels holds raw lines only (no key=value params) — its presence
        # must still register for the dzreg-conflict rule.
        sf = self._parse(
            "$para\n        itend = 86400  idt = 300  dzreg = 2.\n$end\n\n"
            "$levels\n        2. 4. 6.\n$end\n"
        )
        msgs = validate_str(sf.sections)
        assert any("dzreg" in m.message for m in msgs if m.level == "error")


class TestAssimilValidation:
    """Rules for numbered $assimilN sections (assimil_admin.f90 /
    assimil.f90 acceptance checks + the silent ibarcl gate)."""

    _PARA = "$para\n        itend = 86400  idt = 300  ibarcl = 3{extra}\n$end\n\n"

    def _section(self, name="assimil1", files=True, **over):
        vals = {
            "ivar": 12,
            "nobs": 1,
            "mode": 0,
            "tau": 1800.0,
            "corlength": 2000.0,
            "sigobs": 0.1,
            "sigback": 1.0,
        }
        vals.update(over)
        body = "".join(f"        {k} = {v}\n" for k, v in vals.items() if v is not None)
        if files:
            body += "        filecoords = 'c.dat'\n        fileobs = 'o.dat'\n"
        return f"${name}\n{body}$end\n"

    def _msgs(self, sections_text, para_extra=""):
        from shyfem_ui.services.parser_str import StrParser

        text = self._PARA.format(extra=para_extra) + sections_text
        return validate_str(StrParser.parse(text).sections)

    def test_a_per_observation_array_is_accepted(self):
        """`corlength = 100. 200.` is one value per observation -- exactly what
        physics.py::_assimil_is_array renders as a legal array. Reading a run
        of numbers as a list (issue #86) must not turn that into an error: the
        validator would contradict the editor for a valid file."""
        msgs = self._msgs(self._section(nobs=2, corlength="100. 200.", sigobs="0.1 0.2"))
        assert [m for m in msgs if m.level == "error"] == []

    def test_a_non_positive_element_of_an_array_is_still_an_error(self):
        msgs = self._msgs(self._section(nobs=2, corlength="100. -5."))
        assert [m.param for m in msgs if m.level == "error"] == ["corlength"]
        assert "must be > 0" in next(m.message for m in msgs if m.param == "corlength")

    def test_a_non_numeric_array_element_is_an_error(self):
        msgs = self._msgs(self._section(corlength="'a b'"))
        assert [m.param for m in msgs if m.level == "error"] == ["corlength"]

    def test_an_empty_array_is_an_error(self):
        msgs = self._msgs(self._section(corlength="''"))
        assert [m.param for m in msgs if m.level == "error"] == ["corlength"]

    def test_a_list_valued_ivar_reports_instead_of_crashing(self):
        """`ivar = 12 13` is malformed, but it reached `ivar in seen_ivars`
        and raised TypeError: unhashable type: 'list' -- a traceback where the
        user needs a message."""
        msgs = self._msgs(self._section(ivar="12 13"))
        errors = [m for m in msgs if m.level == "error"]
        assert any(m.param == "ivar" for m in errors)
        assert any("not a number" in m.message for m in errors)

    def test_valid_section_has_no_assimil_errors(self):
        msgs = self._msgs(self._section())
        assert [m for m in msgs if m.level == "error"] == []

    def test_mode1_without_tau_is_not_an_error(self):
        # tau is only consumed in nudging mode (mode=0); direct insertion
        # (mode=1) must not demand it (assimil.f90:350-354).
        msgs = self._msgs(self._section(mode=1, tau=0.0))
        assert [m for m in msgs if m.level == "error"] == []

    def test_unnumbered_assimil_section_is_error(self):
        # read_assimil error-stops on num <= 0: plain $assimil is fatal.
        msgs = self._msgs(self._section(name="assimil"))
        assert any("assimil" in m.message and m.level == "error" for m in msgs)

    def test_assimil0_is_error(self):
        msgs = self._msgs(self._section(name="assimil0"))
        assert any(m.level == "error" and "assimil0" in m.message for m in msgs)

    def test_ibarcl_zero_with_enabled_assimil_is_error(self):
        # ibarcl<=0 -> barocl() never runs -> assimil_ts never called:
        # the run completes with NO assimilation and no warning.
        msgs = self._msgs(self._section(), para_extra="")
        # rebuild with ibarcl = 0
        from shyfem_ui.services.parser_str import StrParser

        text = "$para\n        itend = 86400  idt = 300  ibarcl = 0\n$end\n\n" + self._section()
        msgs = validate_str(StrParser.parse(text).sections)
        assert any("ibarcl" in m.message and m.level == "error" for m in msgs)

    def test_mode0_with_zero_tau_is_error(self):
        # core error-stops MID-RUN at the first observation time.
        msgs = self._msgs(self._section(tau=0.0))
        assert any("tau" in m.message and m.level == "error" for m in msgs)

    def test_missing_files_is_error(self):
        msgs = self._msgs(self._section(files=False))
        errs = [m.message for m in msgs if m.level == "error"]
        assert any("filecoords" in e for e in errs)
        assert any("fileobs" in e for e in errs)

    def test_nonpositive_tuning_params_are_errors(self):
        msgs = self._msgs(self._section(corlength=0.0, sigobs=0.0, sigback=0.0))
        errs = [m.message for m in msgs if m.level == "error"]
        for p in ("corlength", "sigobs", "sigback"):
            assert any(p in e for e in errs), p

    def test_invalid_mode_is_error(self):
        msgs = self._msgs(self._section(mode=2))
        assert any("mode" in m.message and m.level == "error" for m in msgs)

    def test_missing_ivar_is_error(self):
        msgs = self._msgs(self._section(ivar=None))
        assert any("ivar" in m.message and m.level == "error" for m in msgs)

    def test_nobs_zero_is_info_not_error_and_skips_required_checks(self):
        # nobs = 0 is the UI's disable convention: the core skips the
        # section with a log line. Missing files/tuning must NOT error,
        # and neither must ibarcl = 0 — nothing will run anyway.
        from shyfem_ui.services.parser_str import StrParser

        text = "$para\n        itend = 86400  idt = 300  ibarcl = 0\n$end\n\n" + self._section(
            nobs=0, files=False, corlength=0.0
        )
        msgs = validate_str(StrParser.parse(text).sections)
        assert [m for m in msgs if m.level == "error"] == []
        assert any("nobs" in m.message and m.level == "info" for m in msgs)

    def test_duplicate_ivar_across_sections_is_error(self):
        two = self._section(name="assimil1") + "\n" + self._section(name="assimil2")
        msgs = self._msgs(two)
        assert any("ivar" in m.message and m.level == "error" for m in msgs)

    def test_ivar12_with_itemp_zero_is_error(self):
        msgs = self._msgs(self._section(), para_extra="  itemp = 0")
        assert any("itemp" in m.message and m.level == "error" for m in msgs)

    def test_ivar11_with_isalt_zero_is_error(self):
        msgs = self._msgs(self._section(ivar=11), para_extra="  isalt = 0")
        assert any("isalt" in m.message and m.level == "error" for m in msgs)


class TestDurationStringRobustness:
    """idt*/output-interval params legitimately hold quoted duration
    strings ('1h', '30m') — the documented STR format used by 9 of the
    mar_menor files and 5 templates. Comparisons like `idtcon > 0` must
    not TypeError on them: a validator crash re-creates the app-wide
    no-op this branch removes (save misreported, run gate bypassed,
    ensemble submit dead)."""

    def _parse(self, text):
        from shyfem_ui.services.parser_str import StrParser

        return StrParser.parse(text)

    def test_duration_string_idtcon_does_not_crash(self):
        sf = self._parse(
            "$para\n"
            "        itanf = 0  itend = 86400  idt = 300\n"
            "        idtcon = '1h'\n"
            "$end\n"
        )
        msgs = validate_str(sf.sections)  # must not raise
        assert [m for m in msgs if m.level == "error"] == []

    def test_string_values_in_guarded_params_do_not_crash(self):
        # Every param compared with > 0 must survive a string value.
        sf = self._parse(
            "$para\n"
            "        itanf = 0  itend = 86400  idt = 300\n"
            "        iheat = '1h'  ilagr = 'x'  iconz = 'y'\n"
            "        nsigma = 'a'  dzreg = 'b'  hsigma = 'c'\n"
            "$end\n"
        )
        validate_str(sf.sections)  # must not raise


class TestAssimilMissingRequiredIdentity:
    """The core defaults nobs and ivar to -1 and error-stops on either
    being unset (assimil_admin.f90:349) — BEFORE the nobs=0 skip. A
    missing nobs must not be reported as a benign 'disabled' info."""

    def _msgs(self, section_text):
        from shyfem_ui.services.parser_str import StrParser

        text = "$para\n        itend = 86400  idt = 300  ibarcl = 3\n$end\n\n" + section_text
        return validate_str(StrParser.parse(text).sections)

    def test_missing_nobs_is_error_not_disabled_info(self):
        msgs = self._msgs("$assimil1\n        ivar = 12\n        mode = 1\n$end\n")
        assert any("nobs" in m.message and m.level == "error" for m in msgs)
        assert not any("disabled" in m.message for m in msgs)

    def test_nobs_zero_without_ivar_is_error(self):
        msgs = self._msgs("$assimil1\n        nobs = 0\n$end\n")
        assert any("ivar" in m.message and m.level == "error" for m in msgs)

    def test_nobs_zero_with_ivar_still_benign_info(self):
        msgs = self._msgs("$assimil1\n        nobs = 0\n        ivar = 12\n$end\n")
        assert [m for m in msgs if m.level == "error"] == []
        assert any("disabled" in m.message and m.level == "info" for m in msgs)


class TestMessageParamIsParameterName:
    """`ValidationMessage.param` is the field-highlighting key: every rule
    must name a PARAMETER. `_validate_assimil` set it to the SECTION name
    ("assimil1"), which would highlight a field that does not exist. The
    section stays named in the message text."""

    _SECTION_NAME = re.compile(r"^assimil\d*$")

    def _msgs(self, section_text, para_extra=""):
        from shyfem_ui.services.parser_str import StrParser

        text = f"$para\n        itend = 86400  idt = 300  ibarcl = 3{para_extra}\n$end\n\n"
        return validate_str(StrParser.parse(text + section_text).sections)

    def _section(self, name="assimil1", files=True, **over):
        vals = {
            "ivar": 12,
            "nobs": 1,
            "mode": 0,
            "tau": 1800.0,
            "corlength": 2000.0,
            "sigobs": 0.1,
            "sigback": 1.0,
        }
        vals.update(over)
        body = "".join(f"        {k} = {v}\n" for k, v in vals.items() if v is not None)
        if files:
            body += "        filecoords = 'c.dat'\n        fileobs = 'o.dat'\n"
        return f"${name}\n{body}$end\n"

    def _params_of(self, msgs, needle):
        return [m.param for m in msgs if needle in m.message]

    def test_no_message_carries_a_section_name_in_param(self):
        # One file tripping most assimil rules at once.
        msgs = self._msgs(
            self._section(tau=0.0, corlength=0.0, sigobs=0.0, sigback=0.0, files=False)
            + "\n"
            + self._section(name="assimil2", mode=5)
            + "\n"
            + self._section(name="assimil3", nobs=0, files=False)
        )
        offenders = [(m.param, m.message) for m in msgs if self._SECTION_NAME.match(m.param)]
        assert offenders == []

    def test_missing_nobs_error_names_nobs(self):
        msgs = self._msgs("$assimil1\n        ivar = 12\n        mode = 1\n$end\n")
        assert self._params_of(msgs, "nobs is required") == ["nobs"]

    def test_disabled_info_names_nobs(self):
        msgs = self._msgs(self._section(nobs=0, files=False))
        assert self._params_of(msgs, "is disabled") == ["nobs"]

    def test_tau_error_names_tau(self):
        msgs = self._msgs(self._section(tau=0.0))
        assert self._params_of(msgs, "tau must be > 0") == ["tau"]

    def test_mode_error_names_mode(self):
        msgs = self._msgs(self._section(mode=2))
        assert self._params_of(msgs, "is invalid — 0 (nudging)") == ["mode"]

    def test_tuning_errors_name_their_own_param(self):
        msgs = self._msgs(self._section(corlength=0.0, sigobs=0.0, sigback=0.0))
        for p in ("corlength", "sigobs", "sigback"):
            assert self._params_of(msgs, f"{p} must be > 0") == [p], p

    def test_file_errors_name_their_own_param(self):
        msgs = self._msgs(self._section(files=False))
        for p in ("filecoords", "fileobs"):
            assert self._params_of(msgs, f"{p} is required") == [p], p

    def test_ivar_errors_name_ivar(self):
        missing = self._msgs("$assimil1\n        nobs = 1\n        mode = 1\n$end\n")
        assert self._params_of(missing, "ivar is required in") == ["ivar"]
        dup = self._msgs(self._section() + "\n" + self._section(name="assimil2"))
        assert self._params_of(dup, "duplicates") == ["ivar"]

    def test_scalar_gate_errors_name_ivar(self):
        # ivar is the param the user must change; itemp/isalt live in $para.
        temp = self._msgs(self._section(), para_extra="  itemp = 0")
        assert self._params_of(temp, "itemp = 0") == ["ivar"]
        salt = self._msgs(self._section(ivar=11), para_extra="  isalt = 0")
        assert self._params_of(salt, "isalt = 0") == ["ivar"]

    def test_section_identity_errors_carry_no_param(self):
        # Nothing to highlight: the section name itself is the mistake.
        for name in ("assimil", "assimil0"):
            msgs = self._msgs(self._section(name=name))
            errs = [m for m in msgs if m.level == "error" and name in m.message]
            assert errs, name
            assert all(m.param == "" for m in errs), (name, [m.param for m in errs])


class TestLineLengthCap:
    """nls.f90:398 error-stops on any STR line with len_trim > 80. The
    editor writes a character value as `        {key} = '{value}'`
    (8-space indent, parser_str._generate_section), so a long
    filecoords/fileobs path makes the saved STR fatal at read time."""

    _PARA = "$para\n        itend = 86400  idt = 300  ibarcl = 3\n$end\n\n"

    def _path(self, total_len, tail=".dat"):
        head = "INPUT/"
        p = head + "o" * (total_len - len(head) - len(tail)) + tail
        assert len(p) == total_len
        return p

    def _assimil(self, filecoords):
        return (
            "$assimil1\n"
            "        ivar = 12  nobs = 1  mode = 0  tau = 1800.\n"
            "        corlength = 2000.  sigobs = 0.1  sigback = 1.\n"
            f"        filecoords = '{filecoords}'\n"
            "        fileobs = 'o.dat'\n"
            "$end\n"
        )

    def _msgs(self, section_text):
        from shyfem_ui.services.parser_str import StrParser

        return validate_str(StrParser.parse(self._PARA + section_text).sections)

    def _too_long(self, msgs):
        return [m for m in msgs if m.level == "error" and "80" in m.message]

    def test_path_at_the_80_char_boundary_passes(self):
        # 8 indent + len('filecoords') + len(' = ') + len("'path'") == 80
        path = self._path(57)
        assert len(f"        filecoords = '{path}'") == 80
        msgs = self._msgs(self._assimil(path))
        assert self._too_long(msgs) == []
        assert [m for m in msgs if m.level == "error"] == []

    def test_path_one_char_over_the_boundary_is_error(self):
        path = self._path(58)
        assert len(f"        filecoords = '{path}'") == 81
        msgs = self._msgs(self._assimil(path))
        errs = self._too_long(msgs)
        assert len(errs) == 1, [(m.param, m.message) for m in msgs]
        assert errs[0].param == "filecoords"
        assert "assimil1" in errs[0].message

    def test_long_path_outside_assimil_is_error(self):
        # The cap is on the line, not on the section: $name paths and
        # $boundN forcing files hit it exactly the same way.
        long_path = self._path(70)
        msgs = self._msgs(f"$name\n        wind = '{long_path}'\n$end\n")
        errs = self._too_long(msgs)
        assert len(errs) == 1, [(m.param, m.message) for m in msgs]
        assert errs[0].param == "wind"

    def test_already_quoted_value_is_not_double_counted(self):
        # apply_quick_settings stores values with their quotes; _format_value
        # emits those as-is, so the rule must not add a second pair.
        value = "'" + "o" * 63 + "'"
        assert len(f"        wind = {value}") == 80
        msgs = validate_str(
            {"para": {"itend": "86400", "idt": "300"}, "name": {"wind": value}},
        )
        assert self._too_long(msgs) == []

    def test_short_paths_produce_no_finding(self):
        msgs = self._msgs(self._assimil("INPUT/assim_coords.dat"))
        assert [m for m in msgs if m.level == "error"] == []

    def test_non_string_params_do_not_crash(self):
        # $extra/$title park a list of dicts under '_standalone'; numeric
        # params have no length at all. Neither may reach the rule.
        msgs = validate_str(
            {
                "para": {"itend": "86400", "idt": "300", "dragco": 2.5e-3, "ilin": 1},
                "extra": {"_standalone": [{"id": 1, "description": "output node 1"}]},
            }
        )
        assert self._too_long(msgs) == []


class TestLineLengthUsesRealIndent:
    """The 80-char rule must measure what is actually emitted, not assume
    the 8-space indent this repo's generator uses for NEW params. Across
    the repo's STR files, `key = value` lines are indented 1 space 432
    times and 7 spaces 48 times — over-estimating there turns a legal,
    currently-running model into one that cannot be saved OR launched
    (physics save, ensemble submit and run submit all abort on an
    error-level message)."""

    def _sf(self, indent, quoted=True):
        from shyfem_ui.services.parser_str import StrParser

        pad = " " * indent
        overhead = indent + len("wind") + len(" = ") + (2 if quoted else 0)
        path = "I" * (80 - overhead)
        value = f"'{path}'" if quoted else path
        line = f"{pad}wind = {value}"
        assert len(line) == 80, len(line)
        return StrParser.parse(
            f"$para\n        itend = 86400  idt = 300\n$end\n\n$name\n{line}\n$end\n"
        )

    def _too_long(self, sf):
        return [m for m in validate_str(sf.sections) if "80" in m.message]

    def test_exactly_80_at_one_space_indent_is_not_flagged(self):
        assert self._too_long(self._sf(1)) == []

    def test_exactly_80_at_seven_space_indent_is_not_flagged(self):
        assert self._too_long(self._sf(7)) == []

    def test_exactly_80_unquoted_value_is_not_flagged(self):
        assert self._too_long(self._sf(1, quoted=False)) == []

    def test_over_80_at_one_space_indent_is_still_flagged(self):
        from shyfem_ui.services.parser_str import StrParser

        path = "I" * 80
        sf = StrParser.parse(
            f"$para\n        itend = 86400  idt = 300\n$end\n\n$name\n wind = '{path}'\n$end\n"
        )
        assert len(self._too_long(sf)) == 1

    def test_new_param_with_no_raw_line_uses_the_generator_indent(self):
        # A param the UI adds has no raw line; _generate_section writes it
        # with an 8-space indent, so that is the right shape to measure.
        from shyfem_ui.services.parser_str import StrParser

        sf = StrParser.parse("$para\n        itend = 86400  idt = 300\n$end\n")
        sf.set_param("name", "wind", "'" + "I" * 64 + "'")
        emitted = [line for line in StrParser.generate(sf).splitlines() if "wind" in line][0]
        assert len(emitted) == 81, len(emitted)
        assert len(self._too_long(sf)) == 1
