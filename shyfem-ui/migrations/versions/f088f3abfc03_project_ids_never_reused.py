"""project ids never reused

#481: the Admin page is to remove project records. SQLite gives a new row
one more than the highest id in use, so the id of a removed newest record
would go to the next record created, and whatever still held the old id (a
session's open project, a page's buttons, memory of a running app) would
then name the new record. No ``projects`` row was ever deleted before, so
no id was ever given out twice. With AUTOINCREMENT a new id is one more
than the highest id ever given out (kept in ``sqlite_sequence``), as
dc4f049e0a19 did for ``users`` (#478).

SQLite cannot add AUTOINCREMENT to a table, so batch mode rebuilds
``projects``: create a copy with the option, copy the rows (ids included),
drop the old table, rename the copy. The copy sets the sequence to the
highest id copied.

Dropping the old table requires foreign keys to be off for the
migration's connection (``migrations/env.py`` turns them off). With them
on, SQLite first deletes the old table's rows: where a row is still
referenced (grids, simulations, file rows, jobs) that fails; where none
is, ON DELETE CASCADE empties ``project_permissions``. The migration, up or
down, refuses to run instead.

The copy is created apart from the transaction that fills it, drops
``projects`` and renames the copy, so a run that fails in between (a lock
held too long, say) leaves the copy beside an intact ``projects``, and
every later run would fail on it. Such a copy is dropped first; with
``projects`` itself gone the copy may hold the only rows, and the
migration refuses.

PostgreSQL, the other database the app supports, never takes an id back,
so nothing is done there.

Revision ID: f088f3abfc03
Revises: dc4f049e0a19
Create Date: 2026-12-22 19:35:17.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f088f3abfc03"
down_revision: Union[str, Sequence[str], None] = "dc4f049e0a19"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "projects"
_COPY = "_alembic_tmp_projects"  # the name batch mode gives its copy


def _rebuild_projects(autoincrement: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return
    if bind.exec_driver_sql("PRAGMA foreign_keys").scalar():
        raise RuntimeError(
            "Rebuilding the projects table needs foreign keys off for the migration's "
            "connection: with them on, dropping the old table first deletes its rows, "
            "which fails where a row is still referenced and otherwise empties "
            "project_permissions."
        )
    tables = {
        name
        for (name,) in bind.exec_driver_sql("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    if _COPY in tables:
        if _TABLE not in tables:
            raise RuntimeError(
                f"The {_TABLE} table is missing and {_COPY} is there, perhaps with the "
                "only copy of its rows: restore the database from its backup."
            )
        op.drop_table(_COPY)  # left by a run that failed before its rename
    with op.batch_alter_table(
        _TABLE,
        recreate="always",
        table_kwargs={"sqlite_autoincrement": autoincrement},
    ):
        pass


def upgrade() -> None:
    _rebuild_projects(autoincrement=True)


def downgrade() -> None:
    _rebuild_projects(autoincrement=False)
