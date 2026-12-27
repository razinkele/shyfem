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


def write_text_atomic(path: Path | str, text: str, *, encoding: str | None = None) -> None:
    """Write ``text`` to ``path`` as ``Path(path).write_text(text, encoding)``
    would, except that the file is never cut short: the text is written to a
    temporary file in the same folder, flushed to the disk, and then renamed
    over ``path``. If anything fails, the old file is as it was and the
    temporary file is removed; the error is raised.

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
    """
    target = Path(os.path.realpath(path))
    try:
        old = os.stat(target)
    except FileNotFoundError:
        old = None
    if old is not None and not os.access(target, os.W_OK):
        # write_text's open would refuse it; the rename alone would not.
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for _ in range(_TRIES):
        tmp = target.parent / f"{_TMP_PREFIX}{secrets.token_hex(6)}{_TMP_SUFFIX}"
        try:
            # 0o666 through os.open: the umask applies as it does for a new
            # file of write_text (mkstemp would give 0600).
            fd = os.open(tmp, flags, 0o666)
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
            if old is not None and stat.S_ISREG(old.st_mode):
                if os.fstat(fd).st_gid != old.st_gid:
                    with contextlib.suppress(OSError):  # not a group of the process
                        os.fchown(fd, -1, old.st_gid)
                os.fchmod(fd, stat.S_IMODE(old.st_mode))
            # closefd=False: the fd is closed once, below, whatever fails. With
            # closefd=True, io.open closes it when the text layer cannot be
            # built (a bad encoding), and a second close could hit an fd that
            # another thread has opened under the same number by then.
            with open(fd, "w", encoding=encoding, closefd=False) as fh:
                fh.write(text)
                fh.flush()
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
