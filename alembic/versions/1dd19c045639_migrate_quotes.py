"""migrate quotes

Revision ID: 1dd19c045639
Revises: 8d2c421b2e14
Create Date: 2026-12-29 18:54:49.556182

"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from typing_extensions import TypedDict

if TYPE_CHECKING:
    from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "1dd19c045639"
down_revision: str | Sequence[str] | None = "8d2c421b2e14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class Row(TypedDict):
    chan: str
    nick: str
    add_nick: str
    msg: str
    time: dt.datetime
    deleted: bool


def upgrade() -> None:
    """Upgrade schema."""
    existing_table = sa.table(
        "new_quote",
        sa.column("chan", sa.String),
        sa.column("nick", sa.String),
        sa.column("add_nick", sa.String),
        sa.column("msg", sa.String),
        sa.column("time", sa.REAL),
        sa.column("deleted", sa.Boolean),
    )

    engine = op.get_bind()
    inspector = sa.inspect(engine)
    if not inspector.has_table(existing_table.name):
        return

    rows: dict[tuple[str, str, str], Row] = {}
    for chan, nick, add_nick, msg, add_time, deleted in engine.execute(
        sa.select(existing_table).order_by(existing_table.c.time)
    ):
        rows.setdefault(
            (chan.lower(), nick, msg),
            {
                "chan": chan.lower(),
                "nick": nick,
                "add_nick": add_nick,
                "msg": msg,
                "time": dt.datetime.fromtimestamp(add_time),
                "deleted": deleted,
            },
        )

    temp_name = f"{existing_table.name}_post_{revision}"
    op.drop_table(temp_name, if_exists=True)
    new_table = op.create_table(
        temp_name,
        sa.Column("chan", sa.String, primary_key=True),
        sa.Column("nick", sa.String, primary_key=True),
        sa.Column("add_nick", sa.String, nullable=False),
        sa.Column("msg", sa.String, primary_key=True),
        sa.Column("time", sa.DateTime, nullable=False),
        sa.Column("deleted", sa.Boolean, nullable=False, default=False),
    )

    op.bulk_insert(new_table, [dict(row) for row in rows.values()])
    op.drop_table(existing_table.name)
    op.rename_table(temp_name, existing_table.name)
