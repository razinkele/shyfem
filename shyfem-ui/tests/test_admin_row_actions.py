"""#479: the Admin page's row actions go by the account an id has when the
action runs, not the one the row was first drawn for.

The page registers a row's handlers once per id. Its list of users is read
when the page opens and after each change made from it, so a row can show an
account that another session has since deleted, or whose id SQLite has given
to a newer account (since dc4f049e0a19, #478, only once, for an id deleted
before that migration; ``_give_out_again`` makes it happen here).

- Reset Password asks first: its dialog names the account, and the reset is
  refused if the id names another account by the confirm.
- Activate/deactivate, promote/demote and the test e-mail act at once, on the
  account the row shows; they are refused if the id names another account
  now, and the page asks for a reload (the list is not read again, so a click
  already sent from the old row is refused too).
- Reset Password and Delete open their dialog only for the account the row
  shows.
- An account that is gone is reported as gone: nothing is changed, sent or
  written to the audit log.
"""

import asyncio
import json
import logging

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from shyfem_ui.db.base import Base
from shyfem_ui.services.auth_service import AuthService
from shyfem_ui.services.notification_service import NotificationService
from tests.test_deleted_user_home import (
    _add,
    _admin_page,
    _audit_lines,
    _backdate,
    _give_out_again,
)


@pytest.fixture()
def svc():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return AuthService(session_factory=sessionmaker(bind=engine))


@pytest.fixture()
def root(tmp_path):
    users = tmp_path / "users"
    users.mkdir()
    return users


OLD_PW = "pw-12345678"  # the password _add gives
NEW_PW = "N3w-pass-word!"


def _buttons(uid) -> list[str]:
    return [
        f"reset_pw_{uid}",
        f"confirm_reset_pw_{uid}",
        f"toggle_active_{uid}",
        f"toggle_role_{uid}",
        f"send_test_email_{uid}",
        f"delete_user_{uid}",
        f"confirm_delete_{uid}",
        "confirm_create_user",
    ]


def _page(svc, root, tmp_path, monkeypatch, uid):
    # The create form holds carol, for the tests that make her from the page.
    return _admin_page(
        svc,
        root,
        tmp_path,
        monkeypatch,
        _buttons(uid),
        reset_pw_value=NEW_PW,
        new_username="carol",
        new_password="Str0ng-pass-word!",
        new_role="user",
        new_display_name="",
        new_email="carol@example.com",
    )


async def _open(page):
    """The page reads its list of users, as when a browser opens it."""
    from shiny import reactive

    send = getattr(page.session, "_output_flush", None) or page.session._flush
    for _ in range(20):
        await reactive.flush()
        await send()
        await asyncio.sleep(0.01)


def _signs_in(svc, name, pw) -> bool:
    return svc.authenticate(name, pw) is not None


def _account(svc, name) -> dict:
    return next(u for u in svc.list_users() if u["username"] == name)


def _taken_by(svc, root, uid, name="carol"):
    """Another session deletes the account with ``uid`` and makes ``name``,
    who gets the id."""
    svc.delete_user(uid, root)
    _give_out_again(svc, uid)
    new = _add(svc, root, name)
    assert new["id"] == uid
    return new


# -- the service: a write names the account it means -------------------------


def test_reset_and_update_are_refused_when_the_id_names_another_account(svc, root):
    uid = _add(svc, root)["id"]
    _taken_by(svc, root, uid)
    with pytest.raises(ValueError, match="is now 'carol', not 'bob'"):
        svc.reset_password(uid, NEW_PW, expected_username="bob")
    with pytest.raises(ValueError, match="is now 'carol', not 'bob'"):
        svc.update_user(uid, is_active=False, expected_username="bob")
    with pytest.raises(ValueError, match="is now 'carol', not 'bob'"):
        svc.get_user(uid, expected_username="bob")
    assert _signs_in(svc, "carol", OLD_PW) and not _signs_in(svc, "carol", NEW_PW)
    assert _account(svc, "carol")["is_active"] is True


def test_reset_and_update_are_refused_for_a_newer_account_of_that_name(svc, root):
    uid = _add(svc, root)["id"]
    when = _backdate(svc, uid)
    _taken_by(svc, root, uid, "bob")
    for call in (
        lambda: svc.reset_password(uid, NEW_PW, expected_username="bob", expected_created_at=when),
        lambda: svc.update_user(
            uid, role="admin", expected_username="bob", expected_created_at=when
        ),
        lambda: svc.get_user(uid, expected_username="bob", expected_created_at=when),
    ):
        with pytest.raises(ValueError, match="newer account named 'bob'"):
            call()
    assert _signs_in(svc, "bob", OLD_PW) and _account(svc, "bob")["role"] == "user"


def test_a_reset_reads_the_account_after_the_slow_hash(svc, root, monkeypatch):
    uid = _add(svc, root)["id"]
    _, when = svc.account_of(uid)
    real = AuthService.hash_password
    swapped = []

    def hash_while_another_session_swaps(plain):
        if not swapped:
            swapped.append(True)
            _taken_by(svc, root, uid)  # while the hash is being computed
        return real(plain)

    monkeypatch.setattr(
        AuthService, "hash_password", staticmethod(hash_while_another_session_swaps)
    )
    with pytest.raises(ValueError, match="is now 'carol', not 'bob'"):
        svc.reset_password(uid, NEW_PW, expected_username="bob", expected_created_at=when)
    assert swapped and _signs_in(svc, "carol", OLD_PW) and not _signs_in(svc, "carol", NEW_PW)


def test_the_account_that_was_meant_is_changed(svc, root):
    uid = _add(svc, root)["id"]
    _, when = svc.account_of(uid)
    assert svc.reset_password(uid, NEW_PW, expected_username="bob", expected_created_at=when)
    assert svc.update_user(uid, role="admin", expected_username="bob", expected_created_at=when)
    assert svc.get_user(uid, expected_username="bob", expected_created_at=when)["role"] == "admin"
    assert _signs_in(svc, "bob", NEW_PW)
    assert svc.reset_password(12345, NEW_PW, expected_username="bob") is False
    assert svc.update_user(12345, role="admin", expected_username="bob") is None
    assert svc.get_user(12345, expected_username="bob") is None


def test_a_refusal_is_not_logged_as_a_database_error(svc, root, caplog):
    uid = _add(svc, root)["id"]
    _taken_by(svc, root, uid)
    with caplog.at_level(logging.DEBUG):
        for call in (
            lambda: svc.reset_password(uid, NEW_PW, expected_username="bob"),
            lambda: svc.update_user(uid, role="admin", expected_username="bob"),
        ):
            with pytest.raises(ValueError, match="is now 'carol'"):
                call()
    assert "Database error" not in caplog.text and "Traceback" not in caplog.text


def test_the_list_of_users_says_when_each_account_was_made(svc, root):
    uid = _add(svc, root)["id"]
    when = _backdate(svc, uid)
    assert _account(svc, "bob")["created_at"] == when


# -- Reset Password: the dialog asks, the confirm acts ----------------------


@pytest.mark.asyncio
async def test_the_reset_dialog_and_the_reset_go_by_who_has_the_id_now(
    svc, root, tmp_path, monkeypatch
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"delete_user_{uid}")
    await page.click(f"confirm_delete_{uid}")  # bob goes, in this session
    await page.click(f"reset_pw_{uid}")  # a click from his row, sent before it went
    assert page.notes[-1] == "This user is not on the page any more; reload the page"
    _give_out_again(svc, uid)
    await page.click("confirm_create_user")  # carol, made here, gets his id
    assert _account(svc, "carol")["id"] == uid
    del page.notes[:]
    seen = len(page.sent)
    await page.click(f"reset_pw_{uid}")
    dialog = json.dumps(page.sent[seen:])
    assert "Reset Password for carol" in dialog and "bob" not in dialog
    await page.click(f"confirm_reset_pw_{uid}")
    assert page.unhandled == []
    assert page.notes == ["Password reset for 'carol'; their open sessions were signed out"]
    assert _audit_lines(page)[0] == ("boss", "reset_password", "target=carol")
    assert _signs_in(svc, "carol", NEW_PW)


# open button, confirm button, the note for a confirm without its dialog
DIALOGS = [
    ("reset_pw", "confirm_reset_pw", "Choose Reset Password in the user's row first"),
    ("delete_user", "confirm_delete", "Choose Delete in the user's row first"),
]


def _modal_shown(page, seen) -> bool:
    return any("modal" in m for m in page.sent[seen:])


@pytest.mark.asyncio
@pytest.mark.parametrize("ask, confirm, ask_first", DIALOGS)
async def test_a_dialog_does_not_open_when_the_id_changed_hands(
    svc, root, tmp_path, monkeypatch, ask, confirm, ask_first
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows bob
    _taken_by(svc, root, uid)
    seen = len(page.sent)
    await page.click(f"{ask}_{uid}")
    assert page.unhandled == []
    assert not _modal_shown(page, seen)
    assert len(page.notes) == 1 and "is now 'carol', not 'bob'" in page.notes[0], page.notes
    await page.click(f"{confirm}_{uid}")
    assert page.notes[1:] == [ask_first]
    assert _audit_lines(page) == []
    assert _signs_in(svc, "carol", OLD_PW) and not _signs_in(svc, "carol", NEW_PW)


@pytest.mark.asyncio
@pytest.mark.parametrize("ask, confirm, ask_first", DIALOGS)
async def test_a_dialog_does_not_open_for_a_newer_account_than_the_row_shows(
    svc, root, tmp_path, monkeypatch, ask, confirm, ask_first
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    _backdate(svc, uid)
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows the first bob
    _taken_by(svc, root, uid, "bob")
    seen = len(page.sent)
    await page.click(f"{ask}_{uid}")
    assert page.unhandled == []
    assert not _modal_shown(page, seen)
    assert len(page.notes) == 1 and "newer account named 'bob'" in page.notes[0], page.notes
    await page.click(f"{confirm}_{uid}")
    assert page.notes[1:] == [ask_first]
    assert _audit_lines(page) == []
    assert _signs_in(svc, "bob", OLD_PW) and not _signs_in(svc, "bob", NEW_PW)


@pytest.mark.asyncio
async def test_a_reset_dialog_that_cannot_open_forgets_the_last_one(
    svc, root, tmp_path, monkeypatch
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    # A dialog for bob, opened and not confirmed (Cancel never reaches the server).
    await page.click(f"reset_pw_{uid}")
    svc.delete_user(uid, root)  # another session
    await page.click(f"reset_pw_{uid}")  # the row still shows bob
    await page.click(f"confirm_reset_pw_{uid}")
    assert page.unhandled == []
    assert page.notes == [
        "User 'bob' no longer exists",
        "Choose Reset Password in the user's row first",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("button", ["reset_pw", "send_test_email"])
async def test_a_list_that_cannot_be_read_again_is_reported(
    svc, root, tmp_path, monkeypatch, mails, button
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows bob
    svc.delete_user(uid, root)

    def unreadable():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(svc, "list_users", unreadable)
    await page.click(f"{button}_{uid}")
    assert page.unhandled == []
    assert page.notes == [
        "User 'bob' no longer exists",
        "Could not read the list of users; reload the page",
    ]
    assert mails == []


@pytest.mark.asyncio
async def test_a_reset_for_a_user_who_is_gone_records_nothing(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"reset_pw_{uid}")  # the dialog names bob
    svc.delete_user(uid, root)  # another session
    await page.click(f"confirm_reset_pw_{uid}")
    assert page.unhandled == []
    assert page.notes == ["User 'bob' no longer exists"]
    assert _audit_lines(page) == []


@pytest.mark.asyncio
async def test_a_reset_is_refused_when_the_id_changed_hands(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"reset_pw_{uid}")  # the dialog names bob
    _taken_by(svc, root, uid)
    await page.click(f"confirm_reset_pw_{uid}")
    assert page.unhandled == []
    assert len(page.notes) == 1 and "is now 'carol', not 'bob'" in page.notes[0], page.notes
    assert _audit_lines(page) == []
    assert _signs_in(svc, "carol", OLD_PW) and not _signs_in(svc, "carol", NEW_PW)


@pytest.mark.asyncio
async def test_a_reset_is_refused_for_a_newer_account_of_the_same_name(
    svc, root, tmp_path, monkeypatch
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    _backdate(svc, uid)
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"reset_pw_{uid}")  # the dialog names bob
    _taken_by(svc, root, uid, "bob")  # a new bob, with the id
    await page.click(f"confirm_reset_pw_{uid}")
    assert page.unhandled == []
    assert len(page.notes) == 1 and "newer account named 'bob'" in page.notes[0], page.notes
    assert _audit_lines(page) == []
    assert _signs_in(svc, "bob", OLD_PW) and not _signs_in(svc, "bob", NEW_PW)


@pytest.mark.asyncio
async def test_a_reset_needs_its_dialog(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"confirm_reset_pw_{uid}")
    assert page.unhandled == []
    assert page.notes == ["Choose Reset Password in the user's row first"]
    assert _audit_lines(page) == []
    assert _signs_in(svc, "bob", OLD_PW) and not _signs_in(svc, "bob", NEW_PW)


@pytest.mark.asyncio
async def test_a_reset_dialog_serves_one_reset(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"reset_pw_{uid}")
    await page.click(f"confirm_reset_pw_{uid}")
    await page.click(f"confirm_reset_pw_{uid}")
    assert page.notes == [
        "Password reset for 'bob'; their open sessions were signed out",
        "Choose Reset Password in the user's row first",
    ]
    assert _audit_lines(page) == [("boss", "reset_password", "target=bob")]


# -- one-click actions: they act on the account the row shows ----------------

# button, the field it changes and to what, its note and its audit line
TOGGLES = [
    (
        "toggle_active",
        ("is_active", False),
        "User '{}' deactivated",
        ("user_deactivated", "target={}"),
    ),
    (
        "toggle_role",
        ("role", "admin"),
        "User '{}' promoted to admin",
        ("change_role", "target={}, new_role=admin"),
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("button, change, note, audit", TOGGLES)
async def test_a_one_click_change_acts_on_the_user_the_row_shows(
    svc, root, tmp_path, monkeypatch, button, change, note, audit
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"{button}_{uid}")
    assert page.unhandled == []
    assert page.notes == [note.format("bob")]
    assert _audit_lines(page) == [("boss", audit[0], audit[1].format("bob"))]
    field, value = change
    assert _account(svc, "bob")[field] == value


@pytest.mark.asyncio
@pytest.mark.parametrize("button, change, note, audit", TOGGLES)
async def test_a_one_click_change_for_a_user_who_is_gone_records_nothing(
    svc, root, tmp_path, monkeypatch, button, change, note, audit
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows bob
    svc.delete_user(uid, root)  # another session
    await page.click(f"{button}_{uid}")
    await page.click(f"{button}_{uid}")  # the list was read again: no row, nothing to do
    assert page.unhandled == []
    assert page.notes == ["User 'bob' no longer exists"]
    assert _audit_lines(page) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("button, change, note, audit", TOGGLES)
async def test_a_one_click_change_is_refused_when_the_id_changed_hands(
    svc, root, tmp_path, monkeypatch, button, change, note, audit
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows bob
    _taken_by(svc, root, uid)
    before = _account(svc, "carol")
    await page.click(f"{button}_{uid}")
    assert page.unhandled == []
    assert len(page.notes) == 1 and "is now 'carol', not 'bob'" in page.notes[0], page.notes
    assert _audit_lines(page) == []
    assert _account(svc, "carol") == before
    # The list is not read again: a click the browser sent from bob's row
    # (a double-click) is refused too. A reloaded page shows carol, and acts.
    await page.click(f"{button}_{uid}")
    assert len(page.notes) == 2 and "is now 'carol', not 'bob'" in page.notes[1], page.notes
    assert _account(svc, "carol") == before
    reloaded = _page(svc, root, tmp_path, monkeypatch, uid)
    await reloaded.click(f"{button}_{uid}")
    assert reloaded.notes == [note.format("carol")]
    assert _audit_lines(reloaded) == [("boss", audit[0], audit[1].format("carol"))]
    field, value = change
    assert _account(svc, "carol")[field] == value


@pytest.mark.asyncio
@pytest.mark.parametrize("button, change, note, audit", TOGGLES)
async def test_a_one_click_change_is_refused_for_a_newer_account_of_the_same_name(
    svc, root, tmp_path, monkeypatch, button, change, note, audit
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    _backdate(svc, uid)
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows the first bob
    _taken_by(svc, root, uid, "bob")
    before = _account(svc, "bob")
    await page.click(f"{button}_{uid}")
    assert page.unhandled == []
    assert len(page.notes) == 1 and "newer account named 'bob'" in page.notes[0], page.notes
    assert _audit_lines(page) == []
    assert _account(svc, "bob") == before


# -- the test e-mail goes to the account the row shows -----------------------


@pytest.fixture()
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(
        NotificationService,
        "notify_job_success",
        lambda self, user, job: sent.append((user["username"], user["email"], job["working_dir"])),
    )
    return sent


@pytest.mark.asyncio
async def test_the_test_email_goes_to_the_user_the_row_shows(
    svc, root, tmp_path, monkeypatch, mails
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await page.click(f"send_test_email_{uid}")
    assert page.unhandled == []
    assert mails == [("bob", "bob@example.com", str(root / "bob"))]
    assert page.notes == ["Test email sent to bob@example.com"]


@pytest.mark.asyncio
async def test_no_test_email_for_a_user_who_is_gone(svc, root, tmp_path, monkeypatch, mails):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows bob
    svc.delete_user(uid, root)
    await page.click(f"send_test_email_{uid}")
    assert page.unhandled == []
    assert mails == []
    assert page.notes == ["User 'bob' no longer exists"]


@pytest.mark.asyncio
async def test_no_test_email_when_the_id_changed_hands(svc, root, tmp_path, monkeypatch, mails):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows bob
    _taken_by(svc, root, uid)
    await page.click(f"send_test_email_{uid}")
    assert page.unhandled == []
    assert mails == []
    assert len(page.notes) == 1 and "is now 'carol', not 'bob'" in page.notes[0], page.notes
    await page.click(f"send_test_email_{uid}")  # still bob's row: refused again
    assert mails == [] and len(page.notes) == 2
    reloaded = _page(svc, root, tmp_path, monkeypatch, uid)
    await reloaded.click(f"send_test_email_{uid}")
    assert mails == [("carol", "carol@example.com", str(root / "carol"))]


@pytest.mark.asyncio
async def test_the_test_email_goes_to_the_address_the_account_has_now(
    svc, root, tmp_path, monkeypatch, mails
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row was read with bob@example.com
    svc.update_user(uid, email="bob@new.example.com")  # another session
    await page.click(f"send_test_email_{uid}")
    assert page.unhandled == []
    assert mails == [("bob", "bob@new.example.com", str(root / "bob"))]


@pytest.mark.asyncio
async def test_no_test_email_to_a_newer_account_of_the_same_name(
    svc, root, tmp_path, monkeypatch, mails
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    _backdate(svc, uid)
    page = _page(svc, root, tmp_path, monkeypatch, uid)
    await _open(page)  # the row shows the first bob
    _taken_by(svc, root, uid, "bob")
    await page.click(f"send_test_email_{uid}")
    assert page.unhandled == []
    assert mails == []
    assert len(page.notes) == 1 and "newer account named 'bob'" in page.notes[0], page.notes
