"""A deleted user's home is not inherited by a new account of that name (SEC-7).

Confinement is by username: ``confine_path`` grants ``<root>/<username>`` to
whoever holds that name, whatever their role. ``delete_user`` used to keep the
home, and ``create_user`` took a folder that was already there, so a new
account with a deleted user's name got read and write access to every file the
old one had left.

Two rules close it. Deleting an account moves a home that has content aside,
to ``<root>/.deleted/<name>-<id>-<UTC stamp>`` (no username starts with a
dot), and rewrites the stored paths that pointed into it. Creating an account
is refused while anything but an empty folder is at ``<root>/<username>``,
which also covers a home left by a deletion made before this rule, or made
without a root.

Every test here works under ``tmp_path``: a delete renames a folder below the
users root, and a developer's ``.env`` can point the configured root at real
homes. The ``root`` fixture is the only root these tests pass on.
"""

import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from shyfem_ui.db.base import Base
from shyfem_ui.models import audit_log as _a  # noqa: F401 -- register models
from shyfem_ui.models import project as _p  # noqa: F401 -- register models
from shyfem_ui.models import user as _u  # noqa: F401 -- register models
from shyfem_ui.models import workflow as _w  # noqa: F401 -- register models
from shyfem_ui.models.project import Job, Project
from shyfem_ui.models.user import ProjectPermission, User, validate_username
from shyfem_ui.models.workflow import Workflow, WorkflowStatus
from shyfem_ui.services import auth_service as auth_module
from shyfem_ui.services.auth_service import AuthService
from shyfem_ui.services.job_queue import JobStatus

STAMP = "20261221T200000Z"
ROLES = ["user", "admin", "tutorial"]


@pytest.fixture()
def svc(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(auth_module, "_deleted_stamp", lambda: STAMP)
    return AuthService(session_factory=sessionmaker(bind=engine))


@pytest.fixture()
def root(tmp_path):
    users = tmp_path / "users"
    users.mkdir()
    assert tmp_path in users.resolve().parents  # never a configured root
    return users


def _tree(base: Path) -> dict:
    """Every entry below ``base``: a link's target, a file's text, or 'dir'."""
    out = {}
    for path in sorted(base.rglob("*")):
        key = str(path.relative_to(base))
        if path.is_symlink():
            out[key] = "-> " + os.readlink(path)
        elif path.is_dir():
            out[key] = "dir"
        else:
            out[key] = path.read_text()
    return out


def _give_out_again(svc, uid):
    """Make the next account get ``uid``, as SQLite still does once for an id
    deleted before migration dc4f049e0a19 (#478): the case these tests keep."""
    db = svc._session_factory()
    try:
        db.execute(text("UPDATE sqlite_sequence SET seq = :s WHERE name = 'users'"), {"s": uid - 1})
        db.commit()
    finally:
        db.close()


def _add(svc, root, name="bob", role="user"):
    email = None if role == "tutorial" else f"{name}@example.com"
    return svc.create_user(name, "pw-12345678", role=role, email=email, user_data_root=root)


def _fill(home: Path) -> Path:
    (home / "proj").mkdir(parents=True)
    (home / "proj" / "case.str").write_text("old data")
    return home


def _names(svc) -> list[str]:
    return sorted(u["username"] for u in svc.list_users())


def _rows(svc):
    """The stored paths and owners, to compare before and after."""
    db = svc._session_factory()
    try:
        projects = {p.name: (p.work_dir, p.owner_id) for p in db.query(Project).all()}
        jobs = {
            j.name: (j.working_dir, j.stdout_file, j.stderr_file, list(j.output_files or []))
            for j in db.query(Job).all()
        }
        return projects, jobs
    finally:
        db.close()


def _steps(folder, **meta) -> list:
    """A workflow row's ``steps``: its step dicts, then the entry that packs its folder."""
    packed = {"working_dir": folder, "current_step_index": 1, "step_results": {"0": "ok"}, **meta}
    return [
        {"name": "run", "tool_name": "shyfem", "args_template": ["{input_str}"]},
        {"__meta__": packed},
    ]


def _flows(svc) -> dict:
    db = svc._session_factory()
    try:
        return {w.name: w.steps for w in db.query(Workflow).all()}
    finally:
        db.close()


# --- creating an account ----------------------------------------------------------------


def _a_folder_with_a_file(home: Path, tmp_path: Path) -> None:
    _fill(home)


def _a_file(home: Path, tmp_path: Path) -> None:
    home.write_text("not a folder")


def _a_link_to_a_folder(home: Path, tmp_path: Path) -> None:
    (tmp_path / "elsewhere").mkdir()
    home.symlink_to(tmp_path / "elsewhere")


def _a_dangling_link(home: Path, tmp_path: Path) -> None:
    home.symlink_to(tmp_path / "nothing-here")


IN_THE_WAY = [_a_folder_with_a_file, _a_file, _a_link_to_a_folder, _a_dangling_link]


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("make", IN_THE_WAY, ids=lambda f: f.__name__.strip("_"))
def test_create_is_refused_while_something_is_at_the_home(svc, root, tmp_path, make, role):
    # Every role: confine_path grants <root>/<username> without a role test,
    # so a tutorial account of that name would reach the old files too.
    make(root / "bob", tmp_path)
    before = _tree(tmp_path)
    with pytest.raises(ValueError, match="left from an earlier account"):
        _add(svc, root, "bob", role)
    assert _names(svc) == []
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("there", ["nothing", "an empty folder"])
def test_create_takes_a_free_name_and_an_empty_folder(svc, root, role, there):
    if there == "an empty folder":
        (root / "bob").mkdir()
    _add(svc, root, "bob", role)
    assert _names(svc) == ["bob"]
    # A tutorial account gets no home of its own; an empty one stays empty.
    assert (root / "bob").is_dir() == (role != "tutorial" or there == "an empty folder")


def _record(svc, name, folder, owner=None, shared_with=None):
    """A project row at ``folder``, optionally shared (a viewer grant)."""
    db = svc._session_factory()
    project = Project(name=name, work_dir=str(folder), owner_id=owner)
    db.add(project)
    db.flush()
    if shared_with is not None:
        db.add(ProjectPermission(project_id=project.id, user_id=shared_with, role="viewer"))
    db.commit()
    db.close()


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    "spelling",
    ["plain", "the home itself", "with dots", "through a link", "cannot be resolved"],
)
def test_create_is_refused_while_a_project_record_is_inside_the_home(
    svc, root, tmp_path, monkeypatch, role, spelling
):
    # A user the record was shared with reads its folder (N44), so a record
    # left pointing into <root>/bob would open the new bob's files to them.
    # There is no folder: only the record is in the way.
    if spelling == "plain":
        folder = root / "bob" / "proj"
    elif spelling == "the home itself":
        folder = root / "bob"
    elif spelling == "with dots":
        folder = root / "alice" / ".." / "bob" / "proj"
    elif spelling == "through a link":
        (tmp_path / "links").mkdir()
        (tmp_path / "links" / "p").symlink_to(root / "bob" / "proj")
        folder = tmp_path / "links" / "p"
    else:
        # Judged by its spelling then: the safe direction.
        folder = root / "x" / ".." / "bob" / "no-answer"
        real = Path.resolve

        def resolve(self, *args, **kwargs):
            if self.name == "no-answer":
                raise OSError(36, "File name too long")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", resolve)
    _record(svc, "Left over", folder)
    _record(svc, "Beside", root / "bobby" / "proj")
    before = _tree(tmp_path)
    with pytest.raises(ValueError, match="project record.*'Left over'") as refusal:
        _add(svc, root, "bob", role)
    assert "Beside" not in str(refusal.value)
    assert _names(svc) == []
    assert _tree(tmp_path) == before
    # Each name is judged by its own records; a name with none is free.
    with pytest.raises(ValueError, match="project record.*'Beside'"):
        _add(svc, root, "bobby", role)
    assert _add(svc, root, "carol", role)["username"] == "carol"


def test_create_names_the_folder_and_the_records_in_one_refusal(svc, root):
    _fill(root / "bob")
    _record(svc, "P1", root / "bob" / "proj")
    _record(svc, "P2", root / "bob" / "other")
    with pytest.raises(ValueError) as refusal:
        _add(svc, root)
    text = str(refusal.value)
    # Both sentences: the records' one alone also names the folder.
    assert "A home folder named 'bob' is left from an earlier account" in text
    assert f"move or remove {root.resolve() / 'bob'} on the server" in text
    assert "2 project records" in text and "'P1'" in text and "'P2'" in text
    assert _names(svc) == []


def test_a_name_in_use_is_still_the_first_answer(svc, root):
    # Every existing user has a home with content: the duplicate comes first.
    _add(svc, root, "bob")
    _fill(root / "bob")
    with pytest.raises(ValueError, match="Username already exists"):
        svc.create_user("bob", "pw-12345678", email="b2@example.com", user_data_root=root)


def test_a_users_root_that_cannot_be_searched_stops_create_and_delete(svc, root, monkeypatch):
    # Python 3.13: is_symlink raises there. The error is passed on with its
    # real cause ("left from an earlier account" would mislead), and nothing
    # is created, deleted or moved. tests/test_auth_service.py has the create
    # case on a real folder of mode 0444.
    bob = _add(svc, root)
    _fill(root / "bob")
    before = _tree(root), _rows(svc)

    def refuse(self):
        raise PermissionError(13, "Permission denied")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "is_symlink", refuse)
        with pytest.raises(PermissionError):
            auth_module.home_in_use(root / "carol")
        with pytest.raises(PermissionError):
            _add(svc, root, "carol")
        with pytest.raises(PermissionError):
            svc.delete_user(bob["id"], root)
    assert (_tree(root), _rows(svc)) == before
    assert _names(svc) == ["bob"]


def test_create_without_a_root_looks_at_no_folder(svc, root):
    # The two start-up accounts (ensure_default_user, the first admin) are
    # made this way: no home is made for them and none is looked at.
    _fill(root / "bob")
    before = _tree(root)
    svc.create_user("bob", "pw-12345678", email="bob@example.com")
    assert _names(svc) == ["bob"]
    assert _tree(root) == before


# --- deleting an account ----------------------------------------------------------------


def test_delete_moves_a_home_with_content_aside(svc, root):
    user = _add(svc, root)
    _fill(root / "bob")
    gone = svc.delete_user(user["id"], root)
    target = root / ".deleted" / f"bob-{user['id']}-{STAMP}"
    assert gone == ("bob", target)
    assert gone.username == "bob" and gone.home_moved_to == target
    assert _names(svc) == []
    assert _tree(root) == {
        ".deleted": "dir",
        f".deleted/bob-{user['id']}-{STAMP}": "dir",
        f".deleted/bob-{user['id']}-{STAMP}/proj": "dir",
        f".deleted/bob-{user['id']}-{STAMP}/proj/case.str": "old data",
    }


def test_a_new_account_of_that_name_gets_none_of_the_old_files(svc, root):
    old = _add(svc, root)
    _fill(root / "bob")
    svc.delete_user(old["id"], root)
    _add(svc, root)
    assert _names(svc) == ["bob"]
    assert (root / "bob").is_dir()
    assert list((root / "bob").iterdir()) == []


def test_delete_leaves_an_empty_home_where_it_is(svc, root):
    user = _add(svc, root)
    gone = svc.delete_user(user["id"], root)
    assert gone == ("bob", None)
    assert _names(svc) == []
    assert _tree(root) == {"bob": "dir"}


def test_delete_of_an_account_without_a_home(svc, root):
    user = _add(svc, root, "guest", "tutorial")
    assert svc.delete_user(user["id"], root) == ("guest", None)
    assert _names(svc) == []
    assert _tree(root) == {}


def test_delete_of_an_unknown_id_is_none(svc, root):
    assert svc.delete_user(12345, root) is None


def test_delete_without_a_root_keeps_the_home_and_the_name_stays_taken(svc, root):
    user = _add(svc, root)
    _fill(root / "bob")
    before = _tree(root)
    assert svc.delete_user(user["id"]) == ("bob", None)
    assert _tree(root) == before
    with pytest.raises(ValueError, match="left from an earlier account"):
        _add(svc, root)


def test_a_linked_home_moves_the_link_and_not_the_data(svc, root, tmp_path):
    user = _add(svc, root)
    (root / "bob").rmdir()
    data = _fill(tmp_path / "bigdisk" / "bob")
    (root / "bob").symlink_to(data)
    gone = svc.delete_user(user["id"], root)
    assert gone.home_moved_to == root / ".deleted" / f"bob-{user['id']}-{STAMP}"
    assert gone.home_moved_to.is_symlink()
    assert os.readlink(gone.home_moved_to) == str(data)
    assert (data / "proj" / "case.str").read_text() == "old data"
    assert not (root / "bob").exists() and not (root / "bob").is_symlink()


@pytest.mark.parametrize("target", ["another account's home", "work_dir"])
def test_a_linked_home_leaves_the_records_of_its_target_alone(svc, root, tmp_path, target):
    # The target of a linked home is not the account's own: it can hold
    # other accounts' folders. Their records stay as they are, and their
    # running jobs do not refuse the delete.
    alice = _add(svc, root, "alice")
    bob = _add(svc, root)
    (root / "bob").rmdir()
    if target == "work_dir":
        linked, owner = tmp_path / "work", None
    else:
        linked, owner = root / "alice", alice["id"]
    _fill(linked)
    (root / "bob").symlink_to(linked)
    _record(svc, "Theirs", linked / "proj", owner=owner)
    db = svc._session_factory()
    pid = db.query(Project).filter_by(name="Theirs").one().id
    db.add(
        Job(
            job_uuid="u-t",
            name="Their run",
            job_type="shyfem",
            status=JobStatus.RUNNING,
            project_id=pid,
            working_dir=str(linked / "proj" / "run"),
        )
    )
    db.commit()
    db.close()
    before = _rows(svc)
    gone = svc.delete_user(bob["id"], root)
    assert gone.home_moved_to.is_symlink()  # the link moved, not the data
    assert _rows(svc) == before
    assert (linked / "proj" / "case.str").read_text() == "old data"


def test_a_home_that_is_a_relative_link_is_not_moved(svc, root, tmp_path):
    # Moved into .deleted, "../bigdisk/bob" would name another place: the
    # moved link and every rewritten path would lead nowhere.
    user = _add(svc, root)
    (root / "bob").rmdir()
    _fill(tmp_path / "bigdisk" / "bob")
    (root / "bob").symlink_to(Path("..") / "bigdisk" / "bob")
    assert (root / "bob" / "proj" / "case.str").read_text() == "old data"
    before = _tree(tmp_path)
    with pytest.raises(ValueError, match="relative link.*was not deleted"):
        svc.delete_user(user["id"], root)
    assert _tree(tmp_path) == before
    assert _names(svc) == ["bob"]


@pytest.mark.parametrize("name", [".", "..", "a/b", ".hidden", "-x", ""])
def test_delete_moves_nothing_for_a_name_that_is_no_folder_of_the_root(svc, root, tmp_path, name):
    # A row from before the username rule. "." is the users root itself and
    # ".." the folder above it: neither may ever be renamed. ".hidden" and
    # "-x" are plain folder names the rule refuses; they have content here.
    _fill(root / "alice")
    (tmp_path / "users-sibling").mkdir()
    if name in (".hidden", "-x"):
        _fill(root / name)
    db = svc._session_factory()
    row = User(username=name, password_hash="x", role="user")
    db.add(row)
    db.commit()
    user_id = row.id
    db.close()
    before = _tree(tmp_path)
    assert svc.delete_user(user_id, root) == (name, None)
    assert _tree(tmp_path) == before
    assert _names(svc) == []


@pytest.mark.parametrize(
    "name, folder",
    [
        ("bob", "bob"),
        ("bob/", "bob"),  # the same one step below the root
        (".", None),
        ("..", None),
        ("a/b", None),
        ("a/../..", None),
        ("../users", None),
        ("bob/..", None),
        ("", None),
    ],
)
def test_the_path_is_judged_without_the_username_rule_too(root, monkeypatch, name, folder):
    # The folder a delete renames must not rest on one rule: with the rule
    # switched off, only a plain name directly below the root is a home.
    monkeypatch.setattr(auth_module, "validate_username", lambda username: None)
    expected = None if folder is None else root.resolve() / folder
    assert auth_module._own_home(name, root) == expected


@pytest.mark.parametrize(
    "stored, moved",
    [
        ("/r/users/bob", "/n"),
        ("/r/users/bob/proj/run", "/n/proj/run"),
        ("/r/users/bob/", "/n"),
        ("/r/users/x/../bob/proj", "/n/proj"),  # inside, spelled with dots
        ("/r/users/bob/../alice/mine", None),  # alice's folder, spelled through bob's
        ("/r/users/bobby/p", None),
        ("/r/users", None),
        ("users/bob/proj", None),  # relative: a grid's or a simulation's file
        ("", None),
        (None, None),
        (5, None),
        (["/r/users/bob"], None),
    ],
)
def test_a_stored_path_is_judged_by_where_it_leads(stored, moved):
    assert auth_module._moved_path(stored, (Path("/r/users/bob"),), Path("/n")) == moved


def _seed(svc, root, victim="bob", near="bobby"):
    """Projects and jobs inside the victim's home, beside it and elsewhere."""
    v = _add(svc, root, victim)
    other = _add(svc, root, "alice")
    home = root / victim
    _fill(home)
    (home / "shared").mkdir()
    (root / near / "p3").mkdir(parents=True)
    db = svc._session_factory()
    p1 = Project(name="P1", work_dir=str(home / "proj"), owner_id=v["id"])
    p2 = Project(name="P2", work_dir=str(home / "shared"), owner_id=other["id"])
    p3 = Project(name="P3", work_dir=str(root / near / "p3"), owner_id=v["id"])
    p4 = Project(name="P4", work_dir="/somewhere/else", owner_id=v["id"])
    db.add_all([p1, p2, p3, p4])
    db.flush()
    run = home / "proj" / "run"
    done = WorkflowStatus.COMPLETED
    db.add_all(
        [
            Job(
                job_uuid="u-1",
                name="J1",
                job_type="shyfem",
                working_dir=str(run),
                status=JobStatus.COMPLETED,
                stdout_file=str(run / "out.log"),
                stderr_file=str(run / "err.log"),
                output_files=[str(run / "a.shy"), "/somewhere/else/b.shy"],
                user_id=v["id"],
                project_id=p1.id,
            ),
            Job(
                job_uuid="u-2",
                name="J2",
                job_type="shyfem",
                working_dir=str(root / near / "p3"),
                status=JobStatus.COMPLETED,
                stdout_file=None,
                stderr_file=None,
                output_files=[],
                user_id=v["id"],
                project_id=p3.id,
            ),
            # Workflows that have ended: one with its folder in the home, one
            # beside it, one with no packed entry, one with no folder.
            Workflow(
                name="W1", template="t", status=done, project_id=p1.id, steps=_steps(str(run))
            ),
            Workflow(
                name="W2",
                template="t",
                status=done,
                project_id=p3.id,
                steps=_steps(str(root / near / "p3")),
            ),
            Workflow(
                name="W3", template="t", status=WorkflowStatus.FAILED, steps=[{"name": "run"}]
            ),
            Workflow(name="W4", template="t", status=done, steps=_steps("")),
        ]
    )
    db.commit()
    ids = {"p1": p1.id, "p2": p2.id, "p3": p3.id}
    db.close()
    return v, other, ids


# "a_c"/"abc": in a LIKE pattern the underscore is a wildcard; "bob"/"bobby":
# one name is the start of the other. Paths are compared as paths.
@pytest.mark.parametrize("victim, near", [("bob", "bobby"), ("a_c", "abc")])
def test_delete_rewrites_the_stored_paths_inside_the_home(svc, root, victim, near):
    v, other, _ids = _seed(svc, root, victim, near)
    gone = svc.delete_user(v["id"], root)
    new = gone.home_moved_to
    assert new == root / ".deleted" / f"{victim}-{v['id']}-{STAMP}"
    projects, jobs = _rows(svc)
    assert projects == {
        "P1": (str(new / "proj"), None),
        # Another user's project in this home: found by where it is.
        "P2": (str(new / "shared"), other["id"]),
        "P3": (str(root / near / "p3"), None),
        "P4": ("/somewhere/else", None),
    }
    run = new / "proj" / "run"
    assert jobs == {
        "J1": (
            str(run),
            str(run / "out.log"),
            str(run / "err.log"),
            [str(run / "a.shy"), "/somewhere/else/b.shy"],
        ),
        "J2": (str(root / near / "p3"), None, None, []),
    }
    # A workflow row packs its folder into ``steps``; the rest of the row stays.
    assert _flows(svc) == {
        "W1": _steps(str(run)),
        "W2": _steps(str(root / near / "p3")),
        "W3": [{"name": "run"}],
        "W4": _steps(""),
    }
    # Each rewritten project folder is where the row says.
    assert Path(projects["P1"][0]).is_dir() and Path(projects["P2"][0]).is_dir()


def test_a_project_record_stored_through_a_link_follows_the_home(svc, root, tmp_path, gate):
    # The create check judges a record's folder resolved; the delete rewrites
    # it by the same rule, or the record would block the name for good.
    alice = _add(svc, root, "alice")
    bob = _add(svc, root)
    _fill(root / "bob")
    (tmp_path / "links").mkdir()
    (tmp_path / "links" / "p").symlink_to(root / "bob" / "proj")
    _record(svc, "Aliased", tmp_path / "links" / "p", owner=bob["id"], shared_with=alice["id"])
    moved = svc.delete_user(bob["id"], root).home_moved_to
    projects, _jobs = _rows(svc)
    assert projects["Aliased"] == (str(moved / "proj"), None)
    assert _add(svc, root)["username"] == "bob"  # the name is free
    case = moved / "proj" / "case.str"
    assert gate.confine_path(case, alice, must_exist=True, session_factory=svc._session_factory)


def test_paths_stored_through_a_linked_root_are_rewritten_too(svc, root, tmp_path):
    # The configured root can be a link (a bigger disk). The page code stores
    # resolved paths; a row written with the path as configured is matched too.
    link = tmp_path / "configured-root"
    link.symlink_to(root)
    user = _add(svc, link)
    _fill(root / "bob")
    (root / "bob" / "shared").mkdir()
    db = svc._session_factory()
    db.add_all(
        [
            Project(name="resolved", work_dir=str(root / "bob" / "proj")),
            Project(name="as configured", work_dir=str(link / "bob" / "shared")),
            # Job rows are matched by spelling only (project records are also
            # matched by where they resolve), so both spellings are needed.
            Job(
                job_uuid="u-r",
                name="J resolved",
                job_type="shyfem",
                status=JobStatus.COMPLETED,
                working_dir=str(root / "bob" / "proj" / "run"),
            ),
            Job(
                job_uuid="u-c",
                name="J as configured",
                job_type="shyfem",
                status=JobStatus.COMPLETED,
                working_dir=str(link / "bob" / "shared" / "run"),
            ),
        ]
    )
    db.commit()
    db.close()
    gone = svc.delete_user(user["id"], link)
    new = root / ".deleted" / f"bob-{user['id']}-{STAMP}"
    assert gone.home_moved_to == new
    projects, jobs = _rows(svc)
    assert projects == {
        "resolved": (str(new / "proj"), None),
        "as configured": (str(new / "shared"), None),
    }
    assert jobs["J resolved"][0] == str(new / "proj" / "run")
    assert jobs["J as configured"][0] == str(new / "shared" / "run")


def _a_running_job_in_the_home(db, root, ids):
    db.add(
        Job(
            job_uuid="u-9",
            name="J9",
            job_type="shyfem",
            working_dir=str(root / "bob" / "scratch"),
            status=JobStatus.RUNNING,
        )
    )


def _a_queued_job_of_a_project_in_the_home(db, root, ids):
    db.add(
        Job(
            job_uuid="u-9",
            name="J9",
            job_type="shyfem",
            working_dir="/somewhere/else",
            status=JobStatus.QUEUED,
            project_id=ids["p2"],
        )
    )


def _a_pending_workflow_of_a_project_in_the_home(db, root, ids):
    db.add(Workflow(name="w", template="t", status=WorkflowStatus.PENDING, project_id=ids["p1"]))


def _a_running_workflow_with_its_folder_in_the_home(db, root, ids):
    # Its project is elsewhere: an administrator may start a workflow in any
    # folder below the users root, whatever project is selected.
    db.add(
        Workflow(
            name="w",
            template="t",
            status=WorkflowStatus.RUNNING,
            project_id=ids["p3"],
            steps=_steps(str(root / "bob" / "wf")),
        )
    )


def _a_pending_workflow_without_a_project_in_the_home(db, root, ids):
    db.add(
        Workflow(
            name="w", template="t", status=WorkflowStatus.PENDING, steps=_steps(str(root / "bob"))
        )
    )


IN_USE = [
    _a_running_job_in_the_home,
    _a_queued_job_of_a_project_in_the_home,
    _a_pending_workflow_of_a_project_in_the_home,
    _a_running_workflow_with_its_folder_in_the_home,
    _a_pending_workflow_without_a_project_in_the_home,
]


@pytest.mark.parametrize("use", IN_USE, ids=lambda f: f.__name__.strip("_"))
def test_delete_is_refused_while_the_home_is_in_use(svc, root, use):
    # Moving the folder would pull it out from under the running tool.
    v, _other, ids = _seed(svc, root)
    db = svc._session_factory()
    use(db, root, ids)
    db.commit()
    db.close()
    before = _tree(root), _rows(svc), _flows(svc)
    with pytest.raises(ValueError, match="still active in the home"):
        svc.delete_user(v["id"], root)
    assert (_tree(root), _rows(svc), _flows(svc)) == before
    assert _names(svc) == ["alice", "bob"]


def test_a_refusal_is_not_logged_as_a_database_error(svc, root, caplog):
    v, _other, ids = _seed(svc, root)
    db = svc._session_factory()
    _a_running_job_in_the_home(db, root, ids)
    db.commit()
    db.close()
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError, match="still active"):
        svc.delete_user(v["id"], root)
    assert "Database error" not in caplog.text and "Traceback" not in caplog.text


def _backdate(svc, user_id, when=datetime(2026, 1, 1, 12, 0, 0)):
    """Set an account's creation time (stored to the second) to an earlier one."""
    db = svc._session_factory()
    db.query(User).filter_by(id=user_id).update({"created_at": when})
    db.commit()
    db.close()
    return when


def test_the_account_an_id_names_is_its_name_and_creation_time(svc, root):
    bob = _add(svc, root)
    when = _backdate(svc, bob["id"])
    assert svc.account_of(bob["id"]) == ("bob", when)
    assert svc.account_of(12345) is None


def test_delete_is_refused_when_the_id_names_a_newer_account_of_that_name(svc, root):
    # Two sessions: one opened the dialog for bob; the other deleted bob and
    # made a new bob, who got his id. The name alone does not tell them apart.
    old = _add(svc, root)
    when = _backdate(svc, old["id"])
    svc.delete_user(old["id"], root)
    _give_out_again(svc, old["id"])
    new = _add(svc, root)
    _fill(root / "bob")
    assert new["id"] == old["id"] and svc.account_of(new["id"])[1] != when
    before = _tree(root), _rows(svc)
    with pytest.raises(ValueError, match="newer account named 'bob'"):
        svc.delete_user(new["id"], root, expected_username="bob", expected_created_at=when)
    assert (_tree(root), _rows(svc)) == before
    assert _names(svc) == ["bob"]
    now = svc.account_of(new["id"])[1]
    gone = svc.delete_user(new["id"], root, expected_username="bob", expected_created_at=now)
    assert gone.username == "bob" and _names(svc) == []


def test_delete_is_refused_when_the_id_now_names_another_user(svc, root):
    # An id can change hands (since dc4f049e0a19 only an id deleted before
    # it, once): the caller says which user it means, and a row that has
    # changed hands is left alone.
    v, _other, _ids = _seed(svc, root)
    before = _tree(root), _rows(svc), _flows(svc)
    with pytest.raises(ValueError, match="is now 'bob', not 'carol'"):
        svc.delete_user(v["id"], root, expected_username="carol")
    assert (_tree(root), _rows(svc), _flows(svc)) == before
    assert _names(svc) == ["alice", "bob"]
    assert svc.delete_user(v["id"], root, expected_username="bob").username == "bob"
    assert svc.delete_user(12345, root, expected_username="bob") is None


def test_work_that_has_ended_or_is_elsewhere_does_not_block(svc, root):
    v, _other, ids = _seed(svc, root)
    db = svc._session_factory()
    db.add_all(
        [
            Job(
                job_uuid="u-8",
                name="J8",
                job_type="shyfem",
                working_dir=str(root / "bob" / "proj"),
                status=JobStatus.FAILED,
            ),
            Job(
                job_uuid="u-9",
                name="J9",
                job_type="shyfem",
                working_dir=str(root / "bobby" / "p3"),
                status=JobStatus.RUNNING,
                project_id=ids["p3"],
            ),
            Workflow(name="w", template="t", status=WorkflowStatus.COMPLETED, project_id=ids["p1"]),
            # Running, with its folder beside the home (the seed has ended
            # ones inside it).
            Workflow(
                name="w2",
                template="t",
                status=WorkflowStatus.RUNNING,
                steps=_steps(str(root / "bobby" / "p3")),
            ),
        ]
    )
    db.commit()
    db.close()
    assert svc.delete_user(v["id"], root).home_moved_to is not None
    assert _names(svc) == ["alice"]


def test_a_stored_value_that_is_no_text_is_left_as_it_is(svc, root):
    # A list or a packed entry of another shape (an old or a hand-edited
    # row) must not stop the delete.
    v, _other, _ids = _seed(svc, root)
    odd = [{"__meta__": {"working_dir": 7}}, "text", {"__meta__": "x"}, None]
    db = svc._session_factory()
    db.add_all(
        [
            Job(
                job_uuid="u-7",
                name="J7",
                job_type="shyfem",
                working_dir="",
                status=JobStatus.COMPLETED,
                output_files=[5, None, {"a": 1}, str(root / "bob" / "x.shy")],
            ),
            Workflow(name="W9", template="t", status=WorkflowStatus.RUNNING, steps=odd),
        ]
    )
    db.commit()
    db.close()
    new = svc.delete_user(v["id"], root).home_moved_to
    _projects, jobs = _rows(svc)
    assert jobs["J7"] == ("", None, None, [5, None, {"a": 1}, str(new / "x.shy")])
    assert _flows(svc)["W9"] == odd


def test_the_folder_a_workflow_reads_back_is_the_last_packed_one(svc, root):
    # ``_row_to_instance`` keeps the last packed entry: that one decides.
    v, _other, _ids = _seed(svc, root)
    inside, beside = str(root / "bob" / "wf"), str(root / "bobby" / "p3")
    two = _steps(beside) + _steps(inside)[1:]
    db = svc._session_factory()
    db.add_all(
        [
            Workflow(name="W7", template="t", status=WorkflowStatus.COMPLETED, steps=two),
            Workflow(
                name="W8",
                template="t",
                status=WorkflowStatus.RUNNING,
                steps=_steps(inside) + _steps(beside)[1:],
            ),
        ]
    )
    db.commit()
    db.close()
    new = svc.delete_user(v["id"], root).home_moved_to  # W8 runs beside the home
    flows = _flows(svc)
    assert flows["W7"] == _steps(beside) + _steps(str(new / "wf"))[1:]
    assert flows["W8"] == _steps(inside) + _steps(beside)[1:]  # its folder is beside: left


def test_a_move_that_fails_deletes_nothing(svc, root, monkeypatch, caplog):
    v, _other, _ids = _seed(svc, root)
    before = _tree(root), _rows(svc)

    def refuse(self, target):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "rename", refuse)
    with (
        caplog.at_level(logging.INFO),
        pytest.raises(ValueError, match="Permission denied") as info,
    ):
        svc.delete_user(v["id"], root)
    assert "was not deleted" in str(info.value)
    monkeypatch.undo()
    # The intended move is logged before the rename is tried, and the log
    # then says that it did not happen.
    lines = [r.getMessage() for r in caplog.records]
    assert [n for n, line in enumerate(lines) if "moving the home of 'bob'" in line] == [0]
    assert "nothing was moved" in lines[1] and "Permission denied" in lines[1]
    # The folder for moved homes may have been made; nothing is in it.
    tree = _tree(root)
    assert tree.pop(".deleted", "dir") == "dir"
    assert (tree, _rows(svc)) == before
    assert _names(svc) == ["alice", "bob"]


def test_a_taken_destination_refuses_the_delete(svc, root):
    # Name and id can repeat (an id deleted before dc4f049e0a19 can be given
    # out once more); the stamp is to the second.
    v, _other, _ids = _seed(svc, root)
    (root / ".deleted" / f"bob-{v['id']}-{STAMP}").mkdir(parents=True)
    before = _tree(root), _rows(svc)
    with pytest.raises(ValueError, match="already exists"):
        svc.delete_user(v["id"], root)
    assert (_tree(root), _rows(svc)) == before
    assert _names(svc) == ["alice", "bob"]


@pytest.mark.parametrize("what", ["a file", "a link to a folder", "a dangling link"])
def test_the_folder_of_moved_homes_must_be_a_plain_folder(svc, root, tmp_path, what):
    # A link there would take the home out of the users root, to a place the
    # stored paths do not name. Nothing moves and the account stays.
    v, _other, _ids = _seed(svc, root)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    if what == "a file":
        (root / ".deleted").write_text("x")
    elif what == "a link to a folder":
        (root / ".deleted").symlink_to(elsewhere)
    else:
        (root / ".deleted").symlink_to(tmp_path / "nowhere")
    before = _tree(root), _rows(svc)
    with pytest.raises(ValueError, match="is not a plain folder.*was not deleted"):
        svc.delete_user(v["id"], root)
    assert (_tree(root), _rows(svc)) == before
    assert _names(svc) == ["alice", "bob"]
    assert list(elsewhere.iterdir()) == []


def test_no_username_names_the_folder_of_moved_homes():
    # <root>/<username> is that user's home: the folder must be no username.
    with pytest.raises(ValueError):
        validate_username(auth_module.DELETED_HOMES_DIR)


def test_a_failed_commit_puts_the_home_back(svc, root):
    v, _other, _ids = _seed(svc, root)
    before = _tree(root), _rows(svc)
    make = svc._session_factory

    def failing():
        session = make()

        def commit():
            session.commit = real
            raise RuntimeError("disk full")

        real, session.commit = session.commit, commit
        return session

    svc._session_factory = failing
    with pytest.raises(RuntimeError, match="disk full"):
        svc.delete_user(v["id"], root)
    svc._session_factory = make
    tree = _tree(root)
    assert tree.pop(".deleted") == "dir"
    assert (tree, _rows(svc)) == before
    assert _names(svc) == ["alice", "bob"]


def test_the_last_admin_keeps_the_account_and_the_home(svc, root):
    admin = _add(svc, root, "boss", "admin")
    _fill(root / "boss")
    before = _tree(root)
    with pytest.raises(ValueError, match="last admin"):
        svc.delete_user(admin["id"], root)
    assert _tree(root) == before
    assert _names(svc) == ["boss"]


# --- the gate itself --------------------------------------------------------------------
# SEC-7 is about ``confine_path``. These ask it, in server mode, after a
# delete and a new account of the same name.


@pytest.fixture()
def gate(root, tmp_path):
    from shyfem_ui.config import Config

    for name in ("work", "shyfem"):
        (tmp_path / name).mkdir()
    return Config(
        _env_file=None,
        deployment_mode="server",
        user_data_root=root,
        work_dir=tmp_path / "work",
        shyfem_dir=tmp_path / "shyfem",
        default_admin_password="strongpass123",
    )


def _reborn(svc, root, role="user"):
    """Bob, with a project of his own and a grant on alice's, is deleted; a new bob is made."""
    boss = _add(svc, root, "boss", "admin")
    alice = _add(svc, root, "alice")
    _fill(root / "alice")
    old = _add(svc, root)
    _fill(root / "bob")
    db = svc._session_factory()
    theirs = Project(name="alice's", work_dir=str(root / "alice" / "proj"), owner_id=alice["id"])
    own = Project(name="bob's", work_dir=str(root / "bob" / "proj"), owner_id=old["id"])
    db.add_all([theirs, own])
    db.flush()
    db.add_all(
        [
            ProjectPermission(project_id=theirs.id, user_id=old["id"], role="viewer"),
            ProjectPermission(project_id=own.id, user_id=alice["id"], role="viewer"),
        ]
    )
    db.commit()
    db.close()
    moved = svc.delete_user(old["id"], root).home_moved_to
    _give_out_again(svc, old["id"])
    new = _add(svc, root, "bob", role)
    # The hard case: the deleted last id goes to the next account.
    assert new["id"] == old["id"]
    return boss, alice, new, moved


def _refused(gate, svc, path, user, **kwargs) -> bool:
    try:
        gate.confine_path(path, user, session_factory=svc._session_factory, **kwargs)
    except ValueError:
        return True
    return False


@pytest.mark.parametrize("role", ["user", "tutorial"])
def test_the_gate_shuts_a_new_account_out_of_the_moved_home(svc, root, gate, role):
    _boss, _alice, new, moved = _reborn(svc, root, role)
    assert (moved / "proj" / "case.str").read_text() == "old data"
    for path in (moved / "proj" / "case.str", moved / "proj", moved, root / ".deleted"):
        assert _refused(gate, svc, path, new), path
        assert _refused(gate, svc, path, new, for_write=True), path
    # The same call says yes where it should: the name's own, new home.
    own = root / "bob" / "new.str"
    assert gate.confine_path(own, new, for_write=True, session_factory=svc._session_factory) == own


def test_a_reused_id_inherits_no_grant(svc, root, gate):
    # The old bob could read alice's shared project; the new bob has his id.
    _boss, _alice, new, _moved = _reborn(svc, root)
    assert _refused(gate, svc, root / "alice" / "proj" / "case.str", new)


def test_an_admin_still_reaches_the_moved_project(svc, root, gate):
    boss, _alice, _new, moved = _reborn(svc, root)
    projects, _jobs = _rows(svc)
    stored = Path(projects["bob's"][0])
    assert stored == moved / "proj" and projects["bob's"][1] is None
    case = stored / "case.str"
    kwargs = {"session_factory": svc._session_factory}
    assert gate.confine_path(case, boss, must_exist=True, **kwargs) == case
    assert gate.confine_path(case, boss, for_write=True, **kwargs) == case


def test_a_user_the_project_was_shared_with_reads_it_at_its_new_place(svc, root, gate):
    _boss, alice, _new, moved = _reborn(svc, root)
    case = moved / "proj" / "case.str"
    kwargs = {"session_factory": svc._session_factory}
    assert gate.confine_path(case, alice, must_exist=True, **kwargs) == case
    assert _refused(gate, svc, case, alice, for_write=True)  # a grant is for reading
    assert _refused(gate, svc, moved / "other.txt", alice)  # the project, not the home
    assert _refused(gate, svc, root / "bob" / "new.str", alice)  # not the new bob's home


# An old grant must not reach a new account's folder. Three ways a project
# record could be left pointing into <root>/bob after bob is gone.


def _bob_shares_a_project_with_alice(svc, root, fill=True):
    alice = _add(svc, root, "alice")
    bob = _add(svc, root)
    if fill:
        _fill(root / "bob")
    _record(svc, "Shared", root / "bob" / "proj", owner=bob["id"], shared_with=alice["id"])
    return alice, bob


def _alice_is_shut_out_of_the_new_bob(svc, root, gate, alice):
    new = _add(svc, root)
    secret = root / "bob" / "proj" / "secret.txt"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("the new bob's")
    kwargs = {"session_factory": svc._session_factory}
    assert gate.confine_path(secret, new, must_exist=True, **kwargs) == secret
    assert _refused(gate, svc, secret, alice)
    assert _refused(gate, svc, root / "bob" / "proj", alice)


def test_an_old_grant_does_not_reach_a_new_account_whose_home_was_empty(svc, root, gate):
    # Nothing to move, but the record must not stay in the name.
    alice, bob = _bob_shares_a_project_with_alice(svc, root, fill=False)
    gone = svc.delete_user(bob["id"], root)
    assert gone.home_moved_to is None and (root / "bob").is_dir()
    projects, _jobs = _rows(svc)
    aside = root / ".deleted" / f"bob-{bob['id']}-{STAMP}"
    assert projects["Shared"] == (str(aside / "proj"), None)
    _alice_is_shut_out_of_the_new_bob(svc, root, gate, alice)


@pytest.mark.parametrize("spelling", ["plain", "through a link"])
def test_a_home_is_not_moved_under_a_project_record_that_covers_the_place(
    svc, root, tmp_path, gate, spelling
):
    # A project whose folder is .deleted, shared with alice, would make every
    # home moved there readable by her.
    alice = _add(svc, root, "alice")
    bob = _add(svc, root)
    _fill(root / "bob")
    (root / ".deleted").mkdir()
    if spelling == "plain":
        folder = root / ".deleted"
    else:
        (root / "alice" / "all").symlink_to(root / ".deleted")
        folder = root / "alice" / "all"
    _record(svc, "Everything aside", folder, shared_with=alice["id"])
    before = _tree(root), _rows(svc)
    with pytest.raises(ValueError, match="'Everything aside'.*was not deleted"):
        svc.delete_user(bob["id"], root)
    assert (_tree(root), _rows(svc)) == before
    assert _names(svc) == ["alice", "bob"]


def test_a_project_record_at_the_users_root_refuses_the_move_too(svc, root):
    # The gate drops a record at the users root when that root is a trusted
    # base of its own, but honours it when the users root lies inside
    # work_dir (as in the E2E apps). The delete does not know which.
    _add(svc, root, "alice")
    bob = _add(svc, root)
    _fill(root / "bob")
    _record(svc, "The whole root", root)
    before = _tree(root), _rows(svc)
    with pytest.raises(ValueError, match="'The whole root'.*was not deleted"):
        svc.delete_user(bob["id"], root)
    assert (_tree(root), _rows(svc)) == before


def test_a_project_record_above_the_users_root_does_not_block(svc, root, tmp_path):
    # tmp_path holds both trusted bases (work_dir and the users root), and
    # the gate honours no record at or above a trusted base: such a legacy
    # record must not stop every delete. (In a layout with the users root
    # inside work_dir, a record between the two IS honoured by the gate and
    # is not seen here; only a database edit makes one.)
    bob = _add(svc, root)
    _fill(root / "bob")
    _record(svc, "Above", tmp_path)
    assert svc.delete_user(bob["id"], root).home_moved_to is not None


def test_an_active_row_in_a_home_with_nothing_to_move_refuses_the_delete(svc, root):
    # Nothing moves, but the row would be pointed elsewhere under the tool.
    bob = _add(svc, root)
    db = svc._session_factory()
    _a_running_job_in_the_home(db, root, {})
    db.commit()
    db.close()
    before = _tree(root), _rows(svc)
    with pytest.raises(ValueError, match="still active in the home"):
        svc.delete_user(bob["id"], root)
    assert (_tree(root), _rows(svc)) == before and _names(svc) == ["bob"]


def test_job_and_workflow_rows_follow_when_nothing_moves(svc, root, caplog):
    bob = _add(svc, root)
    run = root / "bob" / "proj" / "run"
    db = svc._session_factory()
    db.add_all(
        [
            Job(
                job_uuid="u-1",
                name="J1",
                job_type="shyfem",
                working_dir=str(run),
                status=JobStatus.COMPLETED,
                stdout_file=str(run / "out.log"),
                stderr_file=str(run / "err.log"),
                output_files=[str(run / "a.shy"), "/somewhere/else/b.shy"],
            ),
            Workflow(name="W1", template="t", status=WorkflowStatus.FAILED, steps=_steps(str(run))),
        ]
    )
    db.commit()
    db.close()
    with caplog.at_level(logging.INFO):
        gone = svc.delete_user(bob["id"], root)
    assert gone.home_moved_to is None
    aside = root / ".deleted" / f"bob-{bob['id']}-{STAMP}" / "proj" / "run"
    _projects, jobs = _rows(svc)
    assert jobs["J1"] == (
        str(aside),
        str(aside / "out.log"),
        str(aside / "err.log"),
        [str(aside / "a.shy"), "/somewhere/else/b.shy"],
    )
    assert _flows(svc)["W1"] == _steps(str(aside))
    # Nothing on disk says so: the log does.
    assert "1 job and 1 workflow" in caplog.text and "no folder to move" in caplog.text


@pytest.mark.parametrize("kind", ["a job's folder", "a job's log", "a job's output", "a workflow"])
def test_a_place_aside_that_any_stored_path_names_is_not_used(svc, root, kind):
    bob = _add(svc, root)
    _fill(root / "bob")
    place = root / ".deleted" / f"bob-{bob['id']}-{STAMP}"
    job = {"working_dir": "/elsewhere", "stdout_file": None, "output_files": []}
    if kind == "a job's folder":
        job["working_dir"] = str(place / "run")
    elif kind == "a job's log":
        job["stdout_file"] = str(place / "run" / "out.log")
    elif kind == "a job's output":
        job["output_files"] = [str(place / "a.shy")]
    db = svc._session_factory()
    if kind == "a workflow":
        db.add(
            Workflow(name="W", template="t", status=WorkflowStatus.FAILED, steps=_steps(str(place)))
        )
    else:
        db.add(Job(job_uuid="u-5", name="J5", job_type="shyfem", status=JobStatus.FAILED, **job))
    db.commit()
    db.close()
    before = _tree(root), _rows(svc), _flows(svc)
    with pytest.raises(ValueError, match="a stored record names it"):
        svc.delete_user(bob["id"], root)
    assert (_tree(root), _rows(svc), _flows(svc)) == before


def test_a_place_aside_that_records_point_into_is_not_used_again(svc, root, gate, monkeypatch):
    # Nothing moved for the first bob, so no folder holds his place aside:
    # only his record names it. A second bob with his id, deleted within the
    # same second, would be moved to exactly that place, under the record
    # that alice's old grant reads.
    alice, bob = _bob_shares_a_project_with_alice(svc, root, fill=False)
    assert svc.delete_user(bob["id"], root).home_moved_to is None
    aside = root / ".deleted" / f"bob-{bob['id']}-{STAMP}"
    assert not aside.exists()
    _give_out_again(svc, bob["id"])
    second = _add(svc, root)
    assert second["id"] == bob["id"]
    _fill(root / "bob")
    before = _tree(root), _rows(svc)
    with pytest.raises(ValueError, match="already"):
        svc.delete_user(second["id"], root)
    assert (_tree(root), _rows(svc)) == before
    assert _names(svc) == ["alice", "bob"]
    # A second later the place is another one, and the old record leads nowhere.
    monkeypatch.setattr(auth_module, "_deleted_stamp", lambda: "20261221T200001Z")
    moved = svc.delete_user(second["id"], root).home_moved_to
    assert moved == root / ".deleted" / f"bob-{bob['id']}-20261221T200001Z"
    assert (moved / "proj" / "case.str").read_text() == "old data"
    assert _refused(gate, svc, moved / "proj" / "case.str", alice)


def test_an_old_grant_blocks_the_name_after_a_delete_that_moved_nothing(svc, root, gate):
    # A deletion from before this rule (or one made without a root), and
    # then the folder removed by hand, as the create refusal advises.
    _alice, bob = _bob_shares_a_project_with_alice(svc, root)
    svc.delete_user(bob["id"])
    with pytest.raises(ValueError, match="left from an earlier account"):
        _add(svc, root)
    shutil.rmtree(root / "bob")
    with pytest.raises(ValueError, match="project record.*'Shared'"):
        _add(svc, root)
    assert _names(svc) == ["alice"] and not (root / "bob").exists()


def test_an_old_grant_does_not_survive_an_interrupted_delete(svc, root, gate, monkeypatch, caplog):
    # The process is stopped between the rename and the commit: the account
    # and its records are back, the home is aside. The log says where.
    alice, bob = _bob_shares_a_project_with_alice(svc, root)
    make = svc._session_factory

    def stopped_at_commit():
        session = make()
        session.commit = lambda: (_ for _ in ()).throw(KeyboardInterrupt())
        return session

    monkeypatch.setattr(svc, "_session_factory", stopped_at_commit)
    with caplog.at_level(logging.WARNING), pytest.raises(KeyboardInterrupt):
        svc.delete_user(bob["id"], root)
    monkeypatch.setattr(svc, "_session_factory", make)
    aside = root / ".deleted" / f"bob-{bob['id']}-{STAMP}"
    assert _names(svc) == ["alice", "bob"] and aside.is_dir() and not (root / "bob").exists()
    assert str(aside) in caplog.text and str(root / "bob") in caplog.text
    # The retry: nothing is at the home now, but the record still points there.
    monkeypatch.setattr(auth_module, "_deleted_stamp", lambda: "20261221T200500Z")
    assert svc.delete_user(bob["id"], root).home_moved_to is None
    projects, _jobs = _rows(svc)
    assert projects["Shared"][0] == str(
        root / ".deleted" / f"bob-{bob['id']}-20261221T200500Z/proj"
    )
    _alice_is_shut_out_of_the_new_bob(svc, root, gate, alice)


# --- the Admin page ---------------------------------------------------------------------
# The rules are the service's; these run the real page handlers, because the
# move needs the users root and only the page has it.


def _audit_lines(page) -> list[tuple]:
    return [(e["username"], e["action"], e["detail"]) for e in page.audit.query()]


def _admin_page(svc, root, tmp_path, monkeypatch, buttons, **inputs):
    from shyfem_ui.config import Config
    from shyfem_ui.pages import admin
    from shyfem_ui.services.audit_service import AuditService
    from tests.test_page_choice_checks import _Page

    config = Config(
        _env_file=None,
        work_dir=str(tmp_path / "work"),
        user_data_root=str(root),
        deployment_mode="local",
    )
    assert tmp_path in config.user_data_root.resolve().parents  # never a configured root
    page = _Page("a", monkeypatch)
    page.audit = AuditService(session_factory=svc._session_factory)  # the real one, same DB
    page.unhandled = []
    real = page.session._unhandled_error

    async def record(e):
        page.unhandled.append(e)
        await real(e)

    monkeypatch.setattr(page.session, "_unhandled_error", record)
    page.start(
        admin.admin_server,
        buttons,
        inputs,
        config,
        svc,
        audit_service=page.audit,
        current_user=lambda: {"id": 1, "username": "boss", "role": "admin"},
    )
    return page


def _delete_buttons(uid) -> list[str]:
    return [f"delete_user_{uid}", f"confirm_delete_{uid}"]


async def _ask_and_confirm(page, uid):
    """Delete in the user's row (the dialog), then its Delete button."""
    await page.click(f"delete_user_{uid}")
    await page.click(f"confirm_delete_{uid}")


@pytest.mark.asyncio
async def test_the_admin_page_moves_the_home_and_says_where(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    bob = _add(svc, root)
    _fill(root / "bob")
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(bob["id"]))
    await _ask_and_confirm(page, bob["id"])
    target = root / ".deleted" / f"bob-{bob['id']}-{STAMP}"
    assert page.unhandled == []
    assert page.notes == [f"User 'bob' deleted. Home moved to {target}"]
    assert _audit_lines(page) == [("boss", "delete_user", f"target=bob, home moved to {target}")]
    assert _names(svc) == ["boss"]
    assert (target / "proj" / "case.str").read_text() == "old data"
    assert not (root / "bob").exists()


@pytest.mark.asyncio
async def test_the_admin_page_names_no_folder_when_none_moved(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    bob = _add(svc, root)
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(bob["id"]))
    await _ask_and_confirm(page, bob["id"])
    assert page.unhandled == []
    assert page.notes == ["User 'bob' deleted"]
    assert _audit_lines(page) == [("boss", "delete_user", "target=bob")]
    assert _names(svc) == ["boss"]


@pytest.mark.asyncio
async def test_the_admin_page_shows_why_a_delete_is_refused(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    bob = _add(svc, root)
    _fill(root / "bob")
    db = svc._session_factory()
    _a_running_job_in_the_home(db, root, {})
    db.commit()
    db.close()
    before = _tree(root)
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(bob["id"]))
    await _ask_and_confirm(page, bob["id"])
    assert page.unhandled == []
    assert len(page.notes) == 1 and "still active in the home of 'bob'" in page.notes[0]
    assert _audit_lines(page) == []
    assert _names(svc) == ["bob", "boss"]
    assert _tree(root) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ROLES)
async def test_the_admin_page_refuses_a_name_whose_home_has_content(
    svc, root, tmp_path, monkeypatch, role
):
    _add(svc, root, "boss", "admin")
    _fill(root / "bob")
    before = _tree(root)
    page = _admin_page(
        svc,
        root,
        tmp_path,
        monkeypatch,
        ["confirm_create_user"],
        new_username="bob",
        new_password="Str0ng-pass-word!",
        new_role=role,
        new_display_name="",
        new_email="bob@example.com",
    )
    await page.click("confirm_create_user")
    assert page.unhandled == []
    assert len(page.notes) == 1, page.notes
    assert "left from an earlier account" in page.notes[0]
    assert _audit_lines(page) == []
    assert _names(svc) == ["boss"]
    assert _tree(root) == before


# An id can name another account than when the page was drawn (an id deleted
# before dc4f049e0a19 can be given out once more), and the page registers a
# row's handlers once per id. The dialog and the delete go by the user the id
# has when the dialog opens, and the delete is refused if that has changed.


@pytest.mark.asyncio
async def test_the_dialog_and_the_delete_go_by_who_has_the_id_now(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _admin_page(
        svc,
        root,
        tmp_path,
        monkeypatch,
        [*_delete_buttons(uid), "confirm_create_user"],
        new_username="carol",
        new_password="Str0ng-pass-word!",
        new_role="user",
        new_display_name="",
        new_email="carol@example.com",
    )
    await _ask_and_confirm(page, uid)  # bob goes, in this session
    _give_out_again(svc, uid)
    await page.click("confirm_create_user")  # carol, made here, gets his id (#479)
    assert svc.account_of(uid)[0] == "carol"
    _fill(root / "carol")
    del page.notes[:]
    seen = len(page.sent)
    await page.click(f"delete_user_{uid}")
    dialog = json.dumps(page.sent[seen:])
    assert "carol" in dialog and "bob" not in dialog
    await page.click(f"confirm_delete_{uid}")
    target = root / ".deleted" / f"carol-{uid}-{STAMP}"
    assert page.unhandled == []
    assert page.notes == [f"User 'carol' deleted. Home moved to {target}"]
    assert _audit_lines(page)[0] == ("boss", "delete_user", f"target=carol, home moved to {target}")
    assert _names(svc) == ["boss"]


@pytest.mark.asyncio
async def test_a_confirm_is_refused_for_a_newer_account_of_the_same_name(
    svc, root, tmp_path, monkeypatch
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    _backdate(svc, uid)
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(uid))
    await page.click(f"delete_user_{uid}")  # the dialog names bob
    svc.delete_user(uid, root)  # another session
    _give_out_again(svc, uid)
    assert _add(svc, root)["id"] == uid  # a new bob, with the id
    _fill(root / "bob")
    before = _tree(root)
    await page.click(f"confirm_delete_{uid}")
    assert page.unhandled == []
    assert len(page.notes) == 1 and "newer account named 'bob'" in page.notes[0]
    assert _audit_lines(page) == []
    assert _names(svc) == ["bob", "boss"]
    assert _tree(root) == before


@pytest.mark.asyncio
async def test_a_confirm_is_refused_when_the_id_changed_hands(svc, root, tmp_path, monkeypatch):
    # The dialog was open (it named bob) while another session deleted bob
    # and made carol, who got his id.
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(uid))
    await page.click(f"delete_user_{uid}")
    svc.delete_user(uid, root)
    _give_out_again(svc, uid)
    assert _add(svc, root, "carol")["id"] == uid
    _fill(root / "carol")
    before = _tree(root)
    await page.click(f"confirm_delete_{uid}")
    assert page.unhandled == []
    assert len(page.notes) == 1 and "is now 'carol', not 'bob'" in page.notes[0]
    assert _audit_lines(page) == []
    assert _names(svc) == ["boss", "carol"]
    assert _tree(root) == before


@pytest.mark.asyncio
async def test_a_confirm_for_a_user_who_is_gone_records_nothing(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(uid))
    await page.click(f"delete_user_{uid}")
    svc.delete_user(uid, root)
    await page.click(f"confirm_delete_{uid}")
    assert page.unhandled == []
    assert page.notes == ["User 'bob' no longer exists"]
    assert _audit_lines(page) == []


@pytest.mark.asyncio
async def test_a_confirm_without_its_dialog_is_refused(svc, root, tmp_path, monkeypatch):
    # No dialog told this session whom the id names; also a second click on
    # a Delete button that has already been used.
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    _fill(root / "bob")
    before = _tree(root)
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(uid))
    await page.click(f"confirm_delete_{uid}")
    assert page.unhandled == []
    assert page.notes == ["Choose Delete in the user's row first"]
    assert _audit_lines(page) == [] and _names(svc) == ["bob", "boss"] and _tree(root) == before
    await _ask_and_confirm(page, uid)
    assert _names(svc) == ["boss"]
    del page.notes[:]
    await page.click(f"confirm_delete_{uid}")
    assert page.notes == ["Choose Delete in the user's row first"]


@pytest.mark.asyncio
async def test_a_database_error_in_the_dialog_is_shown_not_fatal(svc, root, tmp_path, monkeypatch):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(uid))

    def locked(user_id, **expected):
        raise RuntimeError("database is locked")

    with monkeypatch.context() as patch:  # undo() would also undo the page's own patches
        patch.setattr(svc, "get_user", locked)  # the dialog's read of the account (#479)
        await page.click(f"delete_user_{uid}")
    assert page.unhandled == []
    assert len(page.notes) == 1 and "database is locked" in page.notes[0]
    await page.click(f"confirm_delete_{uid}")  # no dialog was shown
    assert page.notes[-1] == "Choose Delete in the user's row first"
    assert _names(svc) == ["bob", "boss"]


@pytest.mark.asyncio
async def test_the_dialog_is_for_administrators_only(svc, root, tmp_path, monkeypatch):
    from shyfem_ui.pages import admin

    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(uid))
    await page.click(f"delete_user_{uid}")  # as an administrator: the row's handlers exist
    assert page.notes == []
    monkeypatch.setattr(admin, "_admin_decision", lambda *a, **k: False)  # demoted meanwhile
    seen = len(page.sent)
    await page.click(f"delete_user_{uid}")
    assert page.notes == ["Administrator access required."]
    assert "modal" not in json.dumps(page.sent[seen:])  # no dialog
    await page.click(f"confirm_delete_{uid}")
    assert page.notes[-1] == "Administrator access required."
    assert page.unhandled == [] and _names(svc) == ["bob", "boss"]


@pytest.mark.asyncio
async def test_a_refused_delete_can_be_confirmed_again_once_resolved(
    svc, root, tmp_path, monkeypatch
):
    _add(svc, root, "boss", "admin")
    uid = _add(svc, root)["id"]
    _fill(root / "bob")
    db = svc._session_factory()
    _a_running_job_in_the_home(db, root, {})
    db.commit()
    db.close()
    page = _admin_page(svc, root, tmp_path, monkeypatch, _delete_buttons(uid))
    await _ask_and_confirm(page, uid)
    assert "still active" in page.notes[-1] and _names(svc) == ["bob", "boss"]
    db = svc._session_factory()
    db.query(Job).filter_by(job_uuid="u-9").update({"status": JobStatus.COMPLETED})
    db.commit()
    db.close()
    await page.click(f"confirm_delete_{uid}")  # the same dialog
    assert page.unhandled == []
    assert page.notes[-1].startswith("User 'bob' deleted. Home moved to")
    assert _names(svc) == ["boss"]
