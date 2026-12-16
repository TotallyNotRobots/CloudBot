"""Fix nullables for seen table

Revision ID: fd2b4aa50b87
Revises: dffd752f9e00
Create Date: 2026-12-16 04:27:24.312456

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence


# revision identifiers, used by Alembic.
revision: str = "fd2b4aa50b87"
down_revision: str | Sequence[str] | None = "dffd752f9e00"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    seen_table = sa.table(
        "seen_user",
        sa.column("name", sa.String),
        sa.column("time", sa.Float),
        sa.column("quote", sa.String),
        sa.column("chan", sa.String),
        sa.column("host", sa.String),
    )
    if not inspector.has_table(seen_table.name):
        return

    op.execute(
        sa.delete(seen_table).where(
            sa.or_(
                seen_table.c.time.is_(None),
                seen_table.c.quote.is_(None),
                seen_table.c.host.is_(None),
            )
        )
    )
    with op.batch_alter_table(seen_table.name) as batch:
        batch.alter_column("time", nullable=False)
        batch.alter_column("quote", nullable=False)
        batch.alter_column("host", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("seen_user") as batch:
        batch.alter_column("time", nullable=True)
        batch.alter_column("quote", nullable=True)
        batch.alter_column("host", nullable=True)
