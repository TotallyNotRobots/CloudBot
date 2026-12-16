from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, final

from sqlalchemy import and_, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from cloudbot import hook
from cloudbot.event import Event, EventType
from cloudbot.util import database, timeformat

if TYPE_CHECKING:
    from cloudbot.client import Client


@final
class SeenUser(database.Base):
    __tablename__ = "seen_user"

    name: Mapped[str] = mapped_column(primary_key=True)
    time: Mapped[float]
    quote: Mapped[str]
    chan: Mapped[str] = mapped_column(primary_key=True)
    host: Mapped[str]


def track_seen(event: Event, db: Session) -> None:
    """Tracks messages for the .seen command"""
    # keep private messages private
    now = time.time()
    if (
        event.content is not None
        and event.nick is not None
        and event.chan is not None
        and event.chan[:1] == "#"
        and not re.findall("^s/.*/.*/$", event.content.lower())
    ):
        db.merge(
            SeenUser(
                name=event.nick.lower(),
                time=now,
                quote=event.content,
                chan=event.chan,
                host=str(event.mask),
            )
        )

        db.commit()


@hook.event([EventType.message, EventType.action], singlethread=True)
def chat_tracker(event: Event, db: Session) -> None:
    if event.type is EventType.action:
        event.content = f"\x01ACTION {event.content}\x01"

    track_seen(event, db)


@hook.command()
def seen(
    text: str, nick: str, chan: str, db: Session, event: Event, conn: Client
) -> str:
    """<nick> <channel> - tells when a nickname was last in active in one of my channels"""

    if conn.nick.lower() == text.lower():
        return "You need to get your eyes checked."

    if text.lower() == nick.lower():
        return "Have you looked in a mirror lately?"

    if not event.is_nick_valid(text):
        return "I can't look up that name, its impossible to use!"

    last_seen = db.execute(
        select(SeenUser.name, SeenUser.time, SeenUser.quote).where(
            and_(SeenUser.name == text.lower(), SeenUser.chan == chan)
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
