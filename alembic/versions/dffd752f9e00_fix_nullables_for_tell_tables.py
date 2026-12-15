"""Fix nullables for tell tables

Revision ID: dffd752f9e00
Revises: d3c591b463b1
Create Date: 2026-12-15 06:10:29.089126

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "dffd752f9e00"
down_revision: str | Sequence[str] | None = "d3c591b463b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("tell_ignores"):
        with op.batch_alter_table("tell_ignores") as batch:
            batch.alter_column("setter", nullable=False)
            batch.alter_column("set_at", nullable=False)

    if inspector.has_table("tell_user_ignores"):
        with op.batch_alter_table("tell_user_ignores") as batch:
            batch.alter_column("set_at", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("tell_ignores"):
        with op.batch_alter_table("tell_ignores") as batch:
            batch.alter_column("setter", nullable=True)
            batch.alter_column("set_at", nullable=True)

    if inspector.has_table("tell_user_ignores"):
        with op.batch_alter_table("tell_user_ignores") as batch:
            batch.alter_column("set_at", nullable=True)
