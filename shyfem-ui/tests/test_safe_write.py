"""A failed save leaves the user's STR or GRD file whole (SVC-9 of the
2026-12-15 review).

``Path.write_text`` truncates first and then writes, so a write that failed
part-way (a full disk) left the file cut short. The failure here is real: a
file-size limit (RLIMIT_FSIZE, SIGXFSZ ignored) makes the kernel refuse the
write past ``_LIMIT`` bytes with EFBIG, the review's stand-in for ENOSPC.
"""

from __future__ import annotations

import contextlib
import errno
import os
import resource
import signal
import stat
from pathlib import Path

import pytest

from shyfem_ui.services import safe_write
from shyfem_ui.services.parser_grd import GrdParser
from shyfem_ui.services.parser_str import StrParser
from shyfem_ui.services.safe_write import write_text_atomic

_LIMIT = 1000


@contextlib.contextmanager
def _file_size_limit(nbytes: int):
    """Writes past ``nbytes`` fail with EFBIG while the block runs."""
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    if hard != resource.RLIM_INFINITY and hard < nbytes:
        pytest.skip(f"hard file-size limit {hard} is below {nbytes}")
    handler = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (nbytes, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        signal.signal(signal.SIGXFSZ, handler)


def _big_str() -> str:
    """A valid STR well over ``_LIMIT`` bytes, ending in a closed section."""
    lines = ["$title", "    big test", "    mesh", "$end", "$para"]
    lines += ["    itanf = 0", "    itend = 86400", "    idt = 300", "$end"]
    for i in range(30):
        lines += [
            f"$bound{i + 1}",
            "    kbound = 1 2",
            f"    boundn = 'input/b_{'x' * 40}.dat'",
            "$end",
        ]
    return "\n".join(lines) + "\n"


def _big_grd() -> str:
    lines = ["0 big test grid", ""]
    lines += [f"1 {i + 1} 0 {i * 10.0} {i * 7.5} -5.0" for i in range(80)]
    lines += [f"2 {i + 1} 0 3 {i + 1} {i + 2} {i + 3} -5.0" for i in range(78)]
    return "\n".join(lines) + "\n"


def _leftovers(folder: Path, keep: set[str]) -> list[str]:
    return sorted(n for n in os.listdir(folder) if n not in keep)


class TestAFailedWriteKeepsTheOldFile:
    def test_the_helper(self, tmp_path):
        path = tmp_path / "user.str"
        path.write_text(_big_str())
        before = path.read_bytes()

        with _file_size_limit(_LIMIT), pytest.raises(OSError) as err:
            write_text_atomic(path, _big_str() + "# one more line\n")

        assert err.value.errno == errno.EFBIG
        assert path.read_bytes() == before
        assert _leftovers(tmp_path, {"user.str"}) == []

    def test_str_parser_save(self, tmp_path):
        path = tmp_path / "user.str"
        path.write_text(_big_str())
        before = path.read_bytes()
        assert len(before) > _LIMIT
        str_file = StrParser.parse(_big_str())
        str_file.set_param("para", "idt", 600)

        with _file_size_limit(_LIMIT), pytest.raises(OSError) as err:
            StrParser.save(str_file, path)

        assert err.value.errno == errno.EFBIG
        assert path.read_bytes() == before
        assert _leftovers(tmp_path, {"user.str"}) == []

    def test_grd_parser_save(self, tmp_path):
        path = tmp_path / "user.grd"
        path.write_text(_big_grd())
        before = path.read_bytes()
        assert len(before) > _LIMIT
        grd = GrdParser.parse(_big_grd())

        with _file_size_limit(_LIMIT), pytest.raises(OSError) as err:
            GrdParser.save(grd, path)

        assert err.value.errno == errno.EFBIG
        assert path.read_bytes() == before
        assert _leftovers(tmp_path, {"user.grd"}) == []

    async def test_str_editor_inline_save(self, monkeypatch, tmp_path):
        from shiny import reactive

        from tests.test_str_editor_review_fixes import _mount_str_editor

        path = tmp_path / "user.str"
        path.write_text(_big_str())
        before = path.read_bytes()
        fake_input, result = _mount_str_editor(monkeypatch, path)
        await reactive.flush()
        from shyfem_ui.components import str_editor

        calls = []
        real_write = str_editor.write_text_atomic

        def spy(*args, **kwargs):
            calls.append(args[0])
            return real_write(*args, **kwargs)

        monkeypatch.setattr(str_editor, "write_text_atomic", spy)

        fake_input.set("editor_content", _big_str().replace("idt = 300", "idt = 600"))
        await reactive.flush()
        with _file_size_limit(_LIMIT):
            fake_input.set("save_btn", 1)
            await reactive.flush()

        assert calls == [path]  # the save did try to write, and failed
        assert path.read_bytes() == before
        assert _leftovers(tmp_path, {"user.str"}) == []
        with reactive.isolate():
            assert result["is_modified"]() is True  # the page still holds the edit


class TestTheReplacedFileIsLikeTheOld:
    def test_the_mode_is_kept(self, tmp_path):
        path = tmp_path / "user.str"
        path.write_text("old\n")
        os.chmod(path, 0o640)

        write_text_atomic(path, "new\n")

        assert path.read_text() == "new\n"
        assert stat.S_IMODE(path.stat().st_mode) == 0o640

    def test_a_new_file_gets_the_mode_open_gives(self, tmp_path):
        reference = tmp_path / "by_write_text.str"
        reference.write_text("x\n")

        write_text_atomic(tmp_path / "new.str", "x\n")

        assert stat.S_IMODE((tmp_path / "new.str").stat().st_mode) == stat.S_IMODE(
            reference.stat().st_mode
        )

    def test_the_group_is_kept_where_the_process_may_set_it(self, tmp_path):
        path = tmp_path / "user.str"
        path.write_text("old\n")
        other = [g for g in os.getgroups() if g != path.stat().st_gid]
        if not other:
            pytest.skip("the process has no second group")
        os.chown(path, -1, other[0])

        write_text_atomic(path, "new\n")

        assert path.stat().st_gid == other[0]

    def test_a_symlink_is_followed_as_write_text_does(self, tmp_path):
        real_dir, link_dir = tmp_path / "real", tmp_path / "links"
        real_dir.mkdir()
        link_dir.mkdir()
        real = real_dir / "user.str"
        real.write_text("old\n")
        link = link_dir / "user.str"
        link.symlink_to(real)

        write_text_atomic(link, "new\n")

        assert link.is_symlink()
        assert real.read_text() == "new\n"
        assert _leftovers(real_dir, {"user.str"}) == []
        assert _leftovers(link_dir, {"user.str"}) == []

    @pytest.mark.parametrize("encoding", [None, "utf-8"])
    def test_the_bytes_are_those_of_write_text(self, tmp_path, encoding):
        text = "$title\r\n    Kuršių marios ąčęėįšųūž\n$end\n"
        reference = tmp_path / "ref.str"
        reference.write_text(text, encoding=encoding)

        write_text_atomic(tmp_path / "new.str", text, encoding=encoding)

        assert (tmp_path / "new.str").read_bytes() == reference.read_bytes()


def test_a_temporary_file_is_hidden_and_no_model_file(tmp_path, monkeypatch):
    """A worker killed mid-write leaves the temporary file: no picker may list
    it, and its name must stay short whatever the target's."""
    seen = []
    real_replace = os.replace

    def spy(src, dst):
        seen.append(Path(src).name)
        return real_replace(src, dst)

    monkeypatch.setattr(safe_write.os, "replace", spy)
    write_text_atomic(tmp_path / ("n" * 250 + ".str"), "x\n")

    (name,) = seen
    assert name.startswith(".")
    assert not name.endswith((".str", ".grd"))
    assert len(name) < 40


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes into any folder")
def test_a_folder_that_is_not_writable_refuses_and_changes_nothing(tmp_path):
    """write_text could rewrite a writable file in a read-only folder; the
    temporary file cannot be made there. That is refused, not done in place."""
    folder = tmp_path / "ro"
    folder.mkdir()
    path = folder / "user.str"
    path.write_text("old\n")
    folder.chmod(0o555)
    try:
        with pytest.raises(PermissionError) as err:
            write_text_atomic(path, "new\n")
        assert err.value.filename == str(path)  # not the hidden temporary name
        assert path.read_text() == "old\n"
        assert _leftovers(folder, {"user.str"}) == []
    finally:
        folder.chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes any file")
def test_a_file_that_is_not_writable_is_refused_as_write_text_refuses_it(tmp_path):
    """The folder would allow the rename, but write_text could not open the
    file: the save is refused, the file is not replaced."""
    path = tmp_path / "user.str"
    path.write_text("old\n")
    path.chmod(0o444)

    with pytest.raises(PermissionError) as err:
        write_text_atomic(path, "new\n")

    assert err.value.filename == str(path)
    assert path.read_text() == "old\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o444
    assert _leftovers(tmp_path, {"user.str"}) == []


def test_a_failure_before_the_write_raises_it_and_leaves_nothing(tmp_path):
    """A text layer that cannot be built (an unknown encoding) raises its own
    error; the descriptor is closed once and the temporary file removed."""
    path = tmp_path / "user.str"
    path.write_text("old\n")
    fds = len(os.listdir("/proc/self/fd"))

    with pytest.raises(LookupError):
        write_text_atomic(path, "new\n", encoding="no-such-codec")

    assert path.read_text() == "old\n"
    assert _leftovers(tmp_path, {"user.str"}) == []
    assert len(os.listdir("/proc/self/fd")) == fds


# --- CodeRabbit's review of the first version (PR #540) --------------------

_USER_OBJ, _USER, _GROUP_OBJ, _MASK, _OTHER = 0x01, 0x02, 0x04, 0x10, 0x20
_NOBODY = 65534


def _acl(*entries: tuple[int, int, int]) -> bytes:
    """A POSIX ACL as the kernel stores it in its extended attribute."""
    import struct

    return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in entries)


# rw- for the owner, nothing for nobody, r-- for the group and the others
_DENY_NOBODY = _acl(
    (_USER_OBJ, 6, 0xFFFFFFFF),
    (_USER, 0, _NOBODY),
    (_GROUP_OBJ, 4, 0xFFFFFFFF),
    (_MASK, 4, 0xFFFFFFFF),
    (_OTHER, 4, 0xFFFFFFFF),
)


def _set_acl_or_skip(path: Path, name: str, value: bytes) -> None:
    if not hasattr(os, "setxattr"):
        pytest.skip("no extended attributes on this platform")
    try:
        os.setxattr(path, name, value)
    except OSError as e:
        if e.errno in (errno.ENOTSUP, errno.EOPNOTSUPP):
            pytest.skip("no POSIX ACLs on this file system")
        raise


def _access_acl(path: Path) -> bytes | None:
    try:
        return os.getxattr(path, "system.posix_acl_access")
    except OSError as e:
        if e.errno == errno.ENODATA:
            return None
        raise


class TestReplacingAFileKeepsItsProtection:
    def test_the_copy_is_private_until_it_has_the_old_mode(self, tmp_path, monkeypatch):
        """Created with the umask mode (0644), the copy of a 0600 file could be
        opened by another account before its mode was copied."""
        path = tmp_path / "user.str"
        path.write_text("old\n")
        os.chmod(path, 0o600)
        modes = []
        real_open = os.open

        def spy(name, flags, mode=0o777, *args, **kwargs):
            fd = real_open(name, flags, mode, *args, **kwargs)
            if Path(name).name.startswith(safe_write._TMP_PREFIX):
                modes.append(stat.S_IMODE(os.fstat(fd).st_mode))
            return fd

        monkeypatch.setattr(safe_write.os, "open", spy)
        write_text_atomic(path, "new\n")

        assert modes == [0o600]
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert path.read_text() == "new\n"

    def test_the_copy_opens_up_only_when_its_text_is_complete(self, tmp_path, monkeypatch):
        """An account that may read the old file must not read the copy while
        it is written either: the old mode comes after the last byte."""
        path = tmp_path / "user.str"
        path.write_text("old\n")
        os.chmod(path, 0o644)
        text = "new text\n" * 500
        sizes = []
        real_fchmod = os.fchmod

        def spy(fd, mode):
            sizes.append(os.fstat(fd).st_size)
            return real_fchmod(fd, mode)

        monkeypatch.setattr(safe_write.os, "fchmod", spy)
        write_text_atomic(path, text)

        assert sizes == [len(text.encode())]
        assert stat.S_IMODE(path.stat().st_mode) == 0o644

    def test_the_access_acl_is_kept(self, tmp_path):
        path = tmp_path / "user.str"
        path.write_text("old\n")
        _set_acl_or_skip(path, "system.posix_acl_access", _DENY_NOBODY)

        write_text_atomic(path, "new\n")

        assert path.read_text() == "new\n"
        assert _access_acl(path) == _DENY_NOBODY

    def test_a_folder_default_acl_is_not_added_to_a_file_without_one(self, tmp_path):
        """The copy inherits the folder's default ACL; the old file had none,
        and write_text in place added none."""
        folder = tmp_path / "f"
        folder.mkdir()
        path = folder / "user.str"
        path.write_text("old\n")  # made before the default ACL: it has none
        _set_acl_or_skip(folder, "system.posix_acl_default", _DENY_NOBODY)
        assert _access_acl(path) is None

        write_text_atomic(path, "new\n")

        assert _access_acl(path) is None

    def test_a_new_file_gets_the_folder_default_acl_as_with_write_text(self, tmp_path):
        folder = tmp_path / "f"
        folder.mkdir()
        _set_acl_or_skip(folder, "system.posix_acl_default", _DENY_NOBODY)
        (folder / "ref.str").write_text("x\n")

        write_text_atomic(folder / "new.str", "x\n")

        assert _access_acl(folder / "new.str") == _access_acl(folder / "ref.str")
        assert _access_acl(folder / "new.str") is not None

    def test_an_acl_that_cannot_be_copied_refuses_the_save(self, tmp_path, monkeypatch):
        path = tmp_path / "user.str"
        path.write_text("old\n")
        _set_acl_or_skip(path, "system.posix_acl_access", _DENY_NOBODY)

        def refuse(*args, **kwargs):
            raise PermissionError(errno.EPERM, "Operation not permitted")

        monkeypatch.setattr(safe_write.os, "setxattr", refuse)
        with pytest.raises(PermissionError):
            write_text_atomic(path, "new\n")

        assert path.read_text() == "old\n"
        assert _access_acl(path) == _DENY_NOBODY
        assert _leftovers(tmp_path, {"user.str"}) == []


class TestTargetsThatAreNotFiles:
    def test_a_fifo_is_refused_and_stays(self, tmp_path):
        """write_text would write into the FIFO; a rename would put a regular
        file in its place."""
        path = tmp_path / "user.str"
        os.mkfifo(path)

        with pytest.raises(OSError) as err:
            write_text_atomic(path, "new\n")

        assert err.value.errno == errno.EINVAL
        assert stat.S_ISFIFO(os.lstat(path).st_mode)
        assert _leftovers(tmp_path, {"user.str"}) == []

    def test_a_folder_raises_what_write_text_raises(self, tmp_path):
        (tmp_path / "user.str").mkdir()

        with pytest.raises(IsADirectoryError):
            write_text_atomic(tmp_path / "user.str", "new\n")

        assert _leftovers(tmp_path, {"user.str"}) == []


def test_a_failed_folder_sync_after_the_rename_does_not_fail_the_save(tmp_path, monkeypatch):
    """The new text is in place once renamed: syncing the folder is best effort."""
    path = tmp_path / "user.str"
    path.write_text("old\n")
    real_fsync = os.fsync
    synced = []

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            synced.append("folder")
            raise OSError(errno.EIO, "Input/output error")
        return real_fsync(fd)

    monkeypatch.setattr(safe_write.os, "fsync", fsync)
    write_text_atomic(path, "new\n")

    assert synced == ["folder"]
    assert path.read_text() == "new\n"
    assert _leftovers(tmp_path, {"user.str"}) == []
