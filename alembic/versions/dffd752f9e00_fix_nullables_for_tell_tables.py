"""Fix nullables for tell tables

Revision ID: dffd752f9e00
Revises: d3c591b463b1
Create Date: 2026-12-15 06:10:29.089126

"""

from __future__ import annotations

import datetime as dt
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
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    disable_table = sa.table(
        "tell_ignores",
        sa.column("conn", sa.String),
        sa.column("target", sa.String),
        sa.column("setter", sa.String),
        sa.column("set_at", sa.DateTime),
    )
    ignore_table = sa.table(
        "tell_user_ignores",
        sa.column("conn", sa.String),
        sa.column("set_at", sa.DateTime),
        sa.column("nick", sa.String),
        sa.column("mask", sa.String),
    )
    if inspector.has_table("tell_ignores"):
        op.execute(
            sa.update(disable_table)
            .where(disable_table.c.setter.is_(None))
            .values(setter="<unknown>")
        )
        op.execute(
            sa.update(disable_table)
            .where(disable_table.c.set_at.is_(None))
            .values(set_at=dt.datetime.min)
        )

        with op.batch_alter_table("tell_ignores") as batch:
            batch.alter_column("setter", nullable=False)
            batch.alter_column("set_at", nullable=False)

    if inspector.has_table("tell_user_ignores"):
        op.execute(
            sa.update(ignore_table)
            .where(ignore_table.c.set_at.is_(None))
            .values(set_at=dt.datetime.min)
        )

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
