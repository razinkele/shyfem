"""SEC-3: an OS error while resolving a user's path refuses the path.

``confine_path``, ``validate_path`` and ``validate_save_path`` promise
``ValueError`` for a path they refuse (and ``FileNotFoundError`` for a missing
one under ``must_exist``), and their callers catch exactly that. But
``Path.resolve``/``exists`` raise ``OSError`` for a name over 255 bytes, a path
over 4096 bytes or a folder the service cannot search: it escaped those
callers, and Shiny closed the user's session. Typing a 300-character name into
a free-text name field was enough.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from shyfem_ui.config import Config

_ROOT = os.geteuid() == 0
USER = {"id": 1, "username": "alice", "role": "user"}


@pytest.fixture
def cfg(tmp_path):
    for d in ("users/alice", "work", "shyfem"):
        (tmp_path / d).mkdir(parents=True)
    return Config(
        _env_file=None,
        deployment_mode="server",
        user_data_root=tmp_path / "users",
        work_dir=tmp_path / "work",
        shyfem_dir=tmp_path / "shyfem",
        default_admin_password="strongpass123",
    )


def _long_name(base: Path) -> Path:
    return base / ("e" * 300)


def _long_path(base: Path) -> Path:
    return base.joinpath(*["d" * 200] * 25)


def _no_search(base: Path) -> Path:
    if _ROOT:
        pytest.skip("root searches any folder")
    locked = base / "locked"
    locked.mkdir()
    locked.chmod(0)
    return locked / "x"


PROBLEMS = {
    "name over 255 bytes": (_long_name, "File name too long"),
    "path over 4096 bytes": (_long_path, "File name too long"),
    "a folder it cannot search": (_no_search, "Permission denied"),
}

CHECKS = {
    "confine_path": ("users/alice", lambda c, p, me: c.confine_path(p, USER, must_exist=me)),
    "confine_path for a write": (
        "users/alice",
        lambda c, p, me: c.confine_path(p, USER, must_exist=me, for_write=True),
    ),
    "validate_path": ("work", lambda c, p, me: c.validate_path(p, must_exist=me)),
    "validate_save_path": ("work", lambda c, p, me: c.validate_save_path(p)),
}


@pytest.fixture
def unlock(tmp_path):
    yield
    for d in tmp_path.rglob("locked"):
        d.chmod(0o755)


@pytest.mark.parametrize("must_exist", [False, True])
@pytest.mark.parametrize("problem", list(PROBLEMS))
@pytest.mark.parametrize("check", list(CHECKS))
def test_an_os_error_refuses_the_path(cfg, tmp_path, unlock, check, problem, must_exist):
    folder, call = CHECKS[check]
    make, reason = PROBLEMS[problem]
    path = make(tmp_path / folder)
    with pytest.raises(ValueError) as info:
        call(cfg, path, must_exist)
    assert isinstance(info.value.__cause__, OSError)
    assert reason in str(info.value)
    # Callers show the text: it names no server folder.
    assert str(tmp_path) not in str(info.value)


def test_another_users_folder_is_refused_too(cfg, tmp_path):
    (tmp_path / "users/bob").mkdir()
    with pytest.raises(ValueError):
        cfg.confine_path(_long_name(tmp_path / "users/bob"), USER)


def test_local_mode_refuses_it_too(tmp_path):
    (tmp_path / "work").mkdir()
    local = Config(_env_file=None, deployment_mode="local", work_dir=tmp_path / "work")
    with pytest.raises(ValueError):
        local.confine_path(_long_name(tmp_path / "work"), None)


@pytest.mark.parametrize("check", ["confine_path", "validate_path"])
def test_a_missing_path_is_still_file_not_found(cfg, tmp_path, check):
    folder, call = CHECKS[check]
    with pytest.raises(FileNotFoundError):
        call(cfg, tmp_path / folder / "missing.grd", True)


@pytest.mark.parametrize("check", list(CHECKS))
def test_a_good_path_is_unchanged(cfg, tmp_path, check):
    folder, call = CHECKS[check]
    target = tmp_path / folder / "mesh.grd"
    target.write_text("x\n")
    assert call(cfg, target, True) == target.resolve()
