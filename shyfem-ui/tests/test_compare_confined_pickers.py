"""#481: Compare's file pickers list only what the session's user may read.

The pickers list the open project's folder from the session's cached
project context. A session can hold a folder its user may no longer read:
the project's record was removed on the Admin page (#481), or the folder
became a new account's home. Loading a picked file was already confined
(``confine_path``); listing the names was not.
"""

import json

import pytest
from shiny import reactive

from tests.test_page_choice_checks import _Page

SAM = {"id": 7, "username": "sam", "role": "user"}


def _config(tmp_path, root):
    from shyfem_ui.config import Config

    return Config(
        _env_file=None,
        work_dir=str(tmp_path / "work"),
        user_data_root=str(root),
        deployment_mode="server",
        default_admin_password="test-only-1234567",
    )


def _folder(root, owner) -> dict:
    folder = root / owner / "proj"
    folder.mkdir(parents=True)
    (folder / "levels.ts").write_text("2020-01-01 0.1\n")
    (folder / "case.str").write_text("$title\n x\n$end\n")
    return {"id": 9, "name": "proj", "work_dir": str(folder), "files": [], "simulations": []}


async def _pickers(tmp_path, root, monkeypatch, proj) -> str:
    from shyfem_ui.pages import compare

    page = _Page("c", monkeypatch)
    page.start(
        compare.compare_server,
        [],
        {},
        _config(tmp_path, root),
        job_queue=object(),
        active_project=reactive.value(proj),
        current_user=lambda: dict(SAM),
        visible=("ts_picker_a", "ts_picker_b", "str_file_inputs"),
    )
    send = getattr(page.session, "_output_flush", None) or page.session._flush
    for _ in range(10):
        await reactive.flush()
        await send()
    return json.dumps(
        [page.output_html(n) for n in ("ts_picker_a", "ts_picker_b", "str_file_inputs")]
    )


@pytest.fixture()
def root(tmp_path):
    users = tmp_path / "users"
    users.mkdir()
    return users


@pytest.mark.asyncio
async def test_the_pickers_list_the_users_own_project(tmp_path, root, monkeypatch):
    shown = await _pickers(tmp_path, root, monkeypatch, _folder(root, "sam"))
    assert "levels.ts" in shown and "case.str" in shown


@pytest.mark.asyncio
async def test_the_pickers_list_nothing_of_a_folder_the_user_may_not_read(
    tmp_path, root, monkeypatch
):
    shown = await _pickers(tmp_path, root, monkeypatch, _folder(root, "bob"))
    assert "levels.ts" not in shown and "case.str" not in shown
    assert "bob" not in shown
