"""The paths an STR names, read the way the model reads them.

The model writes every output as ``<run name>.<ext>`` in its working folder
(``$title`` line 2), reads the basin from ``$title`` line 3 and every file
value from where it points, relative to the working folder. This module
checks those names before a run: the run name must be one name without a
``/``, and the basin and every quoted value must resolve inside the folders
the user may read.

It reads the raw bytes as the model's reader does (``nls.f90``,
``iostr.f90 rdtitl``), not through ``StrParser``: the model splits lines at
``\\n`` only (``\\r`` before it is dropped), takes tabs for blanks and only
blanks as white space, skips lines whose first character after them is ``!``
or ``#``, starts a section at a line whose first such character is ``$`` or
``&``, reads text values only between quotes (a doubled quote is a quote) and
starts a comment at ``!`` or ``#`` outside quotes. The parser differs in
each of these (``str.splitlines``, ``\\s``, no doubled quotes, one section per
name), and a difference would let a value the model reads go unchecked.

``checked_str_for_run`` also gives the job a server-only copy of the bytes it
checked, so an edit of the STR while the job waits does not reach the run.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from shyfem_ui.config import get_config

# confine(path, for_write=...) raises ValueError for a path outside the
# folders the user may read (or, with for_write, write): Config.confine_path.
Confine = Callable[..., object]

# Section name after "$" or "&" (nls_read_name), without its number.
_SECTION_NAME = re.compile(r"[A-Za-z0-9_]*")
# Parameter names (nls_read_name, is_alpha): ASCII letters, digits and _.
_NAME_START = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_"
_NAME_CHARS = _NAME_START + "0123456789"

# Values the model opens so that a missing file is created (lagrange_inout:
# shy_init opens lgrini with status 'unknown').
_CREATED_KEYS = frozenset({"lgrini"})
# Files whose contents name more files, which this check does not read:
# PETSc options (which can name output files) and AQUABC's output control
# files (bioaow, bioaos: a file name per line, written by the model).
_UNCHECKED_KEYS = {
    "petsc_zcfg": "PETSc options",
    "amgx_zcfg": "AmgX options",
    "bioaow": "AQUABC output control",
    "bioaos": "AQUABC output control",
}


def _model_lines(text: str) -> list[str]:
    """The lines as the model reads them: split at \\n, a final \\r dropped
    (gfortran's formatted read), tabs as blanks (tablnc)."""
    lines = []
    for line in text.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        lines.append(line.replace("\t", " "))
    return lines


def _is_data(line: str) -> bool:
    s = line.replace("\t", " ").lstrip(" ")
    return bool(s) and s[0] not in "!#"


def core_title_line_indexes(raw_lines: list[str]) -> list[int]:
    """The positions in ``raw_lines`` of the ``$title`` lines the model reads
    (see ``core_title_lines``)."""
    return [i for i, line in enumerate(raw_lines) if _is_data(line.removesuffix("\r"))]


def core_title_lines(raw_lines: list[str]) -> list[str]:
    """The data lines of a ``$title`` section as the model reads them.

    Blank lines and lines whose first character after blanks and tabs is
    ``!`` or ``#`` are skipped; each line is taken whole (a trailing comment
    is part of it) without its leading and trailing blanks. Line 1 is the
    title, line 2 the run name, line 3 the basin.
    """
    return [
        raw_lines[i].removesuffix("\r").replace("\t", " ").strip(" ")
        for i in core_title_line_indexes(raw_lines)
    ]


def run_name_problem(run_name: str) -> str | None:
    """A message when the run name is not one file name, else None. Every
    output is ``<run name>.<ext>`` in the working folder."""
    if "/" in run_name:
        return (
            f"The run name '{run_name}' ($title line 2) contains '/': "
            "it must be a plain name, the outputs are written in the working folder."
        )
    return None


def _section_name(line: str) -> str | None:
    """The section a line opens ("end" closes one), or None."""
    s = line.lstrip(" ")
    if not s or s[0] not in "$&":
        return None
    name = _SECTION_NAME.match(s, 1).group(0).lower().rstrip("0123456789")
    return name


class _Names:
    """Which parameter the next value belongs to, across the lines of a
    section: ``key`` is the last name assigned, ``pending`` a name read whose
    ``=`` has not come yet (the model reads the ``=`` and the value on a
    later line too, past blank and comment lines: nls_read_assignment)."""

    def __init__(self) -> None:
        self.key: str | None = None
        self.pending: str | None = None


def _quoted_values(line: str, names: _Names | None = None) -> list[tuple[str | None, str]]:
    """The texts between quotes on a line, up to a comment (istos), each with
    the parameter it is assigned to; ``names`` carries the names from line to
    line. A value without a name of its own belongs to the name before it
    (nls_next_item)."""
    names = names if names is not None else _Names()
    values: list[tuple[str | None, str]] = []
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c in "!#":
            break
        if c in _NAME_START and (i == 0 or line[i - 1] not in _NAME_CHARS + "."):
            # A name (nls_read_name): letters, digits and _; not the
            # letters of a number such as 1.e-3 or 300s.
            j = i
            while j < n and line[j] in _NAME_CHARS:
                j += 1
            names.pending = line[i:j].lower()
            i = j
            continue
        if c == "=":
            if names.pending is not None:
                names.key = names.pending
            names.pending = None
        elif c in "'\"":
            # A name without "=" stops the model; taking it as the key here
            # only makes the check stricter.
            if names.pending is not None:
                names.key = names.pending
                names.pending = None
            text = []
            i += 1
            while i < n:
                if line[i] == c:
                    if i + 1 < n and line[i + 1] == c:
                        text.append(c)
                        i += 2
                        continue
                    break
                text.append(line[i])
                i += 1
            values.append((names.key, "".join(text)))
        i += 1
    return values


def _outside(confine: Confine, path: Path, for_write: bool = False) -> bool:
    try:
        confine(path, for_write=for_write)
    except (ValueError, OSError):
        return True
    return False


def _value_problem(confine: Confine, working_dir: Path, where: str, key, value: str) -> str | None:
    if key in _UNCHECKED_KEYS and value.strip(" "):
        return (
            f"{where} names a {_UNCHECKED_KEYS[key]} file ({key} = '{value}'): the web UI "
            "does not run an STR with one, because that file names more files it cannot check."
        )
    if key in _CREATED_KEYS and _outside(confine, working_dir / value, for_write=True):
        return f"The file '{value}' ({where}, {key}) is outside the folders you may write."
    if _outside(confine, working_dir / value):
        return f"The file '{value}' ({where}) is outside your folders."
    return None


def str_path_problems(data: bytes, working_dir: Path, confine: Confine) -> list[str]:
    """Messages for each path in the STR ``data`` the user may not use.

    ``confine(path, for_write=...)`` raises ValueError for a path outside
    the folders the user may read or write (``Config.confine_path`` for the
    user). Relative names are taken from ``working_dir``, as the model takes
    them.
    """
    working_dir = Path(working_dir)
    lines = _model_lines(data.decode("utf-8", "surrogateescape"))
    problems: list[str] = []
    section: str | None = None
    first_section = True
    title: list[str] = []
    names = _Names()
    for line in lines:
        name = _section_name(line)
        if name is not None:
            # The model reads only a first section as the title (nlsh2d).
            section = (
                None if name == "end" else ("title" if first_section and name == "title" else name)
            )
            first_section = False
            names = _Names()
            for _key, value in _quoted_values(line):
                problem = _value_problem(confine, working_dir, "A section header", None, value)
                if problem:
                    problems.append(problem)
            continue
        if section is None or not _is_data(line):
            continue
        if section == "title":
            title.append(line.strip(" "))
            continue
        for value_key, value in _quoted_values(line, names):
            problem = _value_problem(confine, working_dir, f"${section}", value_key, value)
            if problem:
                problems.append(problem)

    if len(title) >= 2:
        problem = run_name_problem(title[1])
        if problem:
            problems.insert(0, problem)
    if len(title) >= 3:
        basin = title[2]
        # Given a .grd, or no extension, the model may make the .bas itself
        # and write it next to the grid (const.f90, shypre_subs.f90).
        if basin.endswith(".bas"):
            written = None
        else:
            written = (basin[: -len(".grd")] if basin.endswith(".grd") else basin) + ".bas"
        if _outside(confine, working_dir / basin) or _outside(
            confine, working_dir / f"{basin}.bas"
        ):
            problems.insert(0, f"The basin '{basin}' ($title line 3) is outside your folders.")
        elif written is not None and _outside(confine, working_dir / written, for_write=True):
            problems.insert(
                0,
                f"The basin '{basin}' ($title line 3) is outside the folders you may write: "
                f"the model would write {Path(written).name} there. Name the .bas file.",
            )
    return problems


def _pin_dir() -> Path:
    """The server-only folder of the STR copies jobs run, created 0700."""
    path = Path(get_config().job_state_dir) / "str"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def checked_str_for_run(str_path: Path, working_dir: Path, confine: Confine) -> Path:
    """Check the STR at ``str_path`` for a run in ``working_dir`` and return
    the file the job must run: a server-only copy of the bytes checked.

    Raises ValueError with the problems found; no copy is made then.
    """
    data = Path(str_path).read_bytes()
    problems = str_path_problems(data, working_dir, confine)
    if problems:
        raise ValueError(" ".join(problems))
    fd, name = tempfile.mkstemp(
        dir=_pin_dir(), prefix=f"{Path(str_path).stem[:20]}.", suffix=".str"
    )
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return Path(name)
