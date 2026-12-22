"""Authentication service -- password hashing, sessions, user CRUD."""

import hashlib
import logging
import os
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from argon2 import PasswordHasher
from argon2.exceptions import HashingError, VerificationError, VerifyMismatchError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

try:
    from argon2.exceptions import InvalidHashError
except ImportError:
    from argon2.exceptions import InvalidHash as InvalidHashError  # argon2 <23

from shyfem_ui.models.user import ROLE_ADMIN, AuthSession, User, WSAuthToken, validate_username

logger = logging.getLogger(__name__)
_ph = PasswordHasher()
# Computed once at import so the missing-user/inactive-user branches of
# authenticate() can still pay the argon2 verification cost (N45): without
# this, those branches return early and response timing leaks which
# usernames exist / are active to an unauthenticated attacker.
_DUMMY_HASH = _ph.hash("x")


# Where delete_user moves a home that has content, below the users root. No
# username starts with a dot (validate_username), so no account's home is
# this folder or one inside it.
DELETED_HOMES_DIR = ".deleted"


class DeletedUser(NamedTuple):
    """What ``delete_user`` removed."""

    username: str
    # Where the home went; None if it was left (empty, absent, or no root given).
    home_moved_to: Path | None


def _deleted_stamp() -> str:
    """The UTC time, to the second, that names a moved home."""
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def home_in_use(home: Path) -> bool:
    """Whether anything but an empty folder is at ``home``.

    A link counts whatever it points at, and so does a folder that cannot be
    listed: the answer decides whether a new account may take the name.

    Raises:
        PermissionError: if the users root itself cannot be searched. Both
            callers stop there with nothing changed, and the error names the
            real cause (``create_user`` documents it for a folder it cannot
            make).
    """
    if home.is_symlink():
        return True
    try:
        with os.scandir(home) as entries:
            return next(entries, None) is not None
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _own_home(username: str, user_data_root: Path) -> Path | None:
    """``<root>/<username>`` if that names a folder directly below the root.

    None for a name the username rule refuses: a row from before the rule
    can hold ``.`` (the root itself) or ``..`` (the folder above it). The
    path is judged a second time on its own, so that the folder a delete
    renames does not rest on the rule alone: it must be one plain step
    below the root (``root/..`` has the root as its parent, too).
    """
    try:
        validate_username(username)
    except ValueError:
        return None
    root = Path(user_data_root).resolve()
    home = root / username
    if home.parent != root or os.path.normpath(home) != str(home):
        return None
    return home


def _moved_path(value: object, old_homes: tuple[Path, ...], new_home: Path) -> str | None:
    """``value`` with its leading old home replaced, or None if it is not inside.

    Compared as paths, part by part: ``bob`` is not the home of ``bobby``;
    and without its ``..`` steps: ``bob/../alice`` is alice's folder. None
    also for a value that is no text (an entry of a stored JSON list).
    """
    if not isinstance(value, str) or not value:
        return None
    path = Path(os.path.normpath(value))
    for old in old_homes:
        if path == old or old in path.parents:
            return str(new_home / path.relative_to(old))
    return None


def _projects_inside(session, home: Path) -> list[str]:
    """Names of the project records whose folder is ``home`` or inside it.

    ``confine_path`` lets a user a project was shared with read its
    folder, so such a record opens that part of the home to them. A folder
    is judged as the gate judges it, resolved; one that cannot be resolved
    is judged by its spelling.
    """
    from shyfem_ui.models.project import Project

    def where(path: Path) -> Path:
        try:
            return path.resolve()
        except (OSError, RuntimeError, ValueError):
            return Path(os.path.normpath(path))

    home = where(home)
    names = []
    for name, work_dir in session.query(Project.name, Project.work_dir).order_by(Project.name):
        if not isinstance(work_dir, str) or not work_dir:
            continue
        folder = where(Path(work_dir))
        if folder == home or home in folder.parents:
            names.append(name)
    return names


def _packed_entry(entry: object) -> dict | None:
    """The ``{"__meta__": {...}}`` entry of a workflow row's ``steps``, or None."""
    if isinstance(entry, dict) and isinstance(entry.get("__meta__"), dict):
        return entry["__meta__"]
    return None


def _workflow_dir(steps: object) -> object:
    """The working folder a workflow row packs into ``steps``.

    The column holds the step dicts and one entry that carries the folder
    (``services.workflow._pack_steps``); there is no column of its own. If
    a row has several such entries the last is the one that is read back
    (``_row_to_instance``).
    """
    folder = None
    for entry in steps if isinstance(steps, list) else ():
        packed = _packed_entry(entry)
        if packed is not None:
            folder = packed.get("working_dir")
    return folder


def _hash_token(raw: str) -> str:
    """The value stored in the DB for a session or WS-auth token (SEC-06).

    The browser and WebSocket client keep the raw token; the database keeps
    only its sha256 hex digest, so a copy of the database file cannot be
    replayed as a login. A fast hash (not argon2) is right here: the tokens
    are 256-bit random values, so there is nothing to brute-force, and the
    lookup stays an indexed equality on the digest. Every read and write of
    ``AuthSession.token``, ``WSAuthToken.token`` and
    ``WSAuthToken.session_token`` goes through this helper.
    """
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AuthService:
    """Manages user accounts, password verification, and auth sessions."""

    def __init__(self, session_factory=None):
        if session_factory is None:
            from shyfem_ui.db.base import get_session_factory

            session_factory = get_session_factory()
        self._session_factory = session_factory
        self._delete_listeners: list[Callable[[int], object]] = []

    def on_user_deleted(self, callback: Callable[[int], object]) -> None:
        """Call ``callback(user_id)`` after each committed ``delete_user``.

        For state kept in memory by user id (the job queue): SQLite gives a
        deleted last id to the next account, so what is kept for the old
        account must not pass to the new one. Not called for a refused or
        failed delete, nor for an id nobody has. A listener that raises is
        logged; the delete stands and the other listeners are still called.
        Listeners run on the thread that calls ``delete_user`` (the Admin
        page's effect, on the event loop), which ``LocalJobQueue.forget_user``
        relies on. Only this process's listeners are called.
        """
        self._delete_listeners.append(callback)

    def _tell_delete_listeners(self, user_id: int) -> None:
        for callback in list(self._delete_listeners):
            try:
                callback(user_id)
            except Exception:
                logger.exception("delete_user: a listener failed for user id %s", user_id)

    # ------------------------------------------------------------------
    # Password hashing
    # ------------------------------------------------------------------

    @staticmethod
    def hash_password(plain: str) -> str:
        """Hash a plaintext password using argon2."""
        return _ph.hash(plain)

    @staticmethod
    def verify_password(plain: str, hashed: str) -> bool:
        """Verify a plaintext password against an argon2 hash.

        Returns True if the password matches, False otherwise.
        """
        try:
            return _ph.verify(hashed, plain)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    # ------------------------------------------------------------------
    # User CRUD
    # ------------------------------------------------------------------

    def create_user(
        self,
        username: str,
        password: str,
        role: str = "user",
        display_name: str | None = None,
        email: str | None = None,
        user_data_root: Path | None = None,
    ) -> dict:
        """Create a new user account.

        Args:
            username: Unique login name.
            password: Plaintext password (will be hashed).
            role: User role -- "user", "admin", or "tutorial".
            display_name: Optional display name.
            email: Email address. Required for non-tutorial accounts.
            user_data_root: If provided, creates {user_data_root}/{username}/ on disk.
                            Skipped for tutorial users. If creation fails, user is not saved.

        Returns:
            Dict with user fields.

        Raises:
            ValueError: If the username is unsafe (see ``validate_username``),
                username or email already exists, email is missing for
                non-tutorial, or a home of that name is left from an
                earlier account (anything but an empty folder; SEC-7).
            PermissionError: If directory creation fails.
        """
        from shyfem_ui.models.user import ROLE_TUTORIAL

        # Validate the username *before* any DB work: it becomes a
        # filesystem path segment (home_dir/confine_path), so an unsafe
        # value (e.g. '.', '..', containing '/' or '\x00') must never reach
        # the database (N43/F44).
        validate_username(username)

        # Validate email requirement
        if role != ROLE_TUTORIAL and not email:
            raise ValueError("email is required for non-tutorial accounts")

        session = self._session_factory()
        try:
            existing = session.query(User).filter_by(username=username).first()
            if existing is not None:
                raise ValueError(f"Username already exists: {username}")

            if email:
                existing_email = session.query(User).filter_by(email=email).first()
                if existing_email is not None:
                    raise ValueError(f"email already in use: {email}")

            # SEC-7: confine_path grants <root>/<username> to whoever holds
            # the name, whatever the role, so a name whose folder still has
            # content is not free. After the duplicate checks: every existing
            # user has such a folder.
            # The same holds for a project record left pointing into it: a
            # user that project was shared with reads its folder.
            if user_data_root:
                taken = Path(user_data_root).resolve() / username
                in_the_way = []
                if home_in_use(taken):
                    in_the_way.append(
                        f"A home folder named {username!r} is left from an earlier account "
                        f"and is not empty: move or remove {taken} on the server."
                    )
                records = _projects_inside(session, taken)
                if records:
                    listed = ", ".join(repr(n) for n in records[:5])
                    if len(records) > 5:
                        listed += f" and {len(records) - 5} more"
                    one = len(records) == 1
                    in_the_way.append(
                        f"{len(records)} project record{'' if one else 's'} left from an earlier "
                        f"account still {'has its' if one else 'have their'} folder inside "
                        f"{taken} ({listed}), and a user such a project was shared with could "
                        "read the new account's files there: remove "
                        f"{'it' if one else 'them'} first (Admin page, Projects tab; the files "
                        "stay where they are)."
                    )
                if in_the_way:
                    raise ValueError(" ".join(in_the_way) + " Or choose another username.")

            user = User(
                username=username,
                password_hash=self.hash_password(password),
                role=role,
                display_name=display_name,
                email=email,
                is_active=True,
            )
            session.add(user)
            session.flush()  # get user.id before committing

            # Create home directory (non-tutorial only)
            if user_data_root and role != ROLE_TUTORIAL:
                home = user.home_dir(Path(user_data_root))
                home.mkdir(parents=True, exist_ok=True)  # raises PermissionError if not writable

            session.commit()
            return self._user_to_dict(user)
        except IntegrityError as e:
            # Concurrent insert raced past the existence checks above.
            session.rollback()
            raise ValueError("Username or email already taken — choose another.") from e
        except Exception:
            session.rollback()
            logger.exception("Database error in create_user")
            raise
        finally:
            session.close()

    def account_of(self, user_id: int) -> tuple[str, datetime] | None:
        """The name and creation time of the account that has ``user_id`` now.

        Together they say which account an id meant: an id can change hands
        (SQLite gives a deleted last id to the next account, since dc4f049e0a19
        only an id deleted before it, once), and the next account may even have
        the same name. The time is stored to the second.
        """
        session = self._session_factory()
        try:
            user = session.query(User).filter_by(id=user_id).first()
            return None if user is None else (user.username, user.created_at)
        finally:
            session.close()

    def list_users(self) -> list[dict]:
        """List all users.

        Returns:
            List of dicts with user fields, and each account's ``created_at``:
            with the name it says which account a row means (``account_of``).
        """
        session = self._session_factory()
        try:
            users = session.query(User).order_by(User.id).all()
            return [{**self._user_to_dict(u), "created_at": u.created_at} for u in users]
        finally:
            session.close()

    def get_user(
        self,
        user_id: int,
        *,
        expected_username: str | None = None,
        expected_created_at: datetime | None = None,
    ) -> dict | None:
        """The account that has ``user_id``, or None if none has.

        Raises:
            ValueError: If the id now names another account than expected
                (see ``delete_user``).
        """
        session = self._session_factory()
        try:
            user = session.query(User).filter_by(id=user_id).first()
            if user is None:
                return None
            self._refuse_another_account(user, expected_username, expected_created_at)
            return self._user_to_dict(user)
        finally:
            session.close()

    @staticmethod
    def _refuse_another_account(
        user: User, expected_username: str | None, expected_created_at: datetime | None
    ) -> None:
        """Raise ValueError if ``user`` is not the account the caller means.

        An id can change hands (SQLite gives a deleted last id to the next
        account, since dc4f049e0a19 only an id deleted before it, once), and
        a newer account can have the same name as well: a caller that showed
        an account passes its name and its creation time (``account_of``).
        """
        if expected_username is not None and user.username != expected_username:
            raise ValueError(
                f"User id {user.id} is now {user.username!r}, not {expected_username!r}: "
                "the list of users has changed. Reload the page and try again."
            )
        if expected_created_at is not None and user.created_at != expected_created_at:
            raise ValueError(
                f"User id {user.id} is now a newer account named {user.username!r} "
                f"(created {user.created_at}), not the one that was chosen: the list of "
                "users has changed. Reload the page and try again."
            )

    def update_user(
        self,
        user_id: int,
        *,
        expected_username: str | None = None,
        expected_created_at: datetime | None = None,
        **kwargs,
    ) -> dict | None:
        """Update user fields (display_name, email, role, is_active).

        Args:
            user_id: User to update.
            expected_username, expected_created_at: the account the caller
                means (see ``delete_user``).
            **kwargs: Fields to update (display_name, email, role, is_active).

        Returns:
            Updated user dict, or None if not found.

        Raises:
            ValueError: If the id now names another account than expected, or
                if the change would leave no active admin (SEC-01).
        """
        allowed = {"display_name", "email", "role", "is_active"}
        session = self._session_factory()
        try:
            user = session.query(User).filter_by(id=user_id).first()
            if user is None:
                return None
            self._refuse_another_account(user, expected_username, expected_created_at)
            was_active_admin = user.role == ROLE_ADMIN and user.is_active
            for key, value in kwargs.items():
                if key in allowed:
                    setattr(user, key, value)
            if was_active_admin and not (user.role == ROLE_ADMIN and user.is_active):
                if self._other_active_admins(session, user_id) == 0:
                    raise ValueError(
                        "Cannot demote or deactivate the last active admin; "
                        "make another user an admin first"
                    )
            session.commit()
            return self._user_to_dict(user)
        except ValueError:
            session.rollback()  # a refusal, shown to the administrator; not a fault
            raise
        except Exception:
            session.rollback()
            logger.exception("Database error in update_user")
            raise
        finally:
            session.close()

    def delete_user(
        self,
        user_id: int,
        user_data_root: Path | None = None,
        *,
        expected_username: str | None = None,
        expected_created_at: datetime | None = None,
    ) -> DeletedUser | None:
        """Delete a user account and all related records.

        Removes the user, their sessions (via cascade), and any project
        permissions. The files are kept. With ``user_data_root`` (SEC-7):

        - a home that has content is moved aside to
          ``<root>/.deleted/<username>-<id>-<UTC stamp>``; an empty home stays;
        - the stored paths that pointed into the home are rewritten to that
          place, whether or not there was a folder to move.

        The name is then free: a new account of that name starts with an
        empty home that no record points into. Without a root nothing on
        disk and no stored path is touched; ``create_user``, when it is
        given a root, then refuses the name while the home has content or a
        project record points into it.

        If the home cannot be moved, or the commit fails, the account, its
        rows and its home are as they were. A process stopped between the
        rename and the commit leaves the home aside and the account in
        place; a warning logged before the rename says where it went.

        Args:
            expected_username: the name the caller believes the id has. An
                id can change hands (SQLite gives a deleted last id to the
                next account, since dc4f049e0a19 only an id deleted before
                it, once), so a caller that showed a name passes it.
            expected_created_at: the creation time of the account the caller
                means (``account_of``): a newer account can have the same
                name as well as the same id.

        Returns:
            What was removed, or None if no user has that id.

        Raises:
            ValueError: If the id now names another account than expected, if
                attempting to delete the last admin user, if a job or
                workflow is still active in the home, or if the home cannot
                be moved aside.
        """
        from shyfem_ui.models.user import ProjectPermission

        session = self._session_factory()
        try:
            user = session.query(User).filter_by(id=user_id).first()
            if user is None:
                return None
            self._refuse_another_account(user, expected_username, expected_created_at)
            # Prevent deleting the last active admin (an inactive one cannot
            # sign in, so it does not count).
            if user.role == ROLE_ADMIN and user.is_active:
                if self._other_active_admins(session, user_id) == 0:
                    raise ValueError("Cannot delete the last admin user")
            from shyfem_ui.models.project import Job, Project
            from shyfem_ui.models.workflow import Workflow

            username = user.username
            home = moved_to = None
            if user_data_root is not None:
                home = _own_home(username, Path(user_data_root))
            if home is not None:
                moved_to = self._detach_home(
                    session, user, home, Path(user_data_root), moving=home_in_use(home)
                )

            # No DB-level FK cascade, so clean up everything referencing this
            # user. Permissions + WS tokens are deleted; nullable ownership FKs
            # are NULLed so the underlying data survives (an admin can reassign)
            # rather than dangling at a now-deleted user id.
            session.query(ProjectPermission).filter_by(user_id=user_id).delete()
            session.query(WSAuthToken).filter_by(user_id=user_id).delete()
            session.query(Project).filter_by(owner_id=user_id).update({"owner_id": None})
            session.query(Job).filter_by(user_id=user_id).update({"user_id": None})
            session.query(Workflow).filter_by(user_id=user_id).update({"user_id": None})
            session.delete(user)
            session.flush()

            # The folder moves between the flush and the commit: a move that
            # fails rolls the rows back, and a commit that fails moves it back.
            if moved_to is not None:
                # Logged first: if the process stops between the rename and
                # the commit, this line is the only record of where it went.
                logger.warning(
                    "delete_user: moving the home of %r (id %s) from %s to %s",
                    username,
                    user_id,
                    home,
                    moved_to,
                )
                try:
                    moved_to.parent.mkdir(exist_ok=True)
                    home.rename(moved_to)
                except OSError as e:
                    reason = e.strerror or type(e).__name__
                    logger.warning(
                        "delete_user: nothing was moved (%s); the account of %r stays",
                        reason,
                        username,
                    )
                    raise ValueError(
                        f"Could not move the home folder of {username!r} aside "
                        f"({reason}); the account was not deleted."
                    ) from e
            try:
                session.commit()
            except Exception:
                if moved_to is not None:
                    try:
                        moved_to.rename(home)
                        logger.warning(
                            "delete_user: the commit failed; %s was moved back to %s",
                            moved_to,
                            home,
                        )
                    except OSError:
                        logger.exception(
                            "delete_user: the commit failed and %s could not be moved back to %s",
                            moved_to,
                            home,
                        )
                raise
            if moved_to is not None:
                logger.info("delete_user: home of %r moved to %s", username, moved_to)
            self._tell_delete_listeners(user_id)
            return DeletedUser(username, moved_to)
        except ValueError:
            session.rollback()  # a refusal, shown to the administrator; not a fault
            raise
        except Exception:
            session.rollback()
            logger.exception("Database error in delete_user")
            raise
        finally:
            session.close()

    @staticmethod
    def _detach_home(
        session, user: User, home: Path, user_data_root: Path, *, moving: bool
    ) -> Path | None:
        """Rewrite the stored paths inside ``home`` to its place aside.

        Returns that place if the folder is to go there (``moving``: the
        home has content), else None. The paths are rewritten either way: a
        project record left pointing into the name would open a later
        account's folder to the users the project was shared with.

        Rows are found by where their folder is, not by owner: another
        user's project can live in this home. Every row is read, and every
        refusal raised, before the first one is changed.

        Active work is read from the job and workflow rows, as
        ``project_relocation.busy_project_ids`` reads it: a job by its
        project or its working folder, a workflow by its project or the
        folder it packs into ``steps``.

        Raises:
            ValueError: if a job or workflow is still active in the home
                (moving the folder would pull it out from under the running
                tool), if the place aside exists or a stored path names it,
                or, when moving, if the home is a relative link or
                ``.deleted`` is not a plain folder.
        """
        from shyfem_ui.models.project import Job, Project
        from shyfem_ui.models.workflow import Workflow, WorkflowStatus
        from shyfem_ui.services.job_detached import ACTIVE_STATUSES

        # Stored paths are resolved ones; the root as configured is matched too.
        old_homes = tuple(dict.fromkeys((home, Path(user_data_root) / user.username)))
        target = home.parent / DELETED_HOMES_DIR / f"{user.username}-{user.id}-{_deleted_stamp()}"

        def inside(value: object) -> str | None:
            return _moved_path(value, old_homes, target)

        def resolved(value: object) -> Path | None:
            try:
                return Path(value).resolve() if isinstance(value, str) and value else None
            except (OSError, RuntimeError, ValueError):
                return None

        # A project's folder is judged resolved as well, as the gate and the
        # create check judge it: a record stored through a link into the home
        # follows it, or it would block the name for good. Not when the home
        # is itself a link: its target is not the account's own (it can hold
        # other accounts' folders), so records are matched by spelling only.
        # Otherwise the home is already resolved (the root is, and its last
        # part is no link).
        home_is_link = home.is_symlink()

        def project_inside(value: object) -> str | None:
            moved = inside(value)
            if moved is None and not home_is_link:
                real = resolved(value)
                if real is not None and (real == home or home in real.parents):
                    moved = str(target / real.relative_to(home))
            return moved

        def job_values(job) -> tuple:
            files = job.output_files if isinstance(job.output_files, list) else []
            return (job.working_dir, job.stdout_file, job.stderr_file, *files)

        every_project = session.query(Project).all()
        projects = [p for p in every_project if project_inside(p.work_dir)]
        project_ids = {p.id for p in projects}
        jobs = session.query(Job).all()
        workflows = session.query(Workflow).all()
        # Whether a stored path already names the place aside. Nothing is on
        # disk there when an earlier delete had no folder to move, so the
        # folder alone does not say that the place is taken.
        stored = [p.work_dir for p in every_project]
        stored += [v for j in jobs for v in job_values(j)]
        stored += [_workflow_dir(w.steps) for w in workflows]
        named = any(_moved_path(v, (target,), target) for v in stored)

        busy = any(
            j.status in ACTIVE_STATUSES and (j.project_id in project_ids or inside(j.working_dir))
            for j in jobs
        ) or any(
            w.status in (WorkflowStatus.PENDING, WorkflowStatus.RUNNING)
            and (w.project_id in project_ids or inside(_workflow_dir(w.steps)))
            for w in workflows
        )
        if busy:
            raise ValueError(
                f"A job or workflow is still active in the home of {user.username!r}. "
                "Cancel it or wait until it has ended, then delete the user."
            )
        if moving:
            # A relative link names another place once it is inside .deleted:
            # the moved link and every rewritten path would lead nowhere.
            if home.is_symlink() and not os.path.isabs(os.readlink(home)):
                raise ValueError(
                    f"The home of {user.username!r} is a relative link ({home} -> "
                    f"{os.readlink(home)}), which cannot be moved aside. Remove the link on "
                    "the server, or make it absolute; the account was not deleted."
                )
            # A link here would take the home out of the users root, to a
            # place the rewritten paths do not name.
            aside = target.parent
            if aside.is_symlink() or (aside.exists() and not aside.is_dir()):
                raise ValueError(
                    f"Cannot move the home of {user.username!r} aside: {aside} is not a plain "
                    "folder; the account was not deleted."
                )
            # The gate lets the users a project is shared with read its
            # folder, if it lies below the users root, or below work_dir: a
            # record at the users root itself counts when the users root
            # lies inside work_dir. A record whose folder holds the place
            # aside would open the moved home to them.
            real_root = home.parent.resolve()
            covering = sorted(
                p.name
                for p in every_project
                if (real := resolved(p.work_dir)) is not None
                and (real == real_root or real_root in real.parents)
                and (real == target or real in target.parents)
            )
            if covering:
                raise ValueError(
                    f"Cannot move the home of {user.username!r} aside: the folder of project "
                    f"record {', '.join(repr(n) for n in covering)} holds {target}, and the users "
                    "it is shared with would read the moved files. Remove the record first "
                    "(Admin page, Projects tab; the files stay where they are); the account was "
                    "not deleted."
                )

        jobs = [j for j in jobs if any(inside(v) for v in job_values(j))]
        workflows = [w for w in workflows if inside(_workflow_dir(w.steps))]
        if not (moving or projects or jobs or workflows):
            return None
        if named or target.exists() or target.is_symlink():
            raise ValueError(
                f"Cannot move the home of {user.username!r} aside: {target} already exists, "
                "or a stored record names it. Try again in a moment."
            )

        for project in projects:
            project.work_dir = project_inside(project.work_dir)
        for job in jobs:
            for column in ("working_dir", "stdout_file", "stderr_file"):
                moved = inside(getattr(job, column))
                if moved is not None:
                    setattr(job, column, moved)
            files = job.output_files if isinstance(job.output_files, list) else []
            if any(inside(f) for f in files):
                job.output_files = [inside(f) or f for f in files]
        for workflow in workflows:
            steps = []
            for entry in workflow.steps:
                packed = _packed_entry(entry)
                moved = packed and inside(packed.get("working_dir"))
                if moved:
                    entry = {**entry, "__meta__": {**packed, "working_dir": moved}}
                steps.append(entry)
            workflow.steps = steps  # a new list, so that the JSON column is written
        if not moving:
            # Nothing on disk changes: this line is the only record of it.
            logger.info(
                "delete_user: %d project, %d job and %d workflow records of %r pointed "
                "from %s to %s (no folder to move)",
                len(projects),
                len(jobs),
                len(workflows),
                user.username,
                home,
                target,
            )
        return target if moving else None

    def reset_password(
        self,
        user_id: int,
        new_password: str,
        *,
        expected_username: str | None = None,
        expected_created_at: datetime | None = None,
    ) -> bool:
        """Reset a user's password and sign out every session they have.

        Sessions opened with the old password -- an open tab or a stolen
        cookie alike -- are deleted together with the WS-auth tokens minted
        from them, in the same transaction as the new hash, so a reset takes
        effect at the holder's next action rather than at session expiry.
        Resetting your own password therefore signs you out too.

        ``expected_username`` and ``expected_created_at`` name the account the
        caller means (see ``delete_user``).

        Returns:
            True if the user was found and password was reset, False if not found.

        Raises:
            ValueError: If the id now names another account than expected.
        """
        # The hash takes a while: it is made before the account is read, so
        # the check is not that much older than the write. (SQLite begins
        # the write transaction at the first write, not at the read.)
        password_hash = self.hash_password(new_password)
        session = self._session_factory()
        try:
            user = session.query(User).filter_by(id=user_id).first()
            if user is None:
                return False
            self._refuse_another_account(user, expected_username, expected_created_at)
            user.password_hash = password_hash
            session.query(WSAuthToken).filter_by(user_id=user_id).delete()
            session.query(AuthSession).filter_by(user_id=user_id).delete()
            session.commit()
            return True
        except ValueError:
            session.rollback()  # a refusal, shown to the administrator; not a fault
            raise
        except Exception:
            session.rollback()
            logger.exception("Database error in reset_password")
            raise
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def authenticate(self, username: str, password: str) -> dict | None:
        """Authenticate a user by username and password.

        Returns:
            User dict if credentials are valid and user is active, None otherwise.
        """
        session = self._session_factory()
        try:
            user = session.query(User).filter_by(username=username).first()
            if user is None:
                # Verify against a dummy hash so the response takes roughly
                # the same time as a real failed login -- otherwise an
                # attacker can distinguish "no such user" from "wrong
                # password" by latency alone (N45).
                self.verify_password(password, _DUMMY_HASH)
                return None
            if not user.is_active:
                self.verify_password(password, _DUMMY_HASH)
                return None
            if not self.verify_password(password, user.password_hash):
                return None
            if _ph.check_needs_rehash(user.password_hash):
                try:
                    user.password_hash = _ph.hash(password)
                    session.commit()
                    logger.info(
                        "Rehashed password for user %s with current argon2 params",
                        user.username,
                    )
                except (HashingError, InvalidHashError, SQLAlchemyError):
                    logger.exception(
                        "Failed to persist rehashed password for user %s",
                        user.username,
                    )
                    try:
                        session.rollback()
                    except SQLAlchemyError:
                        logger.exception("Rollback after rehash failure also raised")
            return self._user_to_dict(user)
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def create_session(
        self,
        user_id: int,
        ttl_hours: int = 24,
        ip_address: str | None = None,
    ) -> str:
        """Create an authenticated session for a user.

        Args:
            user_id: User to create a session for.
            ttl_hours: Session time-to-live in hours.
            ip_address: Optional IP address of the client.

        Returns:
            64-character hex session token (raw: only its sha256 is stored).
        """
        token = secrets.token_hex(32)
        expires_at = datetime.now(UTC) + timedelta(hours=ttl_hours)

        session = self._session_factory()
        try:
            auth_session = AuthSession(
                token=_hash_token(token),
                user_id=user_id,
                expires_at=expires_at,
                ip_address=ip_address,
            )
            session.add(auth_session)
            session.commit()
            return token
        except Exception:
            session.rollback()
            logger.exception("Database error in operation")
            raise
        finally:
            session.close()

    def validate_session(self, token: str) -> dict | None:
        """Validate a session token.

        Checks that the session exists, has not expired, and the user is active.
        Deletes the session if it has expired.

        Args:
            token: The raw token the client holds (the cookie value).

        Returns:
            User dict if valid, None otherwise.
        """
        return self._validate_session_hash(_hash_token(token))

    def _validate_session_hash(self, token_hash: str) -> dict | None:
        """validate_session() for an already-hashed token (as stored in
        ``WSAuthToken.session_token``): hashing it again would never match."""
        session = self._session_factory()
        try:
            auth_session = session.query(AuthSession).filter_by(token=token_hash).first()
            if auth_session is None:
                return None

            if auth_session.is_expired:
                session.delete(auth_session)
                session.commit()
                return None

            user = session.query(User).filter_by(id=auth_session.user_id).first()
            if user is None or not user.is_active:
                return None

            return self._user_to_dict(user)
        except Exception:
            session.rollback()
            logger.exception("Database error in validate_session")
            raise
        finally:
            session.close()

    def delete_session(self, token: str) -> bool:
        """Delete a session by token.

        Also purges any WS-auth tokens minted from this session so a logout
        cleanly retires the WebSocket-side identity bridge.

        Returns:
            True if the session was found and deleted, False otherwise.
        """
        token_hash = _hash_token(token)
        session = self._session_factory()
        try:
            auth_session = session.query(AuthSession).filter_by(token=token_hash).first()
            if auth_session is None:
                return False
            session.query(WSAuthToken).filter_by(session_token=token_hash).delete()
            session.delete(auth_session)
            session.commit()
            return True
        except Exception:
            session.rollback()
            logger.exception("Database error in delete_session")
            raise
        finally:
            session.close()

    def cleanup_expired_sessions(self) -> int:
        """Remove all expired sessions and WS-auth tokens.

        Returns:
            Combined count of rows removed (sessions + WS tokens).
        """
        now = datetime.now(UTC)
        session = self._session_factory()
        try:
            expired = session.query(AuthSession).filter(AuthSession.expires_at <= now).all()
            count = len(expired)
            for s in expired:
                session.delete(s)
            expired_ws = session.query(WSAuthToken).filter(WSAuthToken.expires_at <= now).all()
            count += len(expired_ws)
            for w in expired_ws:
                session.delete(w)
            session.commit()
            return count
        except Exception:
            session.rollback()
            logger.exception("Database error in cleanup_expired_sessions")
            raise
        finally:
            session.close()

    # ------------------------------------------------------------------
    # WS-auth tokens (bridge HTTP session into Shiny WebSocket scope)
    # ------------------------------------------------------------------

    def create_ws_token(
        self,
        user_id: int,
        session_token: str,
        ttl_hours: int = 24,
    ) -> str:
        """Mint a WS-auth token bound to an existing HTTP session.

        Distinct from the session cookie value; validity inherits from the
        owning AuthSession (purged on logout, refused once expired).
        ``session_token`` is the raw cookie value; the row stores the sha256
        of both it and the new token, and the raw new token is returned.
        """
        token = secrets.token_hex(32)
        expires_at = datetime.now(UTC) + timedelta(hours=ttl_hours)
        session = self._session_factory()
        try:
            session.add(
                WSAuthToken(
                    token=_hash_token(token),
                    session_token=_hash_token(session_token),
                    user_id=user_id,
                    expires_at=expires_at,
                )
            )
            session.commit()
            return token
        except Exception:
            session.rollback()
            logger.exception("Database error in create_ws_token")
            raise
        finally:
            session.close()

    def validate_ws_token(self, token: str) -> dict | None:
        """Validate a WS-auth token.

        Returns the user dict only if the token row exists, is unexpired,
        AND its parent HTTP session still validates (covers logout, parent
        expiry, and user deactivation in a single delegated check).
        """
        session = self._session_factory()
        try:
            row = session.query(WSAuthToken).filter_by(token=_hash_token(token)).first()
            if row is None:
                return None
            if row.is_expired:
                session.delete(row)
                session.commit()
                return None
            parent_hash = row.session_token
        except Exception:
            session.rollback()
            logger.exception("Database error in validate_ws_token")
            raise
        finally:
            session.close()
        return self._validate_session_hash(parent_hash)

    # ------------------------------------------------------------------
    # Bootstrap
    # ------------------------------------------------------------------

    def ensure_user(
        self,
        username: str,
        password: str,
        email: str | None = None,
        role: str = "user",
        audit_service=None,
    ) -> dict:
        """Ensure a default (non-admin) user exists.

        If a user with the given username already exists, its role is forced
        to ``role`` (a deliberate shim: tutorial accounts created before the
        tutorial role existed kept role ``user``) and it is returned.
        Otherwise creates a new user with the specified role.

        The re-force rewrites an existing account's role on every start, so
        it is never silent: it logs a warning and, given ``audit_service``,
        writes a ``role_reforced`` audit entry (SEC-03).

        Args:
            username: Login name.
            password: Plaintext password.
            email: Email address. Required when creating a new non-tutorial user.
            role: Role to assign when creating a new user (default "user").
            audit_service: Optional AuditService for the re-force entry.

        Returns:
            Dict with user fields.
        """
        session = self._session_factory()
        try:
            user = session.query(User).filter_by(username=username).first()
            if user is not None:
                if user.role != role:
                    old_role = user.role
                    user.role = role
                    session.commit()
                    self._report_role_reforce(username, old_role, role, audit_service)
                return self._user_to_dict(user)
        finally:
            session.close()

        # Tutorial users don't require email; everyone else gets a localhost
        # placeholder when none is supplied so first-run bootstrap doesn't fail.
        from shyfem_ui.models.user import ROLE_TUTORIAL

        if email is None and role != ROLE_TUTORIAL:
            email = f"{username}@localhost"
        return self.create_user(
            username=username,
            password=password,
            role=role,
            email=email,
        )

    @staticmethod
    def _report_role_reforce(username: str, old_role: str, new_role: str, audit_service) -> None:
        """Log and audit ensure_user's role re-force. Best effort: never raises."""
        logger.warning(
            "ensure_user: role of existing user %r forced from %r to %r",
            username,
            old_role,
            new_role,
        )
        if audit_service is None:
            return
        try:
            audit_service.log(
                username="system",
                action="role_reforced",
                detail=f"target={username}, from={old_role}, to={new_role}",
            )
        except Exception:
            logger.exception("Failed to write role_reforced audit entry")

    def ensure_admin(self, username: str, password: str, email: str | None = None) -> dict:
        """Ensure an admin user exists.

        If no admin user exists, creates one with the given credentials.
        If an admin already exists, returns it without modifying the password.

        Args:
            username: Login name for the admin account.
            password: Plaintext password.
            email: Email address. If omitted when creating, defaults to
                ``{username}@localhost`` so first-run bootstrap doesn't fail
                when the operator hasn't configured an email.

        Returns:
            Dict with admin user fields.
        """
        session = self._session_factory()
        try:
            admin = session.query(User).filter_by(role=ROLE_ADMIN, is_active=True).first()
            if admin is not None:
                return self._user_to_dict(admin)
            # No active admin, but the configured account exists (demoted or
            # deactivated before the last-admin guard): restore it rather than
            # fail every worker start on "Username already exists" (SEC-01).
            # Its password is left as it is.
            existing = session.query(User).filter_by(username=username).first()
            if existing is not None:
                logger.warning("No active admin: restoring %r to an active admin account", username)
                existing.role = ROLE_ADMIN
                existing.is_active = True
                session.commit()
                return self._user_to_dict(existing)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        # No admin exists -- create one
        return self.create_user(
            username=username,
            password=password,
            role=ROLE_ADMIN,
            email=email or f"{username}@localhost",
        )

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------

    @staticmethod
    def _other_active_admins(session, user_id: int) -> int:
        """Active admins other than ``user_id``, seen inside ``session``."""
        return (
            session.query(User)
            .filter(User.role == ROLE_ADMIN, User.is_active.is_(True), User.id != user_id)
            .count()
        )

    @staticmethod
    def _user_to_dict(user: User) -> dict:
        """Convert a User ORM object to a plain dict."""
        return {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "email": user.email,
            "role": user.role,
            "is_active": bool(user.is_active),
        }
