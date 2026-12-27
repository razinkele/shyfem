"""Pure-logic helpers for the Postprocess page.

Extracted from `pages/postprocess.py` to make the parsing, file
discovery, formatting, and CLI-option construction independently
testable. The page imports these and wires them into Shiny reactive
state.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)


def format_size(size: int) -> str:
    """Format a byte count as a human-readable string (B / KB / MB)."""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def parse_shyelab_info(output: str) -> dict:
    """Parse shyelab -info output into a structured dictionary.

    Handles the Fortran write(6,*) output format from io_shy.f90's shy_info
    subroutine, including:
    - Label: value pairs (main file info)
    - Basin info (nkn = N  nel = N format)
    - Variable descriptions table
    - Layer depth listings
    """
    info = {}
    lines = output.splitlines()
    i = 0

    variables = []
    layer_depths = []
    in_variables = False
    parsing_layer_values = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        i += 1

        if not stripped:
            in_variables = False
            parsing_layer_values = False
            continue

        # Detect section headers
        if "information on shy file" in stripped.lower():
            continue

        # Variable descriptions table
        if "total number of available variables" in stripped.lower():
            match = re.search(r"(\d+)", stripped)
            if match:
                info["Total Variables"] = match.group(1)
            continue

        if "varnum" in stripped.lower() and "varid" in stripped.lower():
            in_variables = True
            continue

        if in_variables:
            var_match = re.match(r"\s*(\d+)\s+(\d+)\s*(.*)", stripped)
            if var_match:
                var_name = var_match.group(3).strip()
                variables.append(var_name)
                continue
            else:
                in_variables = False

        # Layer depths header
        if re.match(r"levels\s*:", stripped, re.IGNORECASE):
            match = re.search(r":\s*(\d+)", stripped)
            if match:
                info["Levels"] = match.group(1)
            parsing_layer_values = True
            continue

        # Layer depth values
        if parsing_layer_values:
            floats = re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", stripped)
            if floats:
                layer_depths.extend(floats)
                continue
            else:
                parsing_layer_values = False

        # Layer statistics table
        if (
            "layer" in stripped.lower()
            and "count" in stripped.lower()
            and "accumulated" in stripped.lower()
        ):
            continue

        # Basin info: nkn = N   nel = N
        basin_match = re.findall(r"(\w+)\s*=\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)", stripped)
        if basin_match and len(basin_match) >= 2 and "=" in stripped:
            for key, value in basin_match:
                display_key = key.lower()
                if display_key in ("nkn", "nel", "mbw", "ngr", "isphe"):
                    info[display_key] = value
                elif display_key in ("dcor", "dirn"):
                    info[display_key] = value
                elif "min" in display_key or "max" in display_key:
                    info[display_key] = value
            continue

        # Label: value pairs (primary shy_info output)
        colon_match = re.match(r"\s*([\w/]+)\s*:\s+(.*)", stripped)
        if colon_match:
            key = colon_match.group(1).strip()
            value = colon_match.group(2).strip()
            key_map = {
                "filename": "File Name",
                "nvers": "Version",
                "ftype": "File Type",
                "nkn": "Nodes",
                "nel": "Elements",
                "nlv": "Layers",
                "nvar": "Variables",
                "date": "Reference Date",
                "time": "Reference Time",
                "title": "Title",
                "femver": "SHYFEM Version",
                "hzmin/off": "Min Depth / Offset",
                "dtaver": "Averaging Period",
            }
            display_key = key_map.get(key, key)
            if value in ("T", ".TRUE."):
                value = "Yes"
            elif value in ("F", ".FALSE."):
                value = "No"
            info[display_key] = value
            continue

    if variables:
        info["Variable Names"] = ", ".join(variables)
    if layer_depths:
        info["Layer Depths"] = ", ".join(layer_depths)

    return info


def discover_shy_files(directory: str | Path) -> list[dict]:
    """Discover .shy files in a directory, returning sorted metadata.

    Each entry is a dict with keys: path, name, size_str.
    """
    dir_path = Path(directory)
    if not dir_path.is_dir():
        return []
    files = sorted(dir_path.glob("*.shy"), key=lambda p: p.name)
    result = []
    for f in files:
        try:
            size = f.stat().st_size
        except OSError:
            size = 0
        result.append({"path": str(f), "name": f.name, "size_str": format_size(size)})
    return result


def scan_command(path: str | Path) -> tuple[list[str], Path]:
    """Arguments and working folder of the Scan run (``shyelab -info``).

    shyelab is run in the file's own folder and given the bare file name:
    a long absolute path is not needed (#343). The name gets a "./" so that
    one starting with "-" is not read as an option by clo.
    """
    p = Path(path)
    return ["-info", "./" + p.name], p.parent


_NODE_LIST = re.compile(r"[0-9]+(,[0-9]+)*")  # ASCII digits; used with fullmatch


# shyelab's time strings (dtsunform in src/utils/generic/dts.f90):
# YYYY-MM-DD, optionally ::hh, ::hh:mm or ::hh:mm:ss, or an integer.
_TIME = re.compile(
    r"-?[0-9]{1,10}"
    r"|(?P<y>[0-9]{4})-(?P<mo>[0-9]{2})-(?P<d>[0-9]{2})"
    r"(?:::(?P<h>[0-9]{2})(?::(?P<mi>[0-9]{2})(?::(?P<s>[0-9]{2}))?)?)?"
)


def _is_time(value: str) -> bool:
    """True if shyelab reads ``value`` as a time: a real date and clock, or an integer."""
    m = _TIME.fullmatch(value)
    if m is None:
        return False
    if m["y"] is None:
        return True
    try:
        date(int(m["y"]), int(m["mo"]), int(m["d"]))
    except ValueError:
        return False
    return int(m["h"] or 0) <= 23 and int(m["mi"] or 0) <= 59 and int(m["s"] or 0) <= 59


# The options "Custom Options" can combine: key -> (shyelab arguments, label).
# A fixed list of options that take no value, and -outformat with a fixed
# value. A select's value comes from the client, so build_shyelab_options
# refuses every key that is not here.
CUSTOM_OPTION_CHOICES: dict[str, tuple[tuple[str, ...], str]] = {
    "out": (("-out",), "-out: write the result file (-aver, -sum, -min, ... need it)"),
    "aver": (("-aver",), "-aver: average over records"),
    "sum": (("-sum",), "-sum: sum over records"),
    "min": (("-min",), "-min: minimum of records"),
    "max": (("-max",), "-max: maximum of records"),
    "std": (("-std",), "-std: standard deviation of records"),
    "rms": (("-rms",), "-rms: root mean square of records"),
    "sumvar": (("-sumvar",), "-sumvar: sum over variables"),
    "2d": (("-2d",), "-2d: average vertically to a 2D field"),
    "averbas": (("-averbas",), "-averbas: average over the basin"),
    "split": (("-split",), "-split: one file per variable"),
    "vorticity": (("-vorticity",), "-vorticity: vorticity (hydro files)"),
    "outformat_nc": (("-outformat", "nc"), "-outformat nc: NetCDF output"),
    "outformat_gis": (("-outformat", "gis"), "-outformat gis: GIS text output"),
    "outformat_shy": (("-outformat", "shy"), "-outformat shy: SHY output"),
    "inclusive": (("-inclusive",), "-inclusive: output covers the whole time range"),
    "write": (("-write",), "-write: print min/max of each record"),
    "verbose": (("-verbose",), "-verbose: print each time record"),
}


def _custom_arguments(chosen) -> list[str]:
    """shyelab arguments for the chosen CUSTOM_OPTION_CHOICES keys.

    Raises:
        ValueError: a key that is not in the list, or two output formats.
    """
    if not chosen:
        return []
    if isinstance(chosen, str):
        chosen = (chosen,)
    unknown = [k for k in chosen if k not in CUSTOM_OPTION_CHOICES]
    if unknown:
        raise ValueError(f"Not an option of the list: {', '.join(map(str, unknown))}")
    if sum(k.startswith("outformat_") for k in chosen) > 1:
        raise ValueError("Choose one output format")
    return [arg for k in chosen for arg in CUSTOM_OPTION_CHOICES[k][0]]


def build_shyelab_options(
    *,
    operation: str,
    op_flags: list[str],
    custom_options=(),
    tmin: str | None = None,
    tmax: str | None = None,
    nodes: str = "",
) -> list[str]:
    """Build the shyelab CLI option list from page-input values.

    Only real shyelab options are produced (V-02): there is no per-variable
    or per-layer selection in shyelab, so none is built. "extract_ts" uses
    ``-node`` and needs ``nodes``, a comma-separated list of external node
    numbers.

    Args:
        operation: The chosen operation key (a SHYELAB_OPERATIONS key).
        op_flags: That operation's flags.
        custom_options: The chosen CUSTOM_OPTION_CHOICES keys (used only when
            operation == "custom"); a single string counts as one key.
        tmin, tmax: Optional times: YYYY-MM-DD[::hh[:mm[:ss]]] or an integer.
        nodes: External node numbers for "extract_ts", e.g. "1823,1657".

    Raises:
        ValueError: "extract_ts" without a valid node list, a custom option
            that is not in CUSTOM_OPTION_CHOICES, or a time shyelab does not read.
    """
    if operation == "custom":
        options = _custom_arguments(custom_options)
    else:
        options = list(op_flags)
    if operation == "extract_ts":
        node_list = (nodes or "").replace(" ", "")
        if not _NODE_LIST.fullmatch(node_list):
            raise ValueError(
                "Extract Time Series needs node numbers, e.g. 1823 or 1823,1657 "
                "(the grid's external node numbers)"
            )
        options = ["-node", node_list]

    for flag, value, name in (("-tmin", tmin, "Start Time"), ("-tmax", tmax, "End Time")):
        value = (value or "").strip()
        if not value:
            continue
        if not _is_time(value):
            raise ValueError(
                f"{name} must be a date (2020-01-01 or 2020-01-01::12:00:00) "
                "or a whole number of seconds"
            )
        options.extend([flag, value])
    return options


def name_outputs(files: list[str], input_path: str | Path, operation: str) -> list[str]:
    """Give shyelab's ``out.<ext>`` results the input's and the operation's name.

    shyelab writes every -out / -outformat result as ``out.shy``,
    ``out.nc`` or ``out.fem``, so successive operations, or one operation
    over several files, overwrote each other. ``out.shy`` from
    ``curonian29.ts.shy`` with "temporal_avg" becomes
    ``curonian29.ts.temporal_avg.shy``. Other files keep their names.
    """
    stem = Path(input_path).name
    stem = stem[: -len(Path(stem).suffix)] if Path(stem).suffix else stem
    named = []
    for f in files:
        p = Path(f)
        if p.stem == "out" and p.exists():
            target = p.with_name(f"{stem}.{operation}{p.suffix}")
            p.replace(target)
            named.append(str(target))
        else:
            named.append(f)
    return named


def drop_failed_outputs(files: list[str]) -> list[str]:
    """Remove a failed run's ``out.*`` files; return its other files.

    ``files`` are the run's ``output_files``: the files in its folder that
    are new or changed since it started (a second run in the same folder
    at the same time can add its own). shyelab on a .shy that ends in a
    cut record writes part of ``out.shy``, then stops: a partial result.
    Renamed, it replaced the earlier result of the same operation (SVC-10);
    left under shyelab's name, it would be listed with the folder's .shy
    files (Convert Selected to NetCDF selects them all). Removal is best
    effort: a file that cannot be removed stays, unrenamed and unlisted.
    """
    kept = []
    for f in files:
        p = Path(f)
        if p.stem != "out":
            kept.append(f)
            continue
        try:
            p.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove the partial output %s", p, exc_info=True)
    return kept


# shyelab's series outputs: <var>.0d.0 (Basin Average) and <var>.2d.<n>
# (Extract Time Series, one per node); <var>.3d.<n> are profiles (V-07)
_SERIES_RE = re.compile(r"\.(?:0d|2d)\.\d+$")
_SERIES_FIRST = ("zeta", "salt", "temp")


def preview_series_file(files: list[str]) -> str | None:
    """The generated file the Time Series Preview shows: water level first,
    then salinity, temperature and the rest by name; None if there is none."""
    series = [f for f in files if _SERIES_RE.search(f) or f.endswith((".ts", ".ext", ".csv"))]
    if not series:
        return None

    def _rank(f: str) -> tuple[int, str]:
        name = Path(f).name
        stem = name.split(".")[0]
        first = _SERIES_FIRST.index(stem) if stem in _SERIES_FIRST else len(_SERIES_FIRST)
        return first, name

    return min(series, key=_rank)


async def run_shyelab_and_name(wrapper, path, output_path, options, operation):
    """Run shyelab on ``path`` into ``output_path`` and name its outputs.

    One unit of work: the run and the renaming of its ``out.*`` files after
    the input and the operation (:func:`name_outputs`) belong together, or a
    later run in the same folder picks the un-renamed files up as its own. A
    caller that may be cancelled while it waits (a Shiny effect whose session
    ends, which Shiny 1.9 cancels at its current ``await``; the wrapper's
    cancel path then kills the subprocess half-way) awaits this through
    ``asyncio.shield`` so the unit runs to completion either way.

    Only a run that succeeded is renamed. A failed run's ``out.*`` files
    are removed and left out of ``output_files`` (:func:`drop_failed_outputs`);
    its other files, which shyelab writes under their own names, stay listed.
    """
    result = await wrapper.run_shyelab(path, output_path, options)
    if result.success:
        result.output_files = name_outputs(result.output_files, path, operation)
    else:
        result.output_files = drop_failed_outputs(result.output_files)
    return result
