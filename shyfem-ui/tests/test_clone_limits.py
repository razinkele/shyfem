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
import shutil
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
    """A project with counted files, files and folders the clone skips and
    two links."""
    src = tmp_path / "src"
    (src / "INPUT").mkdir(parents=True)
    (src / "a.str").write_bytes(b"s" * 100)
    (src / "INPUT" / "bc.dat").write_bytes(b"b" * 50)
    (src / "run.stdout").write_bytes(b"o" * 1000)  # excluded extension
    (src / "results.job").mkdir()  # a folder the copy skips, by its suffix
    (src / "results.job" / "large.dat").write_bytes(b"j" * 3000)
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


def _no_reserve(monkeypatch):
    """clone_and_register reads the settings; with the 2048 MB default a test
    would depend on the free space of the machine it runs on."""
    import shyfem_ui.config as cfg_mod

    monkeypatch.setenv("SHYFEM_UI_MIN_FREE_DISK_MB", "0")
    monkeypatch.setattr(cfg_mod, "_config", None)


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
        assert not base.exists()  # a refusal writes nothing, not even the base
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
        assert not base.exists()  # a refusal writes nothing, not even the base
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


@pytest.mark.parametrize("kind", ["limit", "free space"])
def test_a_refused_clone_never_starts_the_copy(tmp_path, monkeypatch, kind):
    src = _source(tmp_path)

    def no_copy(*args, **kwargs):
        raise AssertionError("the copy started before the check")

    monkeypatch.setattr(project_export.shutil, "copytree", no_copy)
    kwargs = {"max_bytes": 1} if kind == "limit" else {"min_free_bytes": 10**18}
    with pytest.raises(ValueError):
        clone_project(src, META, tmp_path / "projects", **kwargs)


def test_two_clones_at_once_cannot_both_use_the_reserve(tmp_path, monkeypatch):
    """The second clone counts the bytes the first is still copying."""
    import threading

    src = _source(tmp_path)
    base = tmp_path / "projects"
    needed = project_export._clone_copy_bytes(src)  # 152
    free = 2 * needed + 1000 - 1  # room for one copy and the reserve, not two
    monkeypatch.setattr(
        project_export.shutil, "disk_usage", lambda path: _Usage(10**9, 10**9 - free, free)
    )
    real_copytree = shutil.copytree
    in_copy, release = threading.Event(), threading.Event()

    def held_copytree(*args, **kwargs):
        in_copy.set()
        assert release.wait(10)
        return real_copytree(*args, **kwargs)

    monkeypatch.setattr(project_export.shutil, "copytree", held_copytree)
    first: list = []
    t = threading.Thread(
        target=lambda: first.append(clone_project(src, META, base, min_free_bytes=1000))
    )
    t.start()
    try:
        assert in_copy.wait(10)  # the first clone is copying
        with pytest.raises(ValueError, match="free disk space"):
            clone_project(src, META, base, new_name="Second", min_free_bytes=1000)
    finally:
        release.set()
        t.join(10)
    assert len(first) == 1 and Path(first[0]["work_dir"]).is_dir()
    # Once the first copy is done, its bytes are no longer held back.
    assert project_export._clone_in_flight == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file of mode 000")
def test_a_failed_copy_removes_read_only_folders_too(tmp_path):
    src = _source(tmp_path)
    # copytree copies the rest after a file fails, modes included: the
    # clone gets a read-only folder holding a link to a folder outside.
    guarded = tmp_path / "guarded"
    guarded.mkdir(mode=0o555)
    ro = src / "aaa_ro"
    ro.mkdir()
    (ro / "f.dat").write_bytes(b"r")
    os.symlink(guarded, ro / "link_out")
    ro.chmod(0o555)
    unreadable = src / "INPUT" / "bc.dat"
    unreadable.chmod(0)
    base = tmp_path / "projects"
    try:
        with pytest.raises(OSError):
            clone_project(src, META, base)
        # The cleanup made the clone's folders writable, not the link's target.
        assert stat.S_IMODE(guarded.stat().st_mode) == 0o555
    finally:
        unreadable.chmod(0o644)
        ro.chmod(0o755)
        guarded.chmod(0o755)
    assert _entries(base) == []


def test_the_cleanup_does_not_follow_a_link_in_place_of_the_folder(tmp_path):
    target = tmp_path / "elsewhere"
    (target / "sub").mkdir(parents=True)
    (target / "sub" / "f.dat").write_bytes(b"k")
    (target / "sub").chmod(0o555)
    target.chmod(0o555)
    link = tmp_path / "Src__Copy_"
    os.symlink(target, link)
    try:
        project_export._remove_tree(link)
        modes = [stat.S_IMODE(p.stat().st_mode) for p in (target, target / "sub")]
    finally:
        target.chmod(0o755)
        (target / "sub").chmod(0o755)
    assert modes == [0o555, 0o555]
    assert (target / "sub" / "f.dat").read_bytes() == b"k"


def test_a_clone_into_the_source_folder_does_not_copy_itself(tmp_path):
    src = _source(tmp_path)
    # A deeper folder of the clone's name is the user's, and is copied.
    deeper = src / "INPUT" / project_export._sanitize_dirname("Src (Copy)")
    deeper.mkdir()
    (deeper / "d.dat").write_bytes(b"d")
    result = clone_project(src, META, src)
    clone = Path(result["work_dir"])
    assert clone.parent == src
    assert not (clone / clone.name).exists()
    assert (clone / "INPUT" / clone.name / "d.dat").read_bytes() == b"d"
    assert sorted(p.name for p in clone.iterdir()) == sorted(
        p.name
        for p in src.iterdir()
        if p.name not in {clone.name, ".boxmodel_cache", "run.stdout", "results.job"}
    )


@pytest.mark.parametrize(
    "exc, shown",
    [
        (ValueError("the project's files (9 MB) exceed the project storage limit (5 MB)"), "9 MB"),
        (FileExistsError(17, "File exists", "/srv/data/alice/projects/Src__Copy_"), "same name"),
        (PermissionError(13, "Permission denied", "/home/bob/projects/src/INPUT"), "server log"),
        (OSError(28, "No space left on device", "/home/bob/x"), "server log"),
    ],
)
def test_the_message_for_the_user_names_no_server_folder(exc, shown):
    msg = project_export.clone_failure_message(exc)
    assert shown in msg
    assert "/" not in msg


async def test_clone_and_register_logs_a_failed_copy_itself(tmp_path, monkeypatch, caplog):
    """A copy that fails after the tab closed has no page left to log it."""
    src = _source(tmp_path)

    def broken(*args, **kwargs):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(project_export, "clone_project", broken)
    with caplog.at_level("WARNING", logger="shyfem_ui.services.project_export"):
        with pytest.raises(OSError):
            await project_export.clone_and_register(src, META, tmp_path / "p", owner_id=7)
    assert any("Input/output error" in r.getMessage() or r.exc_info for r in caplog.records)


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
    _no_reserve(monkeypatch)
    src = _source(tmp_path)
    ro = src / "ro"  # copied with its mode
    ro.mkdir()
    (ro / "f.dat").write_bytes(b"r")
    ro.chmod(0o555)
    base = tmp_path / "projects"

    def failing_records(result, owner_id):
        raise ValueError("records failed")

    monkeypatch.setattr(project_export, "create_project_records", failing_records)
    try:
        with pytest.raises(ValueError, match="records failed"):
            await project_export.clone_and_register(src, META, base, owner_id=7)
    finally:
        ro.chmod(0o755)
    assert _entries(base) == []


async def test_clone_and_register_logs_a_copy_cut_off_by_cancellation(
    tmp_path, monkeypatch, caplog
):
    """At worker shutdown the shielded unit is cancelled too: the copy thread
    finishes, the records are never written. That must be in the log."""
    import threading

    started, release = threading.Event(), threading.Event()

    def held_clone(*args, **kwargs):
        started.set()
        assert release.wait(10)
        return {"name": "x", "work_dir": tmp_path / "x"}

    monkeypatch.setattr(project_export, "clone_project", held_clone)
    task = asyncio.create_task(
        project_export.clone_and_register(tmp_path, META, tmp_path / "p", owner_id=7)
    )
    try:
        assert await asyncio.to_thread(started.wait, 10)
        with caplog.at_level("WARNING", logger="shyfem_ui.services.project_export"):
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    finally:
        release.set()
    assert any("cancelled" in r.getMessage() for r in caplog.records)


async def test_clone_and_register_writes_the_records_even_if_the_caller_is_cancelled(
    tmp_path, monkeypatch
):
    _no_reserve(monkeypatch)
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


def test_the_page_shows_only_the_message_for_the_user():
    import ast
    import inspect

    from shyfem_ui.pages import home

    tree = ast.parse(inspect.getsource(home))
    fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_do_clone"
    )
    shown = [
        ast.unparse(c)
        for c in ast.walk(fn)
        if isinstance(c, ast.Call) and ast.unparse(c.func).endswith("notification_show")
    ]
    failed = [s for s in shown if "Clone failed" in s]
    assert failed and all("clone_failure_message(e)" in s for s in failed), failed


def test_the_clone_belongs_to_the_user_who_made_it():
    import ast
    import inspect

    from shyfem_ui.pages import home

    tree = ast.parse(inspect.getsource(home))
    fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_do_clone"
    )
    calls = [
        c
        for c in ast.walk(fn)
        if isinstance(c, ast.Call) and ast.unparse(c.func) == "clone_and_register"
    ]
    assert len(calls) == 1
    owner = [ast.unparse(k.value) for k in calls[0].keywords if k.arg == "owner_id"]
    assert owner == ["_writer['id'] if _writer else None"]

    # ... and _writer is the server-checked identity of this session as it
    # stands at the write. In server mode each _user() call re-validates the
    # session against the database: _usr is read for the project read, and
    # _writer after it, so a logout, a deactivation or a demotion to a
    # tutorial account in between is refused. The identity check, the target
    # folder and the owner judge _writer.
    def assigned(name):
        return [
            a
            for a in ast.walk(fn)
            if isinstance(a, ast.Assign) and [ast.unparse(t) for t in a.targets] == [name]
        ]

    usr, writer = assigned("_usr"), assigned("_writer")
    assert [ast.unparse(a.value) for a in usr + writer] == ["_user()", "_user()"]
    reads = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and ast.unparse(c.func) == "_user"]
    assert len(reads) == 2, "the clone must read the user exactly twice"
    load = [
        c
        for c in ast.walk(fn)
        if isinstance(c, ast.Call) and ast.unparse(c.func) == "load_project_context"
    ]
    assert [ast.unparse(k.value) for k in load[0].keywords if k.arg == "user"] == ["_usr"]
    assert load[0].lineno < writer[0].lineno, "the write's read must come after the project read"
    for name in ("identity_denied_reason", "config.user_projects_root"):
        args = [
            [ast.unparse(a) for a in c.args]
            for c in ast.walk(fn)
            if isinstance(c, ast.Call) and ast.unparse(c.func) == name
        ]
        assert args == [["_writer"]], (name, args)
    # Nothing is awaited between that read and the copy: another session's
    # logout or deactivation could run there.
    awaits = [
        a.lineno
        for a in ast.walk(fn)
        if isinstance(a, ast.Await) and writer[0].lineno < a.lineno < calls[0].lineno
    ]
    copy_await = [
        a.lineno for a in ast.walk(fn) if isinstance(a, ast.Await) and calls[0] in list(ast.walk(a))
    ]
    assert [ln for ln in awaits if ln not in copy_await] == [], awaits


def test_the_page_logs_unexpected_errors_with_their_stack():
    import ast
    import inspect

    from shyfem_ui.pages import home

    tree = ast.parse(inspect.getsource(home))
    fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_do_clone"
    )
    logged = [
        c
        for c in ast.walk(fn)
        if isinstance(c, ast.Call)
        and ast.unparse(c.func) == "logger.warning"
        and "failed" in ast.unparse(c.args[0])
    ]
    assert len(logged) == 1
    exc_info = [ast.unparse(k.value) for k in logged[0].keywords if k.arg == "exc_info"]
    assert exc_info == ["not isinstance(e, ValueError)"]
