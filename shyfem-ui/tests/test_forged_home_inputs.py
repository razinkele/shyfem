"""Home: Create project, the tutorial dialog and Share check a value before using it.

A browser sends text from a text box and an option's value from a select. A
client that sets an input itself can send any JSON value. Three handlers on
Home used such a value as it came:

* Create project built ``Path(project_dir)``: a number or a list raised
  outside the handler's error handling, which closes the session. A number as
  the name or the description was saved as its text.
* The tutorial dialog called ``.strip()`` on the name.
* Share called ``int()`` on the user's id: ``"x"`` and a list raised; ``true``
  was read as user 1 and ``2.5`` as user 2.

Each now answers with a note and changes nothing.
"""

import pytest
from sqlalchemy import text

from tests.test_list_refresh_after_save import _create, _permissions, _run
from tests.test_project_names import _projects, _two_users

NOT_TEXT = [5, 2.5, True, ["mine"], {"a": 1}]
SHARE_NOTE = "Choose a user to share with."


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """alice owns lagoon; bob is a user too (server mode)."""
    return _two_users(tmp_path, monkeypatch)


def _homes(setup):
    users = setup["root"] / "users"
    return sorted(p.relative_to(users).as_posix() for p in users.rglob("*"))


# --- Create project -----------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field, label",
    [
        ("project_name", "Project name"),
        ("project_description", "Description"),
        ("project_dir", "Project directory"),
    ],
)
@pytest.mark.parametrize("value", NOT_TEXT, ids=repr)
async def test_create_project_refuses_a_value_that_is_not_text(
    setup, monkeypatch, field, label, value
):
    buttons, inputs, clicks = _create()
    before = _projects(setup), _homes(setup)
    page, errors, _, typed = await _run(
        setup, monkeypatch, "bob", buttons, {**inputs, field: value}, clicks
    )
    assert errors == [], errors
    assert typed == [(f"{label} must be text.", "error")]
    assert (_projects(setup), _homes(setup)) == before


@pytest.mark.asyncio
async def test_create_project_still_creates(setup, monkeypatch):
    buttons, inputs, clicks = _create()
    page, errors, _, typed = await _run(setup, monkeypatch, "bob", buttons, inputs, clicks)
    assert errors == [], errors
    assert _projects(setup)[-1] == ("estuary", setup["bob"])
    assert (setup["root"] / "users" / "bob" / "mine").is_dir()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field, note",
    [
        ("project_name", "Project name is required"),
        ("project_dir", "Project directory is required"),
    ],
)
async def test_create_project_reads_a_null_field_as_empty(setup, monkeypatch, field, note):
    buttons, inputs, clicks = _create()
    before = _projects(setup), _homes(setup)
    page, errors, _, typed = await _run(
        setup, monkeypatch, "bob", buttons, {**inputs, field: None}, clicks
    )
    assert errors == [], errors
    assert typed == [(note, "error")]
    assert (_projects(setup), _homes(setup)) == before


# --- the tutorial dialog --------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("value", NOT_TEXT, ids=repr)
async def test_tutorial_refuses_a_name_that_is_not_text(setup, monkeypatch, value):
    before = _projects(setup), _homes(setup)
    page, errors, _, typed = await _run(
        setup,
        monkeypatch,
        "bob",
        ["confirm_tutorial_btn"],
        {"tutorial_project_name": value},
        ["confirm_tutorial_btn"],
    )
    assert errors == [], errors
    assert typed == [("Project name must be text.", "error")]
    assert (_projects(setup), _homes(setup)) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [None, "", "   "], ids=repr)
async def test_tutorial_reads_a_missing_or_blank_name_as_empty(setup, monkeypatch, value):
    before = _projects(setup), _homes(setup)
    page, errors, _, typed = await _run(
        setup,
        monkeypatch,
        "bob",
        ["confirm_tutorial_btn"],
        {"tutorial_project_name": value},
        ["confirm_tutorial_btn"],
    )
    assert errors == [], errors
    assert typed == [("Project name is required", "error")]
    assert (_projects(setup), _homes(setup)) == before


@pytest.mark.asyncio
async def test_tutorial_still_creates_and_trims_the_name(setup, monkeypatch):
    page, errors, _, typed = await _run(
        setup,
        monkeypatch,
        "bob",
        ["confirm_tutorial_btn"],
        {"tutorial_project_name": "  tut  "},
        ["confirm_tutorial_btn"],
    )
    assert errors == [], errors
    assert _projects(setup)[-1] == ("tut", setup["bob"])
    assert (setup["root"] / "users" / "bob" / "tut").is_dir()


# --- Share ----------------------------------------------------------------------------------


async def _share(setup, monkeypatch, user_id, role="viewer"):
    key = f"confirm_share_{setup['pid']}"
    return await _run(
        setup, monkeypatch, "alice", [key], {"share_user_id": user_id, "share_role": role}, [key]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    # row_id refuses each: not a str (True, 2, 2.5, a list, a dict), not plain
    # ASCII digits ("2.0", " 2", "-2", "1e3", "x", ""), or over 18 digits. int()
    # would have taken 2 and " 2" as users and raised on most of the rest.
    [True, 2.5, 2, "x", "", None, ["2"], {"id": 2}, "2.0", " 2", "-2", "1e3", "9" * 19],
    ids=repr,
)
async def test_share_refuses_a_user_id_no_select_sends(setup, monkeypatch, value):
    assert setup["bob"] == 2  # the ids read from the values above are bob's
    page, errors, _, typed = await _share(setup, monkeypatch, value)
    assert errors == [], errors
    assert typed == [(SHARE_NOTE, "error")]
    assert _permissions(setup) == []


@pytest.mark.asyncio
async def test_share_still_shares(setup, monkeypatch):
    page, errors, _, typed = await _share(setup, monkeypatch, str(setup["bob"]))
    assert errors == [], errors
    assert ("User added", "message") in typed
    assert _permissions(setup) == [(setup["pid"], setup["bob"], "viewer")]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", [5, None, ["viewer"], "owner", "admin", ""], ids=repr)
async def test_share_refuses_a_role_outside_the_two_offered(setup, monkeypatch, role):
    page, errors, _, typed = await _share(setup, monkeypatch, str(setup["bob"]), role)
    assert errors == [], errors
    assert typed == [("Invalid role; choose viewer or editor.", "error")]
    assert _permissions(setup) == []


@pytest.mark.asyncio
async def test_share_with_an_id_no_user_has_adds_nothing(setup, monkeypatch):
    """A well-formed id that is no user's: the write refuses it."""
    page, errors, _, typed = await _share(setup, monkeypatch, "987654")
    assert errors == [], errors
    assert [t for _, t in typed] == ["error"]
    with setup["db"]() as s:
        assert s.execute(text("SELECT count(*) FROM project_permissions")).scalar() == 0
