"""A project clone is checked before it is copied and leaves nothing behind.

Cloning copied the whole project folder first, the box-model cache included,
and checked the project storage limit only afterwards, when the database
records were written. Nothing looked at the free disk space, and a copy that
failed half-way, or a closed tab that cancelled it, left a folder that no
project row points at: counted by no quota and shown on no page.

Now ``clone_project`` measures the copy first, with the same rules the copy
and the storage limit use, refuses a clone over the project storage limit or
one that would leave less than the reserve free, skips the box-model cache,
copies links as links and removes a partial copy. ``clone_and_register``
runs the copy and writes the records as one unit, which the page awaits
through ``asyncio.shield``.
"""

from __future__ import annotations

import asyncio
import os
import stat
from collections import namedtuple
from pathlib import Path

import pytest

from shyfem_ui.services import project_export
from shyfem_ui.services.file_service import _project_files_on_disk
from shyfem_ui.services.project_export import clone_project

META = {"name": "Src", "description": "d", "grids": [], "simulations": [], "files": []}

_Usage = namedtuple("_Usage", "total used free")


def _source(tmp_path: Path) -> Path:
    """A project with counted files, files the clone skips and two links."""
    src = tmp_path / "src"
    (src / "INPUT").mkdir(parents=True)
    (src / "a.str").write_bytes(b"s" * 100)
    (src / "INPUT" / "bc.dat").write_bytes(b"b" * 50)
    (src / "run.stdout").write_bytes(b"o" * 1000)  # excluded extension
    (src / ".project_summary.json").write_bytes(b"{}")  # copied, not counted
    cache = src / ".boxmodel_cache" / "run1"
    cache.mkdir(parents=True)
    (cache / "data.parquet").write_bytes(b"c" * 5000)
    nested = src / "INPUT" / ".boxmodel_cache"
    nested.mkdir()
    (nested / "x.parquet").write_bytes(b"c" * 700)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big.dat").write_bytes(b"x" * 9000)
    os.symlink(outside / "big.dat", src / "link_to_file.dat")
    os.symlink(outside, src / "link_to_dir")
    return src


def _regular_bytes(root: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            st = os.lstat(Path(dirpath) / name)
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
    return total


def _counted(root: Path) -> int:
    return sum(size for _rel, size in _project_files_on_disk(root))


def _entries(base: Path) -> list[str]:
    return sorted(p.name for p in base.iterdir()) if base.exists() else []


def test_the_clone_skips_the_cache_and_copies_links_as_links(tmp_path):
    src = _source(tmp_path)
    result = clone_project(src, META, tmp_path / "projects")
    clone = Path(result["work_dir"])
    assert not (clone / ".boxmodel_cache").exists()
    assert not (clone / "INPUT" / ".boxmodel_cache").exists()
    assert not (clone / "run.stdout").exists()
    assert (clone / "a.str").read_bytes() == b"s" * 100
    assert (clone / ".project_summary.json").exists()
    assert (clone / "link_to_file.dat").is_symlink()
    assert (clone / "link_to_dir").is_symlink()


def test_the_measured_bytes_are_the_bytes_the_copy_writes(tmp_path):
    src = _source(tmp_path)
    copy_bytes = project_export._clone_copy_bytes(src)
    counted = project_export._clone_counted_bytes(src)
    result = clone_project(src, META, tmp_path / "projects")
    clone = Path(result["work_dir"])
    assert copy_bytes == _regular_bytes(clone) == 100 + 50 + 2
    # The storage limit is checked again on the clone when its records are
    # written; the check before the copy counts the same files.
    assert counted == _counted(clone) == 150


@pytest.mark.parametrize("limit, refused", [(149, True), (150, False)])
def test_the_storage_limit_is_checked_before_the_copy(tmp_path, limit, refused):
    src = _source(tmp_path)
    base = tmp_path / "projects"
    if refused:
        with pytest.raises(ValueError, match="storage limit"):
            clone_project(src, META, base, max_bytes=limit)
        assert _entries(base) == []
    else:
        result = clone_project(src, META, base, max_bytes=limit)
        assert Path(result["work_dir"]).is_dir()


@pytest.mark.parametrize("free, refused", [(152 + 1000 - 1, True), (152 + 1000, False)])
def test_the_free_space_and_the_reserve_are_checked_before_the_copy(
    tmp_path, monkeypatch, free, refused
):
    src = _source(tmp_path)
    base = tmp_path / "projects"
    monkeypatch.setattr(
        project_export.shutil, "disk_usage", lambda path: _Usage(10**9, 10**9 - free, free)
    )
    if refused:
        with pytest.raises(ValueError, match="free disk space"):
            clone_project(src, META, base, min_free_bytes=1000)
        assert _entries(base) == []
    else:
        result = clone_project(src, META, base, min_free_bytes=1000)
        assert Path(result["work_dir"]).is_dir()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file of mode 000")
def test_a_copy_that_fails_half_way_leaves_no_folder(tmp_path):
    src = _source(tmp_path)
    base = tmp_path / "projects"
    base.mkdir()
    (base / "Other").mkdir()  # a folder this clone did not make
    unreadable = src / "INPUT" / "bc.dat"
    unreadable.chmod(0)  # copytree copies the rest, then raises
    try:
        with pytest.raises(OSError):
            clone_project(src, META, base)
    finally:
        unreadable.chmod(0o644)
    assert _entries(base) == ["Other"]


def test_a_name_taken_by_another_folder_is_not_removed(tmp_path, monkeypatch):
    src = _source(tmp_path)
    base = tmp_path / "projects"
    base.mkdir()
    taken = base / "Src_(Copy)"
    taken.mkdir()
    (taken / "keep.txt").write_text("someone else's")
    # The time stamped name is taken too: the clone must fail, not delete it.
    monkeypatch.setattr(project_export, "_sanitize_dirname", lambda name: "Src_(Copy)")
    with pytest.raises(FileExistsError):
        clone_project(src, META, base)
    assert (taken / "keep.txt").read_text() == "someone else's"


async def test_clone_and_register_removes_the_folder_when_the_records_fail(tmp_path, monkeypatch):
    src = _source(tmp_path)
    base = tmp_path / "projects"

    def failing_records(result, owner_id):
        raise ValueError("records failed")

    monkeypatch.setattr(project_export, "create_project_records", failing_records)
    with pytest.raises(ValueError, match="records failed"):
        await project_export.clone_and_register(src, META, base, owner_id=7)
    assert _entries(base) == []


async def test_clone_and_register_writes_the_records_even_if_the_caller_is_cancelled(
    tmp_path, monkeypatch
):
    src = _source(tmp_path)
    release = asyncio.Event()
    loop = asyncio.get_running_loop()
    recorded: list = []
    real_clone = project_export.clone_project

    def slow_clone(*args, **kwargs):
        asyncio.run_coroutine_threadsafe(release.wait(), loop).result(timeout=10)
        return real_clone(*args, **kwargs)

    monkeypatch.setattr(project_export, "clone_project", slow_clone)
    monkeypatch.setattr(
        project_export,
        "create_project_records",
        lambda result, owner_id: recorded.append((owner_id, Path(result["work_dir"]).is_dir())),
    )

    async def caller():
        await asyncio.shield(
            project_export.clone_and_register(src, META, tmp_path / "projects", owner_id=7)
        )

    task = asyncio.create_task(caller())
    await asyncio.sleep(0.05)  # the copy is waiting in its thread
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert recorded == []
    release.set()
    for _ in range(100):
        if recorded:
            break
        await asyncio.sleep(0.05)
    assert recorded == [(7, True)]


async def test_clone_and_register_takes_the_limits_from_the_settings(tmp_path, monkeypatch):
    src = _source(tmp_path)
    seen = {}

    def spy(*args, **kwargs):
        seen.update(kwargs)
        raise ValueError("stop here")

    monkeypatch.setenv("SHYFEM_UI_MAX_PROJECT_STORAGE_MB", "3")
    monkeypatch.setenv("SHYFEM_UI_MIN_FREE_DISK_MB", "7")
    import shyfem_ui.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "_config", None)
    monkeypatch.setattr(project_export, "clone_project", spy)
    with pytest.raises(ValueError, match="stop here"):
        await project_export.clone_and_register(src, META, tmp_path / "projects", owner_id=7)
    assert seen == {"max_bytes": 3 * 1024 * 1024, "min_free_bytes": 7 * 1024 * 1024}
