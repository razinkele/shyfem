"""Every key the UI writes is in the STR section the model reads it from.

The model registers each STR key in one section: ``call sctpar('waves')``
(or ``sctfnm`` for file names), then ``addpar``, ``daddpar``, ``addfnm`` or
``para_add_array_value``, most of them in src/shyfem/def_para.f90. A key in
any other section stops the run while the STR is read
(``nls_insert_variable: wrong section``, src/utils/generic/nls.f90, exit 7).
CI builds no model for the UI, so these tests read that table from the
Fortran sources of the checkout.
"""

import re
from pathlib import Path

import pytest

from shyfem_ui.pages.physics import _INPUT_ID_REMAP, PHYSICS_PANELS
from shyfem_ui.services.parser_str import COMMON_PARAMS, StrParser
from shyfem_ui.services.simulation_logic import generate_template

_SRC = Path(__file__).resolve().parent.parent.parent / "src"

_SUB = re.compile(r"^\s*(?:recursive\s+)?subroutine\s+(\w+)", re.I)
_SECTION = re.compile(r"\bcall\s+(sctpar|sctfnm)\s*\(\s*'([^']*)'\s*\)", re.I)
_REGISTER = re.compile(
    r"\bcall\s+(addpar|daddpar|addfnm|para_add_array_value)\s*\(\s*'([^']+)'", re.I
)
_CALL = re.compile(r"\bcall\s+(\w+)", re.I)

# The Input Files panel writes these into $name; the model refuses all of
# them there (#538). Listed here so a new wrong pair fails at once, and an
# entry fixed later fails too until it is taken off the list.
_KNOWN_WRONG = {
    ("name", key)
    for key in (
        "basnam",
        "sedp",
        "sedt",
        "sedcon",
        "lgrlin",
        "lgrtrj",
        "statcnn",
        "saltn",
        "tempn",
        "conzn",
    )
}


def _core_sections(src: Path) -> dict[str, set[str]]:
    """key -> the sections the model registers it in.

    A routine that registers keys without setting a section of its own
    (fnm_aquabc_init) takes the section that is set where it is called.
    src/tools is left out: shyplot reads its own STR keys.
    """
    registered: dict[str, list[tuple[str, str, str | None]]] = {}
    calls: list[tuple[str, str | None, str | None]] = []
    for path in sorted(src.rglob("*.f90")):
        if "tools" in path.relative_to(src).parts:
            continue
        routine, par, fnm = "", None, None
        for line in path.read_text(errors="replace").splitlines():
            code = line.split("!", 1)[0]
            match = _SUB.match(code)
            if match:
                routine, par, fnm = match.group(1).lower(), None, None
                continue
            match = _SECTION.search(code)
            if match:
                if match.group(1).lower() == "sctpar":
                    par = match.group(2).strip()
                else:
                    fnm = match.group(2).strip()
                continue
            match = _REGISTER.search(code)
            if match:
                kind = "fnm" if match.group(1).lower() == "addfnm" else "par"
                section = fnm if kind == "fnm" else par
                registered.setdefault(routine, []).append((match.group(2), kind, section))
                continue
            match = _CALL.search(code)
            if match:
                calls.append((match.group(1).lower(), par, fnm))
    table: dict[str, set[str]] = {}
    for routine, keys in registered.items():
        for key, kind, section in keys:
            if section is None:
                at_calls = {p if kind == "par" else f for name, p, f in calls if name == routine}
                table.setdefault(key, set()).update(s for s in at_calls if s is not None)
            else:
                table.setdefault(key, set()).add(section)
    return table


pytestmark = pytest.mark.skipif(not _SRC.is_dir(), reason="the model sources are not present")


@pytest.fixture(scope="module")
def core():
    return _core_sections(_SRC)


def _wrong(core, pairs):
    """The (section, key) pairs the model does not read: $bound1 is $bound."""
    return sorted(
        (section, key)
        for section, key in pairs
        if re.sub(r"\d+$", "", section) not in core.get(key, set())
    )


def test_the_table_is_read_from_the_sources(core):
    """The reader gives the sections a run of the model shows.

    A run stops with "wrong section" and names the right one for iwave and
    dtwave in $para (waves), lgrlin (lagrg), statcnn (connec) and basnam
    (none) in $name; it starts with iwave in $waves and biocon in $name.
    """
    assert core["iwave"] == {"waves"}
    assert core["dtwave"] == {"waves"}
    assert core["lgrlin"] == {"lagrg"}
    assert core["statcnn"] == {"connec"}
    assert core["basnam"] == {""}
    assert core["biocon"] == {"name"}  # set where fnm_aquabc_init is called
    assert core["itdrag"] == {"para"}
    assert core["sedgrs"] == {"sedtr"}  # para_add_array_value
    assert core["kbound"] == {"bound"}
    assert len(core) > 300


def _panel_pairs():
    pairs = set()
    for panel in PHYSICS_PANELS.values():
        pairs |= {(section, key) for key, section in panel["params"].items()}
        dedicated = panel.get("section")
        if dedicated in COMMON_PARAMS:
            pairs |= {
                (dedicated, key) for key in COMMON_PARAMS[dedicated] if key not in panel["params"]
            }
    pairs |= set(_INPUT_ID_REMAP.values())
    return pairs


def test_every_physics_page_key_is_in_its_core_section(core):
    pairs = _panel_pairs()
    assert _wrong(core, pairs - _KNOWN_WRONG) == []
    assert ("waves", "iwave") in pairs


def test_every_catalog_key_is_in_its_core_section(core):
    pairs = {(section, key) for section, keys in COMMON_PARAMS.items() for key in keys}
    assert _wrong(core, pairs - _KNOWN_WRONG) == []


def test_the_known_wrong_pairs_are_still_wrong(core):
    """Take an entry off _KNOWN_WRONG once it is fixed."""
    assert _wrong(core, _KNOWN_WRONG) == sorted(_KNOWN_WRONG)


def test_the_wave_template_keys_are_in_their_core_sections(core):
    parsed = StrParser.parse(generate_template("wave_coupled"))
    pairs = {
        (section, key)
        for section, data in parsed.sections.items()
        if section != "title"
        for key in data.parameters
        if not key.startswith("_")
    }
    assert _wrong(core, pairs) == []
    assert ("waves", "iwave") in pairs
