"""Every Ensemble member runs in its own folder, directly inside the
ensemble's working folder.

A member folder is ``<working folder>/<label>``, and the label is built from
the parameter name and value the user typed. A label holding a ``/`` named a
folder elsewhere, and an absolute one replaced the working folder entirely
(pathlib's ``/`` keeps the right side when it is absolute).
"""

import inspect

import pytest

from shyfem_ui.pages.ensemble import _combo_label

# ── labels ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "combo",
    [
        {("para", "/data/shyfem/other/loot"): "1"},
        {("para", "dt"): "/data/shyfem/other/loot"},
        {("name", "restrt"): "../../other/run1.rst"},
        {("para", "dt"): "a\\b"},
        {("para", "dt"): "x\x00y"},
    ],
)
def test_a_label_is_one_plain_folder_name(combo):
    label = _combo_label(combo, 0)
    assert label and label not in {".", ".."}
    assert all(c.isascii() and (c.isalnum() or c == "_") for c in label), label


def test_labels_of_ordinary_values_are_unchanged():
    # Folders of earlier ensembles keep their names.
    assert _combo_label({("para", "dt"): "10"}, 0) == "dt_10"
    assert _combo_label({("para", "czdef"): "0.0025"}, 0) == "czdef_0p0025"
    assert _combo_label({("para", "zref"): "-0.5"}, 0) == "zref_m0p5"
    assert _combo_label({("para", "dt"): "10", ("para", "nomp"): "4"}, 0) == "dt_10_nomp_4"


# ── member folders ───────────────────────────────────────────────────


def test_member_folders_are_directly_inside_the_working_folder(tmp_path):
    from shyfem_ui.pages.ensemble import _member_dirs

    work = tmp_path / "ens"
    combos = [
        {("para", "dt"): "/data/shyfem/other/loot"},
        {("para", "dt"): "../../other"},
        {("para", "dt"): "10"},
    ]
    dirs = _member_dirs(work, combos)
    assert len(dirs) == 3
    for d in dirs:
        assert d.parent == work
        assert d.resolve().parent == work.resolve()


def test_two_members_with_one_folder_are_refused(tmp_path):
    from shyfem_ui.pages.ensemble import _member_dirs

    # "a/b" and "a_b" both become the label dt_a_b.
    combos = [{("para", "dt"): "a/b"}, {("para", "dt"): "a_b"}]
    with pytest.raises(ValueError, match="dt_a_b"):
        _member_dirs(tmp_path / "ens", combos)


def test_a_member_folder_that_links_elsewhere_is_refused(tmp_path):
    from shyfem_ui.pages.ensemble import _member_dirs

    work = tmp_path / "ens"
    work.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (work / "dt_10").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(ValueError, match="dt_10"):
        _member_dirs(work, [{("para", "dt"): "10"}])


@pytest.mark.parametrize("target", ["dt_20", "other"])
def test_a_member_folder_that_links_inside_the_working_folder_is_refused(tmp_path, target):
    from shyfem_ui.pages.ensemble import _member_dirs

    # The link resolves to a folder directly inside the working folder: to
    # another member's folder, or to any other folder there.
    work = tmp_path / "ens"
    (work / target).mkdir(parents=True)
    (work / "dt_10").symlink_to(work / target, target_is_directory=True)
    with pytest.raises(ValueError, match="dt_10"):
        _member_dirs(work, [{("para", "dt"): "10"}, {("para", "dt"): "20"}])


def test_an_existing_empty_member_folder_is_accepted(tmp_path):
    from shyfem_ui.pages.ensemble import _member_dirs

    work = tmp_path / "ens"
    (work / "dt_10").mkdir(parents=True)
    assert _member_dirs(work, [{("para", "dt"): "10"}]) == [work / "dt_10"]


def test_occupied_check_takes_the_member_folders(tmp_path):
    from shyfem_ui.pages.ensemble import _member_dirs, _occupied_member_dirs

    work = tmp_path / "ens"
    dirs = _member_dirs(work, [{("para", "dt"): "10"}, {("para", "dt"): "20"}])
    dirs[1].mkdir(parents=True)
    (dirs[1] / "run1.inf").write_text("previous results")
    assert _occupied_member_dirs(dirs) == [dirs[1]]


# ── section and parameter names ──────────────────────────────────────


@pytest.mark.parametrize(
    "section, param",
    [
        ("para", "/data/shyfem/other/loot"),
        ("para", "../dt"),
        ("para", "dt = 1"),
        ("para", ""),
        ("/para", "dt"),
        ("para", "1dt"),
        ("para", "dté"),
    ],
)
def test_section_and_parameter_must_be_str_names(section, param):
    from shyfem_ui.pages.ensemble import _variation_name_problem

    problem = _variation_name_problem([{"section": section, "param": param, "values": ["1"]}])
    assert problem


def test_ordinary_section_and_parameter_names_pass():
    from shyfem_ui.pages.ensemble import _variation_name_problem

    rows = [
        {"section": "para", "param": "czdef", "values": ["0.0025"]},
        {"section": "bound1", "param": "zfact", "values": ["1"]},
        {"section": "name", "param": "restrt", "values": ["run1.rst"]},
        {"section": "para", "param": "iTanf", "values": ["0"]},
    ]
    assert _variation_name_problem(rows) is None


# ── the submit handler ───────────────────────────────────────────────


def _submit_handler_source() -> str:
    from shyfem_ui.pages import ensemble

    src = inspect.getsource(ensemble)
    start = src.index("async def _submit_ensemble")
    return src[start : src.index("await asyncio.shield(_submit_all())", start)]


def test_submit_checks_the_names_before_building_runs():
    body = _submit_handler_source()
    assert "_variation_name_problem(" in body
    assert body.index("_variation_name_problem(") < body.index("_build_combinations(")


def test_submit_builds_every_member_folder_through_the_checked_list():
    body = _submit_handler_source()
    assert "_member_dirs(" in body
    assert body.index("_member_dirs(") < body.index("_occupied_member_dirs(")
    assert body.index("_member_dirs(") < body.index("work_dir_path.mkdir(")
    # No member folder is derived from a label a second time.
    assert "_combo_label(" not in body
    assert "work_dir_path / " not in body
