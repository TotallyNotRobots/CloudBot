"""migrate grab

Revision ID: ab5171c8f1d3
Revises: 1dd19c045639
Create Date: 2026-12-31 04:19:16.622792

"""

from __future__ import annotations

import datetime as dt
from operator import itemgetter
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from typing_extensions import TypedDict

if TYPE_CHECKING:
    from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "ab5171c8f1d3"
down_revision: str | Sequence[str] | None = "1dd19c045639"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class Row(TypedDict):
    name: str
    time: dt.datetime
    quote: str
    chan: str


def upgrade() -> None:
    """Upgrade schema."""
    old = sa.table(
        "grab",
        sa.column("name", sa.String),
        sa.column("time", sa.String),
        sa.column("quote", sa.String),
        sa.column("chan", sa.String),
    )
    engine = op.get_bind()
    if not sa.inspect(engine).has_table(old.name):
        return

    # Untyped SQLite tables from old versions hold floats, newer ones text
    existing = sorted(
        (
            (float(time), name.casefold(), quote, chan.casefold())
            for name, time, quote, chan in engine.execute(sa.select(old))
        ),
        key=itemgetter(0),
    )
    # Later rows overwrite earlier ones, so the newest copy is kept
    rows: dict[tuple[str, str, str], Row] = {
        (name, quote, chan): {
            "name": name,
            "time": dt.datetime.fromtimestamp(time),
            "quote": quote,
            "chan": chan,
        }
        for time, name, quote, chan in existing
    }

    temp_name = f"{old.name}_post_{revision}"
    op.drop_table(temp_name, if_exists=True)
    new_table = op.create_table(
        temp_name,
        sa.Column("name", sa.String, primary_key=True),
        sa.Column("time", sa.DateTime, nullable=False),
        sa.Column("quote", sa.String, primary_key=True),
        sa.Column("chan", sa.String, primary_key=True),
    )
    op.bulk_insert(new_table, [dict(row) for row in rows.values()])
    op.drop_table(old.name)
    op.rename_table(temp_name, old.name)


def downgrade() -> None:
    """Downgrade schema."""
    current = sa.table(
        "grab",
        sa.column("name", sa.String),
        sa.column("time", sa.DateTime),
        sa.column("quote", sa.String),
        sa.column("chan", sa.String),
    )
    engine = op.get_bind()
    if not sa.inspect(engine).has_table(current.name):
        return

    rows = [
        {
            "name": name,
            "time": str(time.timestamp()),
            "quote": quote,
            "chan": chan,
        }
        for name, time, quote, chan in engine.execute(sa.select(current))
    ]
    temp_name = f"{current.name}_pre_{revision}"
    op.drop_table(temp_name, if_exists=True)
    old_table = op.create_table(
        temp_name,
        sa.Column("name", sa.String),
        sa.Column("time", sa.String),
        sa.Column("quote", sa.String),
        sa.Column("chan", sa.String),
    )
    op.bulk_insert(old_table, rows)
    op.drop_table(current.name)
    op.rename_table(temp_name, current.name)
