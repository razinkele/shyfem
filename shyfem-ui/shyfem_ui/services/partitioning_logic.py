"""Pure-logic helpers for the Partitioning page.

This module is the test-friendly extraction of logic that previously lived
inline inside `pages/partitioning.py` reactive handlers. The page wires
these helpers into Shiny reactive state; testing happens here.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from pathlib import Path

#: The partition counts the Partitioning page offers, lowest and highest; its
#: number box and the handler's check share them (SEC-4).
PARTITIONS = (2, 1024)


def analyze_partitions(elem_grd: Path) -> tuple[dict, dict]:
    """Partition stats and the element-to-partition map from shyparts' output.

    shyparts writes ``<grd>.<np>.elem.grd``: the input grid with each
    element's type set to its partition (1..np). It writes no ``.par``
    files, which this used to look for (M-01).

    Returns:
        (stats, partition_map): stats has num_partitions, partition_files and
        elements_per_partition (partition 1 first); partition_map maps an
        element id to its 0-based partition index.
    """
    elem_grd = Path(elem_grd)
    stats: dict = {"num_partitions": 0, "partition_files": [], "elements_per_partition": []}
    pmap: dict[int, int] = {}
    if not elem_grd.is_file():
        return stats, pmap
    counts: dict[int, int] = {}
    with open(elem_grd) as f:
        for line in f:
            parts = line.split()
            if len(parts) < 3 or parts[0] != "2":
                continue
            try:
                elem_id, part = int(parts[1]), int(parts[2])
            except ValueError:
                continue
            pmap[elem_id] = part - 1
            counts[part] = counts.get(part, 0) + 1
    if counts:
        n = max(counts)
        stats["num_partitions"] = n
        stats["partition_files"] = [str(elem_grd)]
        stats["elements_per_partition"] = [counts.get(k, 0) for k in range(1, n + 1)]
    return stats, pmap


def stage_grid(
    grd_file: Path, output_dir: Path, *, folder: str = "output folder"
) -> tuple[Path, bool]:
    """The grid shyparts should run on, inside ``output_dir``; (path, created).

    shyparts writes ``<grd>.<np>.node.grd``/``.elem.grd`` next to its INPUT.
    The input is only read-checked (a shared project, a bundled sample), so
    it must never be partitioned in place: when it is not already in the
    write-checked ``output_dir`` it is copied there (``created`` is True).
    What happens to the copy is the caller's: Partitioning removes it when
    shyparts is done, Grid Prep keeps it next to the ``.bas`` it makes.

    ``folder`` names ``output_dir`` in the error text for the caller's page.

    Nothing already at ``output_dir/<name>`` is written over: not a file that
    appears while the copy is made, not the target of a dangling symlink (see
    :func:`_copy_to_new_name`).

    Raises:
        ValueError: ``output_dir`` already holds a different file of that name.
        OSError: the copy failed; nothing is left under the name. An error
            about the copy names ``output_dir/<name>``, one about the source
            names the source.
    """
    import filecmp

    grd_file, output_dir = Path(grd_file), Path(output_dir)
    if grd_file.parent.resolve() == output_dir.resolve():
        return grd_file, False
    staged = output_dir / grd_file.name
    if not os.path.lexists(staged):
        try:
            _copy_to_new_name(grd_file, staged)
            return staged, True
        except FileExistsError:
            pass  # it appeared meanwhile: judged below like one that was there
        except OSError as e:
            # An error about the temporary copy names the grid instead; one
            # about the source (missing, unreadable, a folder) is left as it is.
            names = [_instead_of_temporary(n, staged) for n in (e.filename, e.filename2)]
            if e.errno is None or names == [e.filename, e.filename2]:
                raise
            raise OSError(e.errno, e.strerror, names[0], None, names[1]) from e
    # filecmp caches by (type, size, mtime): a source edited with the same size and
    # mtime (cp -p, archive extraction) would get a stale "identical" answer.
    filecmp.clear_cache()
    if staged.is_file() and filecmp.cmp(staged, grd_file, shallow=False):
        return staged, False
    raise ValueError(
        f"The {folder} already has a different {grd_file.name}; choose another {folder}"
    )


_TMP_PREFIX, _TMP_SUFFIX = ".stage.", ".part"


def _instead_of_temporary(name, staged: Path):
    """``str(staged)`` if ``name`` is a temporary file of :func:`_copy_to_new_name`."""
    if not isinstance(name, (str, bytes)):
        return name
    p = Path(os.path.abspath(os.fsdecode(name)))
    if (
        p.parent == Path(os.path.abspath(staged.parent))
        and p.name.startswith(_TMP_PREFIX)
        and p.name.endswith(_TMP_SUFFIX)
    ):
        return str(staged)
    return name


def _copy_to_new_name(src: Path, dest: Path) -> None:
    """Copy ``src`` to ``dest``, a name that must not exist yet.

    The copy is written under a temporary name in ``dest``'s folder and
    hard-linked to ``dest``, which fails if ``dest`` exists by then (also as a
    dangling symlink): ``dest`` appears complete or not at all, and a failed
    copy leaves nothing under it. On a file system without hard links ``dest``
    is created with ``O_EXCL`` instead (removed again if the copy fails, unless
    another writer has replaced it by then).

    Raises:
        FileExistsError: ``dest`` exists.
        OSError: the copy failed.
    """
    # A short fixed name (hidden, not .grd, so no picker lists it): one built
    # from dest.name would pass the 255-byte limit for a name near it.
    fd, tmp_name = tempfile.mkstemp(prefix=_TMP_PREFIX, suffix=_TMP_SUFFIX, dir=dest.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copy2(src, tmp)
        try:
            os.link(tmp, dest)
        except FileExistsError:
            raise
        except OSError:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            mine = None
            out = os.open(dest, flags, 0o666)
            try:
                mine = os.fstat(out)
                with os.fdopen(out, "wb") as f, open(tmp, "rb") as g:
                    shutil.copyfileobj(g, f)
                shutil.copystat(tmp, dest)
            except BaseException as e:
                # Remove only the file this copy created: an upload may have
                # replaced the name meanwhile (Files uploads use os.replace).
                with contextlib.suppress(OSError):
                    now = os.lstat(dest)
                    if mine and (now.st_dev, now.st_ino) == (mine.st_dev, mine.st_ino):
                        dest.unlink()
                if isinstance(e, OSError) and e.errno is not None and e.filename is None:
                    # copyfileobj's errors name no file: name them as copy2 does.
                    raise OSError(e.errno, e.strerror, str(src), None, str(dest)) from e
                raise
    finally:
        # A temporary file that cannot be removed must not turn a made copy
        # into a failure (a retry would then find it and call it not ours).
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def collect_shyparts_outputs(grd_file: Path, output_dir: Path, np_val: int) -> list[str]:
    """shyparts' output files in ``output_dir`` for the staged ``grd_file``.

    ``<grd>.<np>.node.grd``, ``<grd>.<np>.elem.grd`` and
    ``partition.<np>.txt``; only listed, never moved (see stage_grid).
    """
    grd_file, output_dir = Path(grd_file), Path(output_dir)
    stem = grd_file.name[: -len(grd_file.suffix)] if grd_file.suffix else grd_file.name
    names = [f"{stem}.{np_val}.node.grd", f"{stem}.{np_val}.elem.grd", f"partition.{np_val}.txt"]
    return [str(output_dir / n) for n in names if (output_dir / n).is_file()]


def compute_load_balance(elements: list[int]) -> dict:
    """Compute load-balance metrics from per-partition element counts.

    Args:
        elements: List of element counts, one per partition.

    Returns:
        Dict with: n_parts, avg, min, max, imbalance_pct, labels (list of "P0".."Pn"),
        is_empty (True if elements is empty or all zero).
    """
    n_parts = len(elements)
    if n_parts == 0 or sum(elements) == 0:
        return {
            "n_parts": n_parts,
            "avg": 0.0,
            "min": 0,
            "max": 0,
            "imbalance_pct": 0.0,
            "labels": [f"P{i}" for i in range(n_parts)],
            "is_empty": True,
        }
    avg = sum(elements) / n_parts
    e_min = min(elements)
    e_max = max(elements)
    imbalance_pct = (e_max - e_min) / avg * 100.0 if avg > 0 else 0.0
    return {
        "n_parts": n_parts,
        "avg": avg,
        "min": e_min,
        "max": e_max,
        "imbalance_pct": imbalance_pct,
        "labels": [f"P{i}" for i in range(n_parts)],
        "is_empty": False,
    }


def validate_partition_files(files: list[str | Path]) -> list[tuple[str, str]]:
    """Check existence + size of each partition file.

    Args:
        files: Paths (string or Path) to partition files.

    Returns:
        List of (filename, status) tuples where status is either
        "<n> bytes - OK" or "MISSING".
    """
    results: list[tuple[str, str]] = []
    for f in files:
        path = Path(f)
        if path.exists():
            size = path.stat().st_size
            results.append((path.name, f"{size:,} bytes - OK"))
        else:
            results.append((path.name, "MISSING"))
    return results
