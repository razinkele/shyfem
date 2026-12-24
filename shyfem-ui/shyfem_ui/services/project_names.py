"""Project names.

A project's name is unique across all users: ``projects.name`` carries a
UNIQUE constraint (since the first migration). A name typed by the user
that some project already has is refused (Create project, Create Tutorial
Project); where the page picks the name itself (Clone, Import ZIP), the
next free one is taken.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from shyfem_ui.models.project import Project

logger = logging.getLogger(__name__)

# How many numbered names are tried before giving up.
MAX_NUMBERED = 1000


def name_taken_message(name: str) -> str:
    """What the user is told when ``name`` is taken. Names are unique across
    all users, so this says only that the name is in use, not by whom."""
    return f"A project named {name!r} already exists; please choose another name"


def project_name_taken(db: Session, name: str) -> bool:
    """Whether a project called ``name`` exists (any owner)."""
    return db.query(Project.id).filter(Project.name == name).first() is not None


def _numbered(name: str) -> Callable[[int], str]:
    """'x (Copy)' -> 'x (Copy 2)', 'x (Copy 3)', …; any other name 'name (2)', …"""
    copy = re.fullmatch(r"(.*) \(Copy\)", name, flags=re.DOTALL)
    if copy:
        return lambda n: f"{copy.group(1)} (Copy {n})"
    return lambda n: f"{name} ({n})"


def free_project_name(db: Session, name: str, numbered: Callable[[int], str] | None = None) -> str:
    """``name`` when no project has it, else the first of ``numbered(2)``,
    ``numbered(3)``, … that none has.

    Raises:
        ValueError: If none of the first MAX_NUMBERED is free.
    """
    if not project_name_taken(db, name):
        return name
    numbered = numbered or _numbered(name)
    for n in range(2, MAX_NUMBERED + 2):
        candidate = numbered(n)
        if not project_name_taken(db, candidate):
            return candidate
    raise ValueError(f"no free project name like {name!r}")


def taken_meanwhile(exc: BaseException, name: str) -> bool:
    """After an insert of a project called ``name`` failed with ``exc``:
    whether that was the name being taken since it was checked. Read again
    in a session of its own; False when that read fails too."""
    if not isinstance(exc, IntegrityError):
        return False
    from shyfem_ui.db.base import db_session

    try:
        with db_session() as db:
            return project_name_taken(db, name)
    except Exception:
        logger.exception("Could not read whether the project name %r is taken", name)
        return False
