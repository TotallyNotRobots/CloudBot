"""migrate profile

Revision ID: 624c7e692bd7
Revises: ab5171c8f1d3
Create Date: 2026-12-31 04:32:43.504227

"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "624c7e692bd7"
down_revision: str | Sequence[str] | None = "ab5171c8f1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    names = ("chan", "nick", "category", "text")
    old = sa.table("profile", *(sa.column(n, sa.String) for n in names))
    engine = op.get_bind()
    if not sa.inspect(engine).has_table(old.name):
        return

    rows: dict[tuple[str, str, str], str] = {}
    normalized: set[tuple[str, str, str]] = set()
    for chan, nick, category, text in engine.execute(sa.select(old)):
        key = (chan.casefold(), nick.casefold(), category.casefold())
        is_normalized = key == (chan, nick, category)
        # Prefer the row the plugin can currently read and update
        if is_normalized or key not in normalized:
            rows[key] = text

        if is_normalized:
            normalized.add(key)

    temp_name = f"{old.name}_post_{revision}"
    op.drop_table(temp_name, if_exists=True)
    new_table = op.create_table(
        temp_name,
        sa.Column("chan", sa.String, primary_key=True),
        sa.Column("nick", sa.String, primary_key=True),
        sa.Column("category", sa.String, primary_key=True),
        sa.Column("text", sa.String, nullable=False),
    )
    op.bulk_insert(
        new_table,
        [
            {"chan": c, "nick": n, "category": k, "text": t}
            for (c, n, k), t in rows.items()
        ],
    )
    op.drop_table(old.name)
    op.rename_table(temp_name, old.name)


def downgrade() -> None:
    """Downgrade schema."""
    names = ("chan", "nick", "category", "text")
    current = sa.table("profile", *(sa.column(n, sa.String) for n in names))
    engine = op.get_bind()
    if not sa.inspect(engine).has_table(current.name):
        return

    rows = [
        dict(zip(names, row, strict=True))
        for row in engine.execute(sa.select(current))
    ]
    temp_name = f"{current.name}_pre_{revision}"
    op.drop_table(temp_name, if_exists=True)
    old_table = op.create_table(
        temp_name, *(sa.Column(n, sa.String) for n in names)
    )
    op.bulk_insert(old_table, rows)
    op.drop_table(current.name)
    op.rename_table(temp_name, current.name)
