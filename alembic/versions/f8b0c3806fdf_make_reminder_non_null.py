"""make reminder non-null

Revision ID: f8b0c3806fdf
Revises: 6881386b8743
Create Date: 2026-12-27 04:00:29.181308

"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence


# revision identifiers, used by Alembic.
revision: str = "f8b0c3806fdf"
down_revision: str | Sequence[str] | None = "6881386b8743"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_table_name: Final = "reminders"


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    table = sa.table(
        _table_name,
        sa.column("network", sa.String),
        sa.column("added_user", sa.String),
        sa.column("added_time", sa.DateTime),
        sa.column("added_chan", sa.String),
        sa.column("message", sa.String),
        sa.column("remind_time", sa.DateTime),
    )

    if not inspector.has_table(table.name):
        return

    op.execute(
        sa.delete(table).where(
            sa.or_(
                table.c.added_chan.is_(None),
                table.c.message.is_(None),
                table.c.remind_time.is_(None),
            )
        )
    )

    with op.batch_alter_table(table.name) as batch:
        batch.alter_column("added_chan", nullable=False)
        batch.alter_column("message", nullable=False)
        batch.alter_column("remind_time", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(_table_name):
        return

    with op.batch_alter_table(_table_name) as batch:
        batch.alter_column("added_chan", nullable=True)
        batch.alter_column("message", nullable=True)
        batch.alter_column("remind_time", nullable=True)
