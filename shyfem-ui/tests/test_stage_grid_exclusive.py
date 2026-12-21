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
