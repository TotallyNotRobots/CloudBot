"""lowercase perm masks

Revision ID: 8d2c421b2e14
Revises: f8b0c3806fdf
Create Date: 2026-12-29 01:18:31.655916

"""

from __future__ import annotations

from collections import defaultdict
from itertools import chain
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

    rows: defaultdict[
        tuple[str, str, str], list[tuple[str, str, str, bool | None]]
    ] = defaultdict(list)
    for conn, group_id, mask, config in engine.execute(
        sa.select(
            table.c.connection, table.c.group_id, table.c.mask, table.c.config
        )
    ):
        rows[(conn, group_id, mask.lower())].append(
            (conn, group_id, mask, config)
        )

    for key, members in rows.items():
        if len(members) > 1:
            to_keep = next(
                (member for member in members if member[3]), members[0]
            )
            members.remove(to_keep)
        else:
            members.clear()

    for conn, group_id, mask, config in chain.from_iterable(rows.values()):
        op.execute(
            sa.delete(table).where(
                table.c.connection == conn,
                table.c.group_id == group_id,
                table.c.mask == mask,
            )
        )

    op.execute(sa.update(table).values(mask=sa.func.lower(table.c.mask)))
