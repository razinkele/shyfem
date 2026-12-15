"""Tests for pure helpers extracted from pages/postprocess.py."""

import pytest

from shyfem_ui.services.postprocess_logic import (
    CUSTOM_OPTION_CHOICES,
    build_shyelab_options,
    discover_shy_files,
    format_size,
    parse_shyelab_info,
    scan_command,
)


class TestFormatSize:
    def test_zero_bytes(self):
        assert format_size(0) == "0 B"

    def test_under_1kb(self):
        assert format_size(512) == "512 B"
        assert format_size(1023) == "1023 B"

    def test_exactly_1kb(self):
        assert format_size(1024) == "1.0 KB"

    def test_kb_range(self):
        assert format_size(2048) == "2.0 KB"
        assert format_size(1024 * 1023) == "1023.0 KB"

    def test_exactly_1mb(self):
        assert format_size(1024 * 1024) == "1.0 MB"

    def test_mb_range(self):
        assert format_size(5 * 1024 * 1024) == "5.0 MB"


class TestDiscoverShyFiles:
    def test_empty_dir(self, tmp_path):
        assert discover_shy_files(tmp_path) == []

    def test_missing_dir(self, tmp_path):
        assert discover_shy_files(tmp_path / "nope") == []

    def test_finds_shy_only(self, tmp_path):
        (tmp_path / "a.shy").write_bytes(b"x")
        (tmp_path / "b.shy").write_bytes(b"yy")
        (tmp_path / "ignore.txt").write_text("nope")
        results = discover_shy_files(tmp_path)
        names = [r["name"] for r in results]
        assert names == ["a.shy", "b.shy"]
        assert all("B" in r["size_str"] for r in results)

    def test_sorted_by_name(self, tmp_path):
        (tmp_path / "z.shy").write_bytes(b"x")
        (tmp_path / "a.shy").write_bytes(b"x")
        (tmp_path / "m.shy").write_bytes(b"x")
        names = [r["name"] for r in discover_shy_files(tmp_path)]
        assert names == ["a.shy", "m.shy", "z.shy"]

    def test_result_has_path_field(self, tmp_path):
        f = tmp_path / "data.shy"
        f.write_bytes(b"hello")
        results = discover_shy_files(tmp_path)
        assert len(results) == 1
        assert results[0]["path"] == str(f)
        assert results[0]["name"] == "data.shy"

    def test_accepts_string_path(self, tmp_path):
        (tmp_path / "s.shy").write_bytes(b"x")
        results = discover_shy_files(str(tmp_path))
        assert len(results) == 1


class TestBuildShyelabOptions:
    def test_custom_mode_expands_the_chosen_keys(self):
        opts = build_shyelab_options(
            operation="custom",
            op_flags=[],
            custom_options=("aver", "out", "outformat_nc"),
        )
        assert opts == ["-aver", "-out", "-outformat", "nc"]

    @pytest.mark.parametrize("chosen", [(), None, ""])
    def test_custom_mode_empty(self, chosen):
        opts = build_shyelab_options(operation="custom", op_flags=[], custom_options=chosen)
        assert opts == []

    @pytest.mark.parametrize(
        "chosen",
        [
            ("-foo 1 -bar baz",),
            "-split -out",
            ("-aver",),
            ("AVER",),
            ("aver ",),
            ("outformat_xyz",),
            ("aver", "-tmin 0"),
        ],
    )
    def test_custom_mode_refuses_anything_not_in_the_list(self, chosen):
        # The value of a select comes from the client: the builder decides.
        with pytest.raises(ValueError, match="Not an option of the list"):
            build_shyelab_options(operation="custom", op_flags=[], custom_options=chosen)

    def test_custom_mode_takes_one_output_format(self):
        with pytest.raises(ValueError, match="one output format"):
            build_shyelab_options(
                operation="custom",
                op_flags=[],
                custom_options=("outformat_nc", "outformat_gis"),
            )

    # shyelab options that take no value (`shyelab -h`); a new choice must be
    # one of them. test_shyelab_contract.py checks this set's members against
    # the built shyelab where one exists (UI CI has none).
    _NO_VALUE = {
        "-out", "-aver", "-sum", "-min", "-max", "-std", "-rms", "-sumvar", "-2d",
        "-averbas", "-split", "-vorticity", "-inclusive", "-write", "-verbose",
    }  # fmt: skip

    def test_every_choice_is_options_and_fixed_values(self):
        for key, (args, label) in CUSTOM_OPTION_CHOICES.items():
            assert args and label.startswith(args[0]), key
            if args[0] == "-outformat":
                assert len(args) == 2 and args[1] in {"nc", "gis", "shy"}, key
            else:
                assert (
                    len(args) == 1 and args[0] in self._NO_VALUE
                ), f"{key}: only options without a value"

    def test_custom_mode_adds_the_time_range(self):
        opts = build_shyelab_options(
            operation="custom", op_flags=[], custom_options=("split",), tmin="0", tmax="86400"
        )
        assert opts == ["-split", "-tmin", "0", "-tmax", "86400"]

    @pytest.mark.parametrize(
        "value",
        [
            "0",
            "-3600",
            "86400",
            "2020-01-01",
            "2020-01-01::12",
            "2020-01-01::12:30:45",
            "2024-02-29::23:59:59",
        ],
    )
    def test_times_shyelab_reads_are_passed(self, value):
        opts = build_shyelab_options(
            operation="info", op_flags=["-info"], tmin=f" {value} ", tmax=value
        )
        assert opts == ["-info", "-tmin", value, "-tmax", value]

    @pytest.mark.parametrize(
        "value",
        [
            "yesterday",
            "2020-01-01 12:00",
            "2020-1-1",
            "1e5",
            "-out",
            "0 -split",
            "\u0661\u0662\u0663",  # digits, but not ASCII ones
            "2020-02-31",
            "2023-02-29",
            "2020-13-01",
            "2020-01-01::24",
            "2020-01-01::99:00",
            "2020-01-01::12:60",
            "2020-01-01::12:30:60",
        ],
    )
    @pytest.mark.parametrize("field", ["tmin", "tmax"])
    def test_other_times_are_refused(self, field, value):
        with pytest.raises(ValueError, match="must be a date"):
            build_shyelab_options(operation="info", op_flags=["-info"], **{field: value})

    @pytest.mark.parametrize("nodes", ["\u0661\u0668\u0662\u0663", "1823\n", "1823,"])
    def test_node_lists_need_ascii_numbers_only(self, nodes):
        with pytest.raises(ValueError, match="node numbers"):
            build_shyelab_options(operation="extract_ts", op_flags=[], nodes=nodes)

    def test_named_mode_uses_op_flags(self):
        opts = build_shyelab_options(
            operation="temporal_avg",
            op_flags=["-taver"],
        )
        assert "-taver" in opts

    def test_time_range_added(self):
        opts = build_shyelab_options(
            operation="info",
            op_flags=["-info"],
            tmin="2020-01-01",
            tmax="2020-12-31",
        )
        assert "-tmin" in opts
        assert opts[opts.index("-tmin") + 1] == "2020-01-01"
        assert "-tmax" in opts
        assert opts[opts.index("-tmax") + 1] == "2020-12-31"

    def test_empty_tmin_tmax_not_added(self):
        opts = build_shyelab_options(
            operation="info",
            op_flags=["-info"],
            tmin="",
            tmax=None,
        )
        assert "-tmin" not in opts
        assert "-tmax" not in opts

    def test_custom_ignores_op_flags(self):
        # custom mode ignores op_flags entirely
        opts = build_shyelab_options(
            operation="custom",
            op_flags=["-taver"],
            custom_options=("split",),
        )
        assert opts == ["-split"]
        assert "-taver" not in opts


class TestParseShyelabInfo:
    def test_empty_output_returns_empty_dict(self):
        assert parse_shyelab_info("") == {}

    def test_parses_colon_label_value_pairs(self):
        out = " nkn:           1234\n nel:           2345\n nlv:              5\n"
        info = parse_shyelab_info(out)
        # key_map remaps nkn->Nodes, nel->Elements, nlv->Layers
        assert info["Nodes"] == "1234"
        assert info["Elements"] == "2345"
        assert info["Layers"] == "5"

    def test_parses_basin_info_equals_format(self):
        out = "  nkn = 100   nel = 200\n"
        info = parse_shyelab_info(out)
        assert info.get("nkn") == "100"
        assert info.get("nel") == "200"

    def test_parses_variable_table(self):
        out = (
            " total number of available variables: 2\n"
            " varnum  varid\n"
            "     1      31  water level\n"
            "     2      27  temperature\n"
        )
        info = parse_shyelab_info(out)
        assert info["Total Variables"] == "2"
        assert "Variable Names" in info
        assert "water level" in info["Variable Names"]
        assert "temperature" in info["Variable Names"]

    def test_parses_levels_header(self):
        out = " levels: 5\n 1.0 5.0 10.0 20.0 50.0\n"
        info = parse_shyelab_info(out)
        assert info.get("Levels") == "5"
        assert "Layer Depths" in info
        assert "1.0" in info["Layer Depths"]

    def test_boolean_T_becomes_Yes(self):
        out = " isphe:          T\n"
        info = parse_shyelab_info(out)
        assert "Yes" in info.values()

    def test_boolean_F_becomes_No(self):
        out = " isphe:          F\n"
        info = parse_shyelab_info(out)
        assert "No" in info.values()

    def test_section_header_line_skipped(self):
        out = " Information on shy file\n nkn: 10\n"
        info = parse_shyelab_info(out)
        assert "Nodes" in info
        assert len(info) == 1


class TestScanCommand:
    """Scan runs shyelab in the file's folder on the bare name (#343): shyelab
    reads at most 80 characters of a path."""

    def test_bare_name_and_folder(self, tmp_path):
        deep = tmp_path / ("a" * 50) / ("b" * 50)
        f = deep / "run.hydro.shy"
        args, wd = scan_command(f)
        assert args == ["-info", "./run.hydro.shy"]
        assert wd == deep
        assert len(str(f)) > 80

    def test_name_starting_with_dash_is_not_an_option(self, tmp_path):
        # clo reads a bare "-x.shy" as an option ("no such option: x.shy")
        args, wd = scan_command(tmp_path / "-x.shy")
        assert args == ["-info", "./-x.shy"]
        assert not args[-1].startswith("-")
        assert wd == tmp_path

    def test_page_uses_the_helper(self):
        from pathlib import Path

        import shyfem_ui.pages.postprocess as pp

        src = Path(pp.__file__).read_text()
        assert "scan_command(path)" in src
        assert '["-info", str(path)]' not in src
