"""#478: a deleted account's id is never given to a later account.

SQLite gives a new row the highest id in use plus one, so the id of a
deleted newest account went to the next account created. With
AUTOINCREMENT it takes one more than the highest id ever given out.
"""

import importlib.util
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from shyfem_ui.db.base import Base
from shyfem_ui.models import project, user, workflow  # noqa: F401  (tables)
from shyfem_ui.services.auth_service import AuthService

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BEFORE = "3b483e11a899"  # the last revision before the users table was rebuilt
_CHILD_TABLES = (
    "projects",
    "project_permissions",
    "auth_sessions",
    "ws_auth_tokens",
    "jobs",
    "workflows",
)


def _account(svc, name, role="user"):
    return svc.create_user(name, "pw-12345678", email=f"{name}@example.com", role=role)


def test_the_id_of_a_deleted_newest_account_is_not_given_out_again():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    svc = AuthService(session_factory=sessionmaker(bind=engine))
    _account(svc, "alice", role="admin")
    bob = _account(svc, "bob")
    svc.delete_user(bob["id"])
    carol = _account(svc, "carol")
    assert carol["id"] > bob["id"]


def _alembic_cfg(db: Path):
    from alembic.config import Config as AlembicConfig

    cfg = AlembicConfig(str(_REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    cfg.config_file_name = None
    return cfg


def _fill(conn, table, values):
    """Insert ``values`` plus a placeholder for every other required column."""
    row = dict(values)
    for _, name, typ, notnull, default, pk in conn.execute(f"PRAGMA table_info({table})"):
        if name in row or pk or not notnull or default is not None:
            continue
        t = (typ or "").upper()
        if "INT" in t or "BOOL" in t:
            row[name] = 0
        elif "DATE" in t or "TIME" in t:
            row[name] = "2026-12-22 00:00:00"
        else:
            row[name] = f"{table}-{name}"
    names = ", ".join(row)
    marks = ", ".join("?" * len(row))
    conn.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", list(row.values()))


def _seed(db: Path) -> None:
    """Five accounts, the last deleted, and a row in every table that names one."""
    conn = sqlite3.connect(db)
    try:
        for i, name in enumerate(["admin", "alice", "bob", "carol", "dave"], start=1):
            _fill(
                conn,
                "users",
                {
                    "id": i,
                    "username": name,
                    "email": f"{name}@example.com",
                    "password_hash": "h",
                    "role": "admin" if i == 1 else "user",
                    "is_active": 1,
                },
            )
        _fill(conn, "projects", {"id": 1, "name": "p", "owner_id": 2})
        _fill(conn, "project_permissions", {"project_id": 1, "user_id": 3})
        _fill(conn, "auth_sessions", {"token": "s" * 64, "user_id": 2})
        _fill(conn, "ws_auth_tokens", {"token": "w" * 64, "user_id": 3})
        _fill(conn, "jobs", {"user_id": 3, "project_id": 1})
        _fill(conn, "workflows", {"user_id": 4})
        conn.execute("DELETE FROM users WHERE id = 5")
        conn.commit()
    finally:
        conn.close()


def _state(db: Path) -> dict:
    conn = sqlite3.connect(db)
    try:
        return {
            "rows": {
                t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("users", *_CHILD_TABLES)
            },
            "tables": sorted(
                r[0]
                for r in conn.execute(
                    # SQLite's own tables aside: AUTOINCREMENT adds sqlite_sequence,
                    # and SQLite never drops it again.
                    "SELECT name FROM sqlite_master WHERE type = 'table' "
                    "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'"
                )
            ),
            "columns": conn.execute("PRAGMA table_info(users)").fetchall(),
            "indexes": sorted((r[1], r[2]) for r in conn.execute("PRAGMA index_list(users)")),
            "autoincrement": "AUTOINCREMENT"
            in conn.execute("SELECT sql FROM sqlite_master WHERE name = 'users'")
            .fetchone()[0]
            .upper(),
        }
    finally:
        conn.close()


def test_the_migration_keeps_every_row_and_stops_reusing_ids(tmp_path):
    from alembic import command

    db = tmp_path / "old.db"
    cfg = _alembic_cfg(db)
    command.upgrade(cfg, _BEFORE)
    _seed(db)
    before = _state(db)
    assert not before["autoincrement"]

    command.upgrade(cfg, "head")

    after = _state(db)
    assert after["autoincrement"]
    assert after["rows"] == before["rows"]
    assert after["columns"] == before["columns"]
    assert after["indexes"] == before["indexes"]
    conn = sqlite3.connect(db)
    try:
        conn.execute("PRAGMA foreign_keys=ON")  # as the app connects
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # The newest account (carol, 4) goes; the next one does not get her id.
        conn.execute("DELETE FROM workflows WHERE user_id = 4")
        conn.execute("DELETE FROM users WHERE id = 4")
        conn.execute(
            "INSERT INTO users (username, password_hash, role, is_active) "
            "VALUES ('erin', 'h', 'user', 1)"
        )
        erin = conn.execute("SELECT id FROM users WHERE username = 'erin'").fetchone()[0]
        assert erin > 4
        conn.commit()
    finally:
        conn.close()


def test_the_migration_keeps_every_row_when_connections_turn_foreign_keys_on(tmp_path):
    """The tests' conftest turns foreign keys on for every connection, the
    migrations' own included (the app's engine does so for its own); this
    test does it itself, so it holds without that listener. With them on,
    dropping the old users table first deletes its rows, which fails where a
    row is still referenced: migrations turn them off for their own
    connection, whatever a connect listener does."""
    from alembic import command

    db = tmp_path / "old.db"
    cfg = _alembic_cfg(db)
    command.upgrade(cfg, _BEFORE)
    _seed(db)
    before = _state(db)

    def foreign_keys_on(dbapi_conn, _record):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    event.listen(Engine, "connect", foreign_keys_on)
    try:
        command.upgrade(cfg, "head")
    finally:
        event.remove(Engine, "connect", foreign_keys_on)
    after = _state(db)
    assert after["autoincrement"]
    assert after["rows"] == before["rows"]
    assert after["tables"] == before["tables"]


def test_the_downgrade_gives_back_the_old_table(tmp_path):
    from alembic import command

    db = tmp_path / "old.db"
    cfg = _alembic_cfg(db)
    command.upgrade(cfg, _BEFORE)
    _seed(db)
    before = _state(db)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, _BEFORE)
    assert _state(db) == before


def test_the_migration_itself_refuses_to_run_with_foreign_keys_on(tmp_path):
    """Run by another environment that leaves foreign keys on, the upgrade
    stops before it drops anything."""
    from alembic import command
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    db = tmp_path / "old.db"
    command.upgrade(_alembic_cfg(db), _BEFORE)
    _seed(db)
    before = _state(db)
    path = _REPO_ROOT / "migrations" / "versions" / "dc4f049e0a19_users_ids_never_reused.py"
    spec = importlib.util.spec_from_file_location("users_ids_never_reused", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine(f"sqlite:///{db}")
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            ctx = MigrationContext.configure(conn, opts={"render_as_batch": True})
            with Operations.context(ctx), pytest.raises(RuntimeError, match="foreign keys"):
                migration.upgrade()
    finally:
        engine.dispose()
    assert _state(db) == before


def test_a_copy_left_by_a_failed_run_is_dropped_and_the_rebuild_runs(tmp_path):
    """A run that fails after batch mode made its copy (a lock held too long,
    say) leaves ``_alembic_tmp_users`` beside an intact ``users``; the next
    start must not fail on it."""
    from alembic import command

    db = tmp_path / "old.db"
    cfg = _alembic_cfg(db)
    command.upgrade(cfg, _BEFORE)
    _seed(db)
    before = _state(db)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE _alembic_tmp_users (id INTEGER PRIMARY KEY AUTOINCREMENT)")
    conn.commit()
    conn.close()

    command.upgrade(cfg, "head")

    after = _state(db)
    assert after["autoincrement"]
    assert after["rows"] == before["rows"]
    assert after["tables"] == before["tables"]  # the copy is gone


def test_the_rebuild_refuses_when_only_the_copy_is_left(tmp_path):
    """``users`` gone and the copy there: the copy may hold the only rows, so
    nothing is dropped; the database is to be restored from its backup."""
    from alembic import command

    db = tmp_path / "old.db"
    cfg = _alembic_cfg(db)
    command.upgrade(cfg, _BEFORE)
    _seed(db)
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE users RENAME TO _alembic_tmp_users")
    conn.commit()
    rows = conn.execute("SELECT * FROM _alembic_tmp_users ORDER BY id").fetchall()
    conn.close()

    with pytest.raises(RuntimeError, match="backup"):
        command.upgrade(cfg, "head")

    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT * FROM _alembic_tmp_users ORDER BY id").fetchall() == rows
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [(_BEFORE,)]
    finally:
        conn.close()
