"""correct notes nullness

Revision ID: 6881386b8743
Revises: 506c14816ce4
Create Date: 2026-12-25 01:40:51.352080

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "6881386b8743"
down_revision: str | Sequence[str] | None = "506c14816ce4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    table = sa.table(
        "notes",
        sa.column("note_id", sa.Integer),
        sa.column("connection", sa.String),
        sa.column("user", sa.String),
        sa.column("text", sa.String),
        sa.column("priority", sa.Integer),
        sa.column("deleted", sa.Boolean),
        sa.column("added", sa.DateTime),
    )

    if not inspector.has_table(table.name):
        return

    op.execute(
        sa.delete(table).where(
            sa.or_(
                table.c.text.is_(None),
                table.c.deleted.is_(None),
                table.c.added.is_(None),
            )
        )
    )

    with op.batch_alter_table(table.name) as batch:
        batch.alter_column("text", nullable=False)
        batch.alter_column("deleted", nullable=False)
        batch.alter_column("added", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("notes"):
        return

    with op.batch_alter_table("notes") as batch:
        batch.alter_column("text", nullable=True)
        batch.alter_column("deleted", nullable=True)
        batch.alter_column("added", nullable=True)
