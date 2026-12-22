"""#481: a removed project record's id is never given to a later record.

SQLite gives a new row the highest id in use plus one, so the id of a
removed newest record would go to the next record created. With
AUTOINCREMENT it takes one more than the highest id ever given out.
Migration f088f3abfc03 rebuilds ``projects`` with it, keeping every row of
the table and of the tables that point at it.
"""

import importlib.util
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from shyfem_ui.db.base import Base
from shyfem_ui.models import project, user, workflow  # noqa: F401  (tables)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BEFORE = "dc4f049e0a19"  # the last revision before the projects table was rebuilt
_MIGRATION = "f088f3abfc03_project_ids_never_reused.py"
_CHILD_TABLES = (
    "project_permissions",
    "project_files",
    "grids",
    "simulations",
    "jobs",
    "workflows",
)


def test_the_id_of_a_removed_newest_project_is_not_given_out_again():
    from shyfem_ui.models.project import Project

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)
    with db() as s:
        s.add_all([Project(name="a", work_dir="/a"), Project(name="b", work_dir="/b")])
        s.commit()
        b = s.query(Project).filter_by(name="b").one().id
        s.execute(text("DELETE FROM projects WHERE id = :b"), {"b": b})
        s.commit()
        c = Project(name="c", work_dir="/c")
        s.add(c)
        s.commit()
        assert c.id > b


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
    """Three records, each with a row in every table that names one; then a
    fourth record, removed (a raw delete, as no page did it before)."""
    conn = sqlite3.connect(db)
    try:
        for i, name in enumerate(["admin", "alice", "bob"], start=1):
            _fill(
                conn,
                "users",
                {
                    "id": i,
                    "username": name,
                    "password_hash": "h",
                    "role": "admin" if i == 1 else "user",
                    "is_active": 1,
                },
            )
        for pid in (1, 2, 3):
            # Record 1 has old time stamps, which a rebuild that let the
            # defaults fill them again would change.
            stamps = (
                {"created_at": "2001-02-03 04:05:06", "updated_at": "2002-03-04 05:06:07"}
                if pid == 1
                else {}
            )
            _fill(
                conn,
                "projects",
                {"id": pid, "name": f"p{pid}", "work_dir": f"/w/p{pid}", "owner_id": 2, **stamps},
            )
            _fill(conn, "project_permissions", {"project_id": pid, "user_id": 3, "role": "viewer"})
            _fill(conn, "grids", {"id": pid, "project_id": pid, "name": f"g{pid}"})
            _fill(
                conn,
                "simulations",
                {"id": pid, "project_id": pid, "grid_id": pid, "name": f"s{pid}"},
            )
            _fill(
                conn,
                "project_files",
                {
                    "project_id": pid,
                    "filename": "a.str",
                    "rel_path": f"a{pid}.str",
                    "file_type": "str",
                },
            )
            _fill(
                conn,
                "jobs",
                {
                    "job_uuid": f"j{pid}",
                    "project_id": pid,
                    "simulation_id": pid,
                    "user_id": 2,
                    "status": "COMPLETED",
                },
            )
            _fill(
                conn,
                "workflows",
                {"project_id": pid, "user_id": 2, "status": "COMPLETED", "steps": "[]"},
            )
        _fill(conn, "projects", {"id": 4, "name": "p4", "work_dir": "/w/p4", "owner_id": 2})
        conn.execute("DELETE FROM projects WHERE id = 4")
        conn.commit()
    finally:
        conn.close()


def _state(db: Path) -> dict:
    conn = sqlite3.connect(db)
    try:
        return {
            "rows": {
                t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("projects", *_CHILD_TABLES)
            },
            "tables": sorted(
                r[0]
                for r in conn.execute(
                    # SQLite's own tables aside: AUTOINCREMENT adds sqlite_sequence.
                    "SELECT name FROM sqlite_master WHERE type = 'table' "
                    "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'"
                )
            ),
            # Every other table and index as SQLite keeps it: a rebuild that
            # lost a child's ON DELETE CASCADE, say, changes its SQL.
            "schema": sorted(
                conn.execute(
                    "SELECT type, name, sql FROM sqlite_master WHERE name != 'projects' "
                    "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'"
                ).fetchall()
            ),
            "columns": conn.execute("PRAGMA table_info(projects)").fetchall(),
            "foreign_keys": sorted(conn.execute("PRAGMA foreign_key_list(projects)").fetchall()),
            # Unique and plain indexes by what they cover; batch mode renames
            # SQLite's automatic ones.
            "indexes": sorted(
                (
                    unique,
                    tuple(c[2] for c in conn.execute(f"PRAGMA index_info('{name}')")),
                )
                for _, name, unique, *_ in conn.execute("PRAGMA index_list(projects)")
            ),
            "autoincrement": "AUTOINCREMENT"
            in conn.execute("SELECT sql FROM sqlite_master WHERE name = 'projects'")
            .fetchone()[0]
            .upper(),
        }
    finally:
        conn.close()


def _no_dangling(db: Path) -> list:
    conn = sqlite3.connect(db)
    try:
        conn.execute("PRAGMA foreign_keys=ON")  # as the app connects
        return conn.execute("PRAGMA foreign_key_check").fetchall()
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
    assert all(before["rows"][t] for t in _CHILD_TABLES)  # nothing to compare otherwise

    command.upgrade(cfg, "head")

    after = _state(db)
    assert after["autoincrement"]
    assert after["rows"] == before["rows"]
    for key in ("schema", "columns", "foreign_keys", "indexes", "tables"):
        assert after[key] == before[key], key
    assert _no_dangling(db) == []
    conn = sqlite3.connect(db)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        # The newest record (3) goes, with what points at it; the next record
        # does not get its id.
        for t in ("project_permissions", "project_files", "workflows"):
            conn.execute(f"DELETE FROM {t} WHERE project_id = 3")
        conn.execute("DELETE FROM jobs WHERE project_id = 3")
        conn.execute("DELETE FROM simulations WHERE project_id = 3")
        conn.execute("DELETE FROM grids WHERE project_id = 3")
        conn.execute("DELETE FROM projects WHERE id = 3")
        conn.execute("INSERT INTO projects (name, work_dir) VALUES ('p5', '/w/p5')")
        new = conn.execute("SELECT id FROM projects WHERE name = 'p5'").fetchone()[0]
        assert new > 3
        conn.commit()
    finally:
        conn.close()


def test_the_migration_keeps_every_row_when_connections_turn_foreign_keys_on(tmp_path):
    """With foreign keys on, dropping the old projects table first deletes
    its rows, which fails where a row is still referenced and otherwise
    empties project_permissions: migrations turn them off for their own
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
    assert after["schema"] == before["schema"]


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
    assert _no_dangling(db) == []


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
    path = _REPO_ROOT / "migrations" / "versions" / _MIGRATION
    spec = importlib.util.spec_from_file_location("project_ids_never_reused", path)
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
    """A run that fails after batch mode made its copy leaves
    ``_alembic_tmp_projects`` beside an intact ``projects``; the next start
    must not fail on it."""
    from alembic import command

    db = tmp_path / "old.db"
    cfg = _alembic_cfg(db)
    command.upgrade(cfg, _BEFORE)
    _seed(db)
    before = _state(db)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE _alembic_tmp_projects (id INTEGER PRIMARY KEY AUTOINCREMENT)")
    conn.commit()
    conn.close()

    command.upgrade(cfg, "head")

    after = _state(db)
    assert after["autoincrement"]
    assert after["rows"] == before["rows"]
    assert after["tables"] == before["tables"]  # the copy is gone


def test_the_rebuild_refuses_when_only_the_copy_is_left(tmp_path):
    """``projects`` gone and the copy there: the copy may hold the only rows,
    so nothing is dropped; the database is to be restored from its backup."""
    from alembic import command

    db = tmp_path / "old.db"
    cfg = _alembic_cfg(db)
    command.upgrade(cfg, _BEFORE)
    _seed(db)
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE projects RENAME TO _alembic_tmp_projects")
    conn.commit()
    rows = conn.execute("SELECT * FROM _alembic_tmp_projects ORDER BY id").fetchall()
    conn.close()

    with pytest.raises(RuntimeError, match="backup"):
        command.upgrade(cfg, "head")

    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT * FROM _alembic_tmp_projects ORDER BY id").fetchall() == rows
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [(_BEFORE,)]
    finally:
        conn.close()
