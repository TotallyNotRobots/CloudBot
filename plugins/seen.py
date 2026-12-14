import re
import time

from sqlalchemy import (
    Column,
    Float,
    PrimaryKeyConstraint,
    String,
    Table,
    and_,
    insert,
    select,
    update,
)

from cloudbot import hook
from cloudbot.event import Event, EventType
from cloudbot.util import database, timeformat

table = Table(
    "seen_user",
    database.metadata,
    Column("name", String),
    Column("time", Float),
    Column("quote", String),
    Column("chan", String),
    Column("host", String),
    PrimaryKeyConstraint("name", "chan"),
)


def track_seen(event: Event, db) -> None:
    """Tracks messages for the .seen command"""
    # keep private messages private
    now = time.time()
    if event.chan[:1] == "#" and not re.findall(
        "^s/.*/.*/$", event.content.lower()
    ):
        res = db.execute(
            update(table)
            .where(
                and_(
                    table.c.name == event.nick.lower(),
                    table.c.chan == event.chan,
                )
            )
            .values(time=now, quote=event.content, host=str(event.mask))
        )
        if res.rowcount == 0:
            db.execute(
                insert(table).values(
                    name=event.nick.lower(),
                    time=now,
                    quote=event.content,
                    chan=event.chan,
                    host=str(event.mask),
                )
            )

        db.commit()


@hook.event([EventType.message, EventType.action], singlethread=True)
def chat_tracker(event: Event, db) -> None:
    if event.type is EventType.action:
        event.content = f"\x01ACTION {event.content}\x01"

    track_seen(event, db)


@hook.command()
def seen(text: str, nick, chan, db, event: Event) -> str:
    """<nick> <channel> - tells when a nickname was last in active in one of my channels"""

    if event.conn.nick.lower() == text.lower():
        return "You need to get your eyes checked."

    if text.lower() == nick.lower():
        return "Have you looked in a mirror lately?"

    if not event.is_nick_valid(text):
        return "I can't look up that name, its impossible to use!"

    last_seen = db.execute(
        select(table.c.name, table.c.time, table.c.quote).where(
            and_(table.c.name == text.lower(), table.c.chan == chan)
        )
    ).fetchone()

    if not last_seen:
        return f"I've never seen {text} talking in this channel."

    reltime = timeformat.time_since(last_seen[1])
    msg = last_seen[2]
    if msg.startswith("\1ACTION"):
        stripped = msg.strip("\1 ")[6:].strip()
        return f"{text} was last seen {reltime} ago: * {text} {stripped}"

    return f"{text} was last seen {reltime} ago saying: {msg}"
