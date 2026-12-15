"""The ``$title`` reader of ``str_paths`` against the real model binary.

The model names every output ``<run name>.<ext>``: the ``.inf`` file a short
run writes shows which line it took as the run name. ``core_title_lines``
must agree with it for every title layout below, or the run-name and basin
checks look at a line the model does not use.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from shyfem_ui.services.str_paths import core_title_lines

_REPO = Path(__file__).resolve().parents[2]
_REPO_BIN = _REPO / "bin" / "shyfem"
SHYFEM = _REPO_BIN if _REPO_BIN.exists() else Path(shutil.which("shyfem") or _REPO_BIN)
BASIN = _REPO / "testcases" / "examples" / "mar_menor" / "GRID" / "MM_coarse.bas"

_PARA = (
    "$para\n"
    "        itanf = '2009-01-01'    itend = '2009-01-01::00:10:00'\n"
    "        idt = '300s'\n"
    "        date = 20090101\n"
    "        ilin = 1\n"
    "        idtout = '1h'\n"
    "$end\n"
)

TITLES = {
    "comment before the run name": "$title\n        t\n! c\n        run_a\n        b.bas\n$end\n",
    "no-break space before !": "$title\n        t\n ! x\n        b.bas\n$end\n",
    "tab before #": "$title\n        t\n\t# c\n        run_c\n        b.bas\n$end\n",
    "CRLF lines": "$title\r\n        t\r\n        run_e\r\n        b.bas\r\n$end\r\n",
    "trailing comment": "$title\n        t\n        run_h ! note\n        b.bas\n$end\n",
    "&title": "&title\n        t\n        run_g\n        b.bas\n&end\n",
}


@pytest.mark.skipif(not (SHYFEM.exists() and BASIN.exists()), reason="needs the built shyfem")
@pytest.mark.parametrize("layout", sorted(TITLES))
def test_the_run_name_is_the_line_the_model_takes(tmp_path, layout):
    text = TITLES[layout] + _PARA
    (tmp_path / "t.str").write_bytes(text.encode())
    shutil.copy(BASIN, tmp_path / "b.bas")
    env = dict(
        os.environ, PATH="/usr/bin:" + os.environ.get("PATH", ""), HWLOC_COMPONENTS="-opencl"
    )
    subprocess.run(
        [str(SHYFEM), "t.str"],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )
    written = sorted(p.name for p in tmp_path.glob("*.inf"))
    # The title section's lines as they are in the file (split at \n only,
    # each \r kept), up to its end line.
    lines = text.split("\n")
    end = next(i for i, line in enumerate(lines) if line.lstrip().startswith(("$end", "&end")))
    assert written == [f"{core_title_lines(lines[1:end])[1]}.inf"]
