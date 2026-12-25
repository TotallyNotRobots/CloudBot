"""remove unused notes priority

Revision ID: 506c14816ce4
Revises: 0f64b8ea167b
Create Date: 2026-12-25 01:35:02.130937

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "506c14816ce4"
down_revision: str | Sequence[str] | None = "0f64b8ea167b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("notes"):
        return

    with op.batch_alter_table("notes") as batch:
        batch.drop_column("priority")


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("notes"):
        return

    with op.batch_alter_table("notes") as batch:
        batch.add_column(
            sa.Column(
                "priority", sa.Integer(), autoincrement=False, nullable=True
            )
        )
