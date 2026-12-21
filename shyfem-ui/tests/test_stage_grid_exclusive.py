"""stage_grid never writes over a file it did not create (PR #474 review).

It checked that ``<output_dir>/<name>`` was absent and then copied onto that
name, so a file appearing in between was replaced, a copy that failed half-way
stayed behind as a "different" grid that refused every retry, and a dangling
symlink was written through to its target. The copy is now made under a
temporary name and linked into place, which fails when the name exists.
"""

import errno
import os
import shutil

import pytest

from shyfem_ui.services import partitioning_logic
from shyfem_ui.services.partitioning_logic import stage_grid

NAME = "mesh.grd"


@pytest.fixture
def dirs(tmp_path):
    src, out = tmp_path / "src", tmp_path / "out"
    src.mkdir()
    out.mkdir()
    (src / NAME).write_bytes(b"new grid\n")
    return src, out


def _left(out):
    return sorted(p.name for p in out.iterdir())


def test_a_file_appearing_during_the_copy_is_kept(dirs, monkeypatch):
    src, out = dirs
    real_copy2 = shutil.copy2

    def racing_copy2(a, b, *k, **kw):
        # Another writer creates the name while this copy is being made.
        (out / NAME).write_bytes(b"theirs\n")
        return real_copy2(a, b, *k, **kw)

    monkeypatch.setattr(shutil, "copy2", racing_copy2)
    with pytest.raises(ValueError, match=f"already has a different {NAME}"):
        stage_grid(src / NAME, out)
    assert (out / NAME).read_bytes() == b"theirs\n"
    assert _left(out) == [NAME]  # no temporary file left


def test_an_identical_file_appearing_during_the_copy_is_reused(dirs, monkeypatch):
    src, out = dirs
    real_copy2 = shutil.copy2

    def racing_copy2(a, b, *k, **kw):
        (out / NAME).write_bytes(b"new grid\n")
        return real_copy2(a, b, *k, **kw)

    monkeypatch.setattr(shutil, "copy2", racing_copy2)
    assert stage_grid(src / NAME, out) == (out / NAME, False)
    assert _left(out) == [NAME]


def test_a_failed_copy_leaves_nothing_and_a_retry_works(dirs, monkeypatch):
    src, out = dirs
    real_copy2 = shutil.copy2

    def full_disk(a, b, *k, **kw):
        with open(b, "wb") as f:
            f.write(b"new g")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(shutil, "copy2", full_disk)
    with pytest.raises(OSError):
        stage_grid(src / NAME, out)
    assert _left(out) == []
    monkeypatch.setattr(shutil, "copy2", real_copy2)
    assert stage_grid(src / NAME, out) == (out / NAME, True)
    assert (out / NAME).read_bytes() == b"new grid\n"


def test_a_dangling_symlink_is_refused_not_written_through(dirs, tmp_path):
    src, out = dirs
    target = tmp_path / "elsewhere.grd"
    (out / NAME).symlink_to(target)
    with pytest.raises(ValueError, match=f"already has a different {NAME}"):
        stage_grid(src / NAME, out)
    assert not target.exists()
    assert (out / NAME).is_symlink()


def test_the_copy_keeps_the_source_mode_and_mtime(dirs):
    src, out = dirs
    os.chmod(src / NAME, 0o640)
    os.utime(src / NAME, (1_000_000_000, 1_000_000_000))
    staged, created = stage_grid(src / NAME, out)
    assert created and staged.read_bytes() == b"new grid\n"
    assert (staged.stat().st_mode & 0o777, staged.stat().st_mtime) == (0o640, 1_000_000_000)
    assert _left(out) == [NAME]


def test_a_name_near_the_length_limit_is_copied(dirs):
    # The temporary name must not be longer than the grid's own: a 250-byte
    # name copied before the temporary name existed.
    src, out = dirs
    long_name = "g" * 246 + ".grd"
    (src / long_name).write_bytes(b"new grid\n")
    assert stage_grid(src / long_name, out) == (out / long_name, True)
    assert _left(out) == [long_name]


class TestWithoutHardLinks:
    """A file system without hard links: the name is created exclusively."""

    @pytest.fixture(autouse=True)
    def _no_link(self, monkeypatch):
        def no_link(*a, **k):
            raise PermissionError(errno.EPERM, "Operation not permitted")

        monkeypatch.setattr(partitioning_logic.os, "link", no_link)

    def test_copies(self, dirs):
        src, out = dirs
        assert stage_grid(src / NAME, out) == (out / NAME, True)
        assert (out / NAME).read_bytes() == b"new grid\n"
        assert _left(out) == [NAME]

    def test_keeps_a_file_appearing_during_the_copy(self, dirs, monkeypatch):
        src, out = dirs
        real_copy2 = shutil.copy2

        def racing_copy2(a, b, *k, **kw):
            (out / NAME).write_bytes(b"theirs\n")
            return real_copy2(a, b, *k, **kw)

        monkeypatch.setattr(shutil, "copy2", racing_copy2)
        with pytest.raises(ValueError):
            stage_grid(src / NAME, out)
        assert (out / NAME).read_bytes() == b"theirs\n"
        assert _left(out) == [NAME]

    def test_a_failed_copy_leaves_nothing(self, dirs, monkeypatch):
        src, out = dirs

        def full_disk(*a, **k):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(shutil, "copyfileobj", full_disk)
        with pytest.raises(OSError):
            stage_grid(src / NAME, out)
        assert _left(out) == []

    def test_a_failed_copy_keeps_a_file_that_replaced_it(self, dirs, monkeypatch):
        # A Files upload replaces the name (os.replace) while this copy is being
        # written, then the copy fails: the cleanup must not delete the upload.
        src, out = dirs

        def upload_then_fail(*a, **k):
            upload = out / ".upload.tmp"
            upload.write_bytes(b"uploaded\n")
            os.replace(upload, out / NAME)
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(shutil, "copyfileobj", upload_then_fail)
        with pytest.raises(OSError):
            stage_grid(src / NAME, out)
        assert (out / NAME).read_bytes() == b"uploaded\n"
        assert _left(out) == [NAME]

    def test_a_failed_write_names_the_source_and_the_grid(self, dirs, monkeypatch):
        # copyfileobj's errors carry no file name; shutil.copy2 (and main) name
        # the source and the destination.
        src, out = dirs

        def too_large(*a, **k):
            raise OSError(errno.EFBIG, "File too large")

        monkeypatch.setattr(shutil, "copyfileobj", too_large)
        with pytest.raises(OSError) as info:
            stage_grid(src / NAME, out)
        assert info.value.errno == errno.EFBIG
        assert (info.value.filename, info.value.filename2) == (str(src / NAME), str(out / NAME))
        assert _left(out) == []

    def test_an_error_that_names_a_file_keeps_it(self, dirs, monkeypatch):
        src, out = dirs
        real_copystat = shutil.copystat

        def refused(a, b, **k):
            if os.path.basename(b) != NAME:  # copy2's own call, on the temporary file
                return real_copystat(a, b, **k)
            raise PermissionError(errno.EPERM, "Operation not permitted", str(b))

        monkeypatch.setattr(shutil, "copystat", refused)
        with pytest.raises(PermissionError) as info:
            stage_grid(src / NAME, out)
        assert (info.value.filename, info.value.filename2) == (str(out / NAME), None)
        assert _left(out) == []

    def test_a_failed_copy_whose_name_was_removed_reports_its_own_error(self, dirs, monkeypatch):
        # The name is removed by someone else during the copy, then the copy
        # fails: the cleanup finds nothing, and the copy's error is the one raised.
        src, out = dirs

        def removed_then_full(*a, **k):
            (out / NAME).unlink()
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(shutil, "copyfileobj", removed_then_full)
        with pytest.raises(OSError) as info:
            stage_grid(src / NAME, out)
        assert info.value.errno == errno.ENOSPC
        assert _left(out) == []


def test_the_mode_and_mtime_are_kept_without_hard_links(dirs, monkeypatch):
    src, out = dirs

    def no_link(*a, **k):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(partitioning_logic.os, "link", no_link)
    os.chmod(src / NAME, 0o640)
    os.utime(src / NAME, (1_000_000_000, 1_000_000_000))
    staged, created = stage_grid(src / NAME, out)
    assert created
    assert (staged.stat().st_mode & 0o777, staged.stat().st_mtime) == (0o640, 1_000_000_000)


@pytest.mark.parametrize("no_link", [False, True])
def test_an_interrupted_copy_leaves_nothing(dirs, monkeypatch, no_link):
    # Not only an Exception: an interrupt during the copy cleans up too.
    src, out = dirs
    if no_link:

        def refuse(*a, **k):
            raise PermissionError(errno.EPERM, "Operation not permitted")

        monkeypatch.setattr(partitioning_logic.os, "link", refuse)
        target = "copyfileobj"
    else:
        target = "copy2"

    def interrupted(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(shutil, target, interrupted)
    with pytest.raises(KeyboardInterrupt):
        stage_grid(src / NAME, out)
    assert _left(out) == []


_ROOT = os.geteuid() == 0


@pytest.mark.skipif(_ROOT, reason="root writes into a read-only folder")
def test_an_identical_grid_in_a_read_only_folder_is_reused(dirs):
    src, out = dirs
    (out / NAME).write_bytes(b"new grid\n")
    out.chmod(0o555)
    try:
        assert stage_grid(src / NAME, out) == (out / NAME, False)
    finally:
        out.chmod(0o755)


@pytest.mark.skipif(_ROOT, reason="root writes into a read-only folder")
def test_a_failed_copy_names_the_grid_not_the_temporary_file(dirs):
    src, out = dirs
    out.chmod(0o555)
    try:
        with pytest.raises(PermissionError) as info:
            stage_grid(src / NAME, out)
    finally:
        out.chmod(0o755)
    assert info.value.filename == str(out / NAME)
    assert ".part" not in str(info.value)


def _missing(src):
    (src / NAME).unlink()


def _a_folder(src):
    (src / NAME).unlink()
    (src / NAME).mkdir()


def _unreadable(src):
    if _ROOT:
        pytest.skip("root reads an unreadable file")
    (src / NAME).chmod(0)


@pytest.mark.parametrize(
    "spoil, error",
    [
        (_missing, FileNotFoundError),
        (_a_folder, IsADirectoryError),
        (_unreadable, PermissionError),
    ],
)
def test_a_problem_with_the_source_names_the_source(dirs, spoil, error):
    # The source is the user's pick: an error about it must not blame the
    # output folder, as the rewording for the temporary file once did.
    src, out = dirs
    spoil(src)
    with pytest.raises(error) as info:
        stage_grid(src / NAME, out)
    assert info.value.filename == str(src / NAME)
    assert str(out) not in str(info.value)
    assert _left(out) == []


def test_a_source_named_like_a_temporary_file_keeps_its_name(dirs):
    # Only a temporary file in the output folder is renamed in the error.
    src, out = dirs
    with pytest.raises(FileNotFoundError) as info:
        stage_grid(src / ".stage.abc.part", out)
    assert info.value.filename == str(src / ".stage.abc.part")


def test_a_full_disk_names_the_source_and_the_grid(dirs, monkeypatch):
    # shutil reports a failed write with both files (source -> destination);
    # the destination there is the temporary file.
    src, out = dirs

    def full(s, d, **kw):
        raise OSError(errno.ENOSPC, "No space left on device", str(s), None, str(d))

    monkeypatch.setattr(partitioning_logic.shutil, "copy2", full)
    with pytest.raises(OSError) as info:
        stage_grid(src / NAME, out)
    assert info.value.errno == errno.ENOSPC
    assert (info.value.filename, info.value.filename2) == (str(src / NAME), str(out / NAME))
    assert ".part" not in str(info.value)
    assert _left(out) == []


def test_a_failed_removal_of_the_temporary_file_does_not_undo_the_copy(dirs, monkeypatch):
    src, out = dirs
    real_unlink = partitioning_logic.Path.unlink

    def stuck(self, *a, **k):
        if self.name.endswith(".part"):
            raise PermissionError(errno.EPERM, "Operation not permitted")
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(partitioning_logic.Path, "unlink", stuck)
    assert stage_grid(src / NAME, out) == (out / NAME, True)
    assert (out / NAME).read_bytes() == b"new grid\n"
