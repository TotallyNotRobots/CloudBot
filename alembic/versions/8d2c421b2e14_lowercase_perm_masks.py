"""lowercase perm masks

Revision ID: 8d2c421b2e14
Revises: f8b0c3806fdf
Create Date: 2026-12-29 01:18:31.655916

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence


# revision identifiers, used by Alembic.
revision: str = "8d2c421b2e14"
down_revision: str | Sequence[str] | None = "f8b0c3806fdf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    table = sa.table(
        "group_member",
        sa.column("connection", sa.String()),
        sa.column("group_id", sa.String()),
        sa.column("mask", sa.String()),
        sa.column("config", sa.Boolean()),
    )
    engine = op.get_bind()
    inspector = sa.inspect(engine)
    if not inspector.has_table(table.name):
        return

    op.execute(sa.update(table).values(mask=sa.func.lower(table.c.mask)))
