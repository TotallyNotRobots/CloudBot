"""remove extraneous regex_chans constraint

Revision ID: d3c591b463b1
Revises: 524103ded692
Create Date: 2026-11-21 04:43:39.485280

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence


# revision identifiers, used by Alembic.
revision: str = "d3c591b463b1"
down_revision: str | Sequence[str] | None = "524103ded692"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspect = sa.inspect(bind)
    table = sa.table(
        "regex_chans",
        sa.column("connection", sa.String),
        sa.column("channel", sa.String),
        sa.column("status", sa.String),
    )
    if inspect.has_table(table.name):
        old_ignores = bind.execute(sa.select(table)).mappings().all()

        old_table = f"{table.name}_pre_{revision}"
        op.rename_table(table.name, old_table)
        t = op.create_table(
            table.name,
            sa.Column("connection", sa.String, primary_key=True),
            sa.Column("channel", sa.String, primary_key=True),
            sa.Column("status", sa.String),
        )
        op.bulk_insert(
            t,
            [
                dict(row)
                for row in old_ignores
                if row["connection"] is not None and row["channel"] is not None
            ],
        )
        op.drop_table(old_table)


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    inspect = sa.inspect(bind)
    table = sa.table(
        "regex_chans",
        sa.column("connection", sa.String),
        sa.column("channel", sa.String),
        sa.column("status", sa.String),
    )
    if inspect.has_table(table.name):
        old_ignores = bind.execute(sa.select(table)).mappings().all()

        old_table = f"{table.name}_pre_{revision}_downgrade"
        op.rename_table(table.name, old_table)
        t = op.create_table(
            table.name,
            sa.Column("connection", sa.String),
            sa.Column("channel", sa.String),
            sa.Column("status", sa.String),
            sa.UniqueConstraint("connection", "channel"),
        )
        op.bulk_insert(t, [dict(row) for row in old_ignores])
        op.drop_table(old_table)
