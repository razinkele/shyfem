"""users ids never reused

#478: SQLite gives a new row one more than the highest id in use, so the
id of a deleted newest account went to the next account created, and
whatever still held the old id (a page drawn earlier, memory of a running
app) then named the new account. With AUTOINCREMENT a new id is one more
than the highest id ever given out (kept in ``sqlite_sequence``).

SQLite cannot add AUTOINCREMENT to a table, so batch mode rebuilds
``users``: create a copy with the option, copy the rows (ids included),
drop the old table, rename the copy. The copy sets the sequence to the
highest id copied; an id deleted before this revision and above that is
given out once more.

Dropping the old table requires foreign keys to be off for the
migration's connection (``migrations/env.py`` turns them off). With them
on, SQLite first deletes the old table's rows: where a row is still
referenced that fails, leaving the half-made copy behind (the next try
then fails too); where none is, ON DELETE CASCADE empties
``project_permissions``. The upgrade refuses to run instead.

PostgreSQL, the other database the app supports, never takes an id back,
so nothing is done there.

Revision ID: dc4f049e0a19
Revises: 3b483e11a899
Create Date: 2026-12-22 11:44:25.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'dc4f049e0a19'
down_revision: Union[str, Sequence[str], None] = '3b483e11a899'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _rebuild_users(autoincrement: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return
    if bind.exec_driver_sql("PRAGMA foreign_keys").scalar():
        raise RuntimeError(
            "Rebuilding the users table needs foreign keys off for the migration's "
            "connection: with them on, dropping the old table first deletes its rows, "
            "which fails where a row is still referenced and otherwise empties "
            "project_permissions."
        )
    with op.batch_alter_table(
        "users",
        recreate="always",
        table_kwargs={"sqlite_autoincrement": autoincrement},
    ):
        pass


def upgrade() -> None:
    _rebuild_users(autoincrement=True)


def downgrade() -> None:
    _rebuild_users(autoincrement=False)
