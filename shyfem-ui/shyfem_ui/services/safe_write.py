"""Write a user's file so that a failed write leaves the old file whole.

``Path.write_text`` truncates the file first and then writes: a write that
fails part-way (a full disk, a file-size limit) leaves the file cut short and
the old text gone. :func:`write_text_atomic` writes a temporary file in the
same folder and moves it over the old one.
"""

from __future__ import annotations

import contextlib
import errno
import os
import secrets
import stat
from pathlib import Path

# A short fixed name: hidden, and not .str or .grd, so no file picker lists a
# leftover (a worker killed mid-write); a name built from the target's could
# pass the 255-byte limit for a target name near it.
_TMP_PREFIX, _TMP_SUFFIX = ".save.", ".part"
_TRIES = 100
_ACL = "system.posix_acl_access"
# No access ACL on the file, or none on this file system.
_NO_ACL = {errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP}


def _copy_access_acl(source: Path, fd: int) -> None:
    """Give the open file ``fd`` the access ACL of ``source``, or none if it has
    none (``fd`` may have inherited one from its folder's default ACL). Writing
    in place kept the file's ACL; the renamed file would not have it.

    Raises the OSError when ``source`` has an ACL that cannot be copied.
    """
    if not hasattr(os, "getxattr"):  # no ACLs on this platform
        return
    try:
        acl = os.getxattr(source, _ACL)
    except OSError as e:
        if e.errno not in _NO_ACL:
            raise
        with contextlib.suppress(OSError):  # none inherited, or no ACL support
            os.removexattr(fd, _ACL)
        return
    os.setxattr(fd, _ACL, acl)


def write_text_atomic(path: Path | str, text: str, *, encoding: str | None = None) -> None:
    """Write ``text`` to ``path`` as ``Path(path).write_text(text, encoding)``
    would, except that the file is never cut short: the text is written to a
    temporary file in the same folder, flushed to the disk, and then renamed
    over ``path``. If anything fails, the old file is as it was and the
    temporary file is removed; the error is raised. The folder is synced after
    the rename only as far as it can be: a crash just after a save may bring
    the old file back, whole.

    As with ``write_text``: the encoding (None is the locale's) and the newline
    handling are the same; a symbolic link is followed, so the file it points
    to is the one replaced; the file keeps its permission bits, and its group
    where the process may set it. A new file gets the mode ``open`` gives one
    (0666 less the umask).

    A file the process may not write is refused with ``PermissionError``, as
    ``write_text`` refuses it, though its folder would allow the rename.

    Unlike ``write_text``: the folder must be writable, not only the file
    (``PermissionError`` naming ``path`` then, nothing changed); a file with
    other hard links is replaced, so the other names keep the old text; the new
    file belongs to the process's user.

    Also kept: the file's POSIX access ACL (or that it has none). A target that
    is not a regular file (a FIFO, a device) is refused; a folder raises
    ``IsADirectoryError`` as ``write_text`` does.
    """
    target = Path(os.path.realpath(path))
    try:
        old = os.stat(target)
    except FileNotFoundError:
        old = None
    if old is not None and not stat.S_ISREG(old.st_mode):
        # write_text would write into a FIFO or a device; a rename would put a
        # regular file in its place. Neither is a save.
        if stat.S_ISDIR(old.st_mode):
            raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), str(path))
        raise OSError(errno.EINVAL, "Not a regular file", str(path))
    if old is not None and not os.access(target, os.W_OK):
        # write_text's open would refuse it; the rename alone would not.
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for _ in range(_TRIES):
        tmp = target.parent / f"{_TMP_PREFIX}{secrets.token_hex(6)}{_TMP_SUFFIX}"
        try:
            # A new file: 0o666 through os.open, so the umask (or the folder's
            # default ACL) applies as for a new file of write_text. Replacing
            # one: 0o600 until its mode is copied below, so no other account
            # can open the copy of a file it may not read in the meantime.
            fd = os.open(tmp, flags, 0o666 if old is None else 0o600)
            break
        except FileExistsError:
            continue
        except PermissionError as e:
            # The folder refuses a new file: name the user's file, not the
            # hidden temporary one, in what the page shows.
            raise PermissionError(e.errno, e.strerror, str(path)) from e
    else:
        raise FileExistsError(f"No free temporary name in {target.parent}")

    try:
        try:
            # closefd=False: the fd is closed once, below, whatever fails. With
            # closefd=True, io.open closes it when the text layer cannot be
            # built (a bad encoding), and a second close could hit an fd that
            # another thread has opened under the same number by then.
            with open(fd, "w", encoding=encoding, closefd=False) as fh:
                fh.write(text)
                fh.flush()
                if old is not None:
                    # Only now, with the text complete, does the copy get the
                    # old file's group, ACL and mode: until then (0600) no
                    # other account can open it, not even one that may read
                    # the old file.
                    if os.fstat(fd).st_gid != old.st_gid:
                        with contextlib.suppress(OSError):  # not a group of the process
                            os.fchown(fd, -1, old.st_gid)
                    _copy_access_acl(target, fd)
                    os.fchmod(fd, stat.S_IMODE(old.st_mode))
                # A full disk can show only here (delayed allocation): before
                # the rename, so the old file is kept then too.
                os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    # The rename reaches the disk with the folder. Best effort: the new text is
    # in place by now, so nothing here may report the save as failed. The save
    # promises a whole file, old or new, not that it survives a crash: after
    # one right here the old file may be back (whole); write_text synced
    # nothing at all.
    with contextlib.suppress(OSError):
        dir_fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
