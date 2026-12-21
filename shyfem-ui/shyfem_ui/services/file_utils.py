"""File utility functions: log streaming, and making a folder a run writes into."""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Seek buffer size — read last 64KB to find tail lines
_TAIL_BUFFER_SIZE = 65536


def tail_file(path: Path | str, tail: int = 100) -> str:
    """Read the last N lines of a file efficiently.

    Uses seek-from-end for large files to avoid loading the entire file
    into memory. Falls back to full read for small files.

    Args:
        path: File path to read.
        tail: Number of lines to return. 0 means return all lines.

    Returns:
        Last N lines joined by newlines, or empty string if file
        doesn't exist or is empty.
    """
    path = Path(path)
    if not path.exists():
        return ""

    try:
        size = path.stat().st_size
        if size == 0:
            return ""

        if tail == 0 or size <= _TAIL_BUFFER_SIZE:
            # Small file or all lines requested — read everything
            content = path.read_text(errors="replace")
            lines = content.splitlines()
            if tail == 0:
                return "\n".join(lines)
            return "\n".join(lines[-tail:])

        # Large file — seek from end
        with open(path, "rb") as fh:
            fh.seek(-_TAIL_BUFFER_SIZE, 2)
            chunk = fh.read().decode("utf-8", errors="replace")

        lines = chunk.splitlines()
        # First line is likely partial (we seeked mid-line), drop it
        if len(lines) > 1:
            lines = lines[1:]
        return "\n".join(lines[-tail:])
    except Exception:
        logger.debug("Failed to tail file %s", path, exc_info=True)
        return ""


def make_folder(path: Path, what: str = "output folder") -> str | None:
    """Make ``path`` and its parents; the reason it cannot be made, or None.

    A name that is a file, a path through a file, or a folder the server may
    not write raised in ``mkdir`` outside the handler's error handling and
    closed the session (SEC-3). The reason is the OS's own (``strerror``),
    not the exception's text, which names the server path.
    """
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.warning("Could not create %s %.200r: %s", what, str(path), e.strerror)
        return f"Could not create the {what}: {e.strerror or type(e).__name__}"
    return None
