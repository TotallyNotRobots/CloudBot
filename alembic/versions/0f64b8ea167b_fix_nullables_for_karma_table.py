"""Fix nullables for karma table

Revision ID: 0f64b8ea167b
Revises: fd2b4aa50b87
Create Date: 2026-12-16 06:30:44.614442

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "0f64b8ea167b"
down_revision: str | Sequence[str] | None = "fd2b4aa50b87"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    karma_table = sa.table(
        "karma",
        sa.column("name", sa.String),
        sa.column("chan", sa.String),
        sa.column("thing", sa.String),
        sa.column("score", sa.Integer),
    )
    if not inspector.has_table(karma_table.name):
        return

    op.execute(sa.delete(karma_table).where(karma_table.c.score.is_(None)))
    with op.batch_alter_table(karma_table.name) as batch:
        batch.alter_column("score", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("karma") as batch:
        batch.alter_column("score", nullable=True)
