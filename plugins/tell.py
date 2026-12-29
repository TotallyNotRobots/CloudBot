from __future__ import annotations

import datetime as dt
from collections import defaultdict
from fnmatch import fnmatch
from typing import TYPE_CHECKING, final

import sqlalchemy as sa
from sqlalchemy import and_, delete, not_, update
from sqlalchemy.orm import Mapped, Session, mapped_column
from sqlalchemy.sql import select

from cloudbot import hook
from cloudbot.event import CommandEvent, Event, EventType
from cloudbot.util import database, timeformat, web
from cloudbot.util.formatting import gen_markdown_table
from cloudbot.util.web import Syntax

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Sequence

    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.event_functions import EventNotice


@final
class TellMessage(database.Base):
    __tablename__ = "tell_messages"

    msg_id: Mapped[int] = mapped_column(
        primary_key=True, autoincrement=True, init=False
    )
    conn: Mapped[str | None] = mapped_column(index=True)
    sender: Mapped[str | None]
    target: Mapped[str | None] = mapped_column(index=True)
    message: Mapped[str | None]
    is_read: Mapped[bool] = mapped_column(default=False, index=True)
    time_sent: Mapped[dt.datetime | None] = mapped_column(default=None)
    time_read: Mapped[dt.datetime | None] = mapped_column(default=None)

    def format_for_message(self) -> str:
        if self.time_sent is None:
            reltime = "an unknown time"
        else:
            reltime = timeformat.time_since(self.time_sent)

        return f"{self.sender} sent you a message {reltime} ago: {self.message}"

    def mark_read(self, now: dt.datetime | None = None) -> None:
        if now is None:
            now = dt.datetime.now()

        self.is_read = True
        self.time_read = now


@final
class TellDisable(database.Base):
    __tablename__ = "tell_ignores"

    conn: Mapped[str] = mapped_column(primary_key=True)
    target: Mapped[str] = mapped_column(primary_key=True)
    setter: Mapped[str]
    set_at: Mapped[dt.datetime]


@final
class TellIgnore(database.Base):
    __tablename__ = "tell_user_ignores"

    conn: Mapped[str] = mapped_column(primary_key=True)
    set_at: Mapped[dt.datetime]
    nick: Mapped[str] = mapped_column(primary_key=True)
    mask: Mapped[str] = mapped_column(primary_key=True)


disable_cache: dict[str, set[str]] = defaultdict(set)
ignore_cache: dict[str, dict[str, list[str]]] = defaultdict(
    lambda: defaultdict(list)
)
tell_cache: list[tuple[str, str]] = []


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache: list[tuple[str, str]] = []
    for conn, target in db.execute(
        select(TellMessage.conn, TellMessage.target).where(
            not_(TellMessage.is_read)
        )
    ):
        if conn is None or target is None:
            continue

        new_cache.append((conn, target))

    tell_cache.clear()
    tell_cache.extend(new_cache)


@hook.on_start()
def load_disabled(db: Session) -> None:
    new_cache = defaultdict[str, set[str]](set)
    for row in db.scalars(select(TellDisable)):
        new_cache[row.conn].add(row.target.lower())

    disable_cache.clear()
    disable_cache.update(new_cache)


@hook.on_start()
def load_ignores(db: Session) -> None:
    new_cache = ignore_cache.copy()
    new_cache.clear()
    for row in db.scalars(select(TellIgnore)):
        new_cache[row.conn.lower()][row.nick.lower()].append(row.mask)

    ignore_cache.clear()
    ignore_cache.update(new_cache)


def is_disable(conn: Client, target: str) -> bool:
    return target.lower() in disable_cache[conn.name.lower()]


def ignore_exists(conn: Client, nick: str, mask: str) -> bool:
    return mask in ignore_cache[conn.name.lower()][nick.lower()]


def can_send_to_user(conn: Client, sender: str, target: str) -> bool:
    if target.lower() in disable_cache[conn.name.lower()]:
        return False

    for mask in ignore_cache[conn.name.lower()][target.lower()]:
        if fnmatch(sender, mask):
            return False

    return True


def add_disable(
    db: Session,
    conn: Client,
    setter: str,
    target: str,
    now: dt.datetime | None = None,
) -> None:
    if now is None:
        now = dt.datetime.now()

    db.add(
        TellDisable(
            conn=conn.name.lower(),
            setter=setter,
            set_at=now,
            target=target.lower(),
        )
    )
    db.commit()
    load_disabled(db)


def del_disable(db: Session, conn: Client, target: str) -> None:
    db.execute(
        delete(TellDisable).where(
            and_(
                TellDisable.conn == conn.name.lower(),
                TellDisable.target == target.lower(),
            )
        )
    )
    db.commit()
    load_disabled(db)


def list_disabled(
    db: Session, conn: Client
) -> Generator[tuple[str, str, str, str]]:
    for row in db.scalars(
        select(TellDisable).where(TellDisable.conn == conn.name.lower())
    ):
        yield (row.conn, row.target, row.setter, row.set_at.ctime())


def add_ignore(
    db: Session,
    conn: Client,
    nick: str,
    mask: str,
    now: dt.datetime | None = None,
) -> None:
    if now is None:
        now = dt.datetime.now()

    db.add(
        TellIgnore(
            conn=conn.name.lower(),
            set_at=now,
            nick=nick.lower(),
            mask=mask.lower(),
        )
    )
    db.commit()
    load_ignores(db)


def del_ignore(db: Session, conn: Client, nick: str, mask: str) -> None:
    db.execute(
        delete(TellIgnore).where(
            and_(
                TellIgnore.conn == conn.name.lower(),
                TellIgnore.nick == nick.lower(),
                TellIgnore.mask == mask.lower(),
            )
        )
    )
    db.commit()
    load_ignores(db)


def list_ignores(conn: Client, nick: str) -> Iterable[str]:
    yield from ignore_cache[conn.name.lower()][nick.lower()]


def get_unread(db: Session, server: str, target: str) -> Sequence[TellMessage]:
    query = (
        select(TellMessage)
        .where(not_(TellMessage.is_read))
        .where(TellMessage.conn == server)
        .where(TellMessage.target == target.lower())
        .order_by(TellMessage.time_sent)
    )

    return db.scalars(query).all()


def count_unread(db: Session, server: str, target: str) -> int:
    query = (
        select(sa.func.count(TellMessage.msg_id))
        .where(TellMessage.conn == server.lower())
        .where(TellMessage.target == target.lower())
        .where(not_(TellMessage.is_read))
    )

    return db.scalar(query) or 0


def read_all_tells(db: Session, server: str, target: str) -> None:
    query = (
        update(TellMessage)
        .where(TellMessage.conn == server.lower())
        .where(TellMessage.target == target.lower())
        .where(TellMessage.is_read.is_(False))
        .values(is_read=True)
    )
    db.execute(query)
    db.commit()
    load_cache(db)


def add_tell(
    db: Session, server: str, sender: str, target: str, message: str
) -> None:
    new_tell = TellMessage(
        conn=server.lower(),
        sender=sender.lower(),
        target=target.lower(),
        message=message,
        time_sent=dt.datetime.now(),
    )
    db.add(new_tell)
    db.commit()
    load_cache(db)


def tell_check(conn: str, nick: str) -> bool:
    for _conn, _target in tell_cache:
        if (conn, nick.lower()) == (_conn, _target):
            return True

    return False


@hook.event([EventType.message, EventType.action], singlethread=True)
def tellinput(
    conn: Client, db: Session, nick: str, notice: EventNotice, content: str
) -> None:
    if "showtells" in content.lower():
        return

    if not tell_check(conn.name, nick):
        return

    tells = get_unread(db, conn.name, nick)

    if not tells:
        return

    first_tell = tells[0]
    reply = first_tell.format_for_message()

    if len(tells) > 1:
        reply += f" (+{len(tells) - 1} more, {conn.config.command_prefix[0]}showtells to view)"

    notice(reply)

    first_tell.mark_read()
    db.commit()
    load_cache(db)


@hook.command(autohelp=False)
def showtells(
    nick: str, notice: EventNotice, db: Session, conn: Client
) -> None:
    """- View all pending tell messages (sent in a notice)."""

    tells = get_unread(db, conn.name, nick)

    if not tells:
        notice("You have no pending messages.")
        return

    for tell in tells:
        notice(tell.format_for_message())

    read_all_tells(db, conn.name, nick)


@hook.command("tell")
def tell_cmd(
    text: str,
    nick: str,
    db: Session,
    conn: Client,
    mask: str,
    event: CommandEvent,
) -> None:
    """<nick> <message> - Relay <message> to <nick> when <nick> is around."""
    query = text.split(" ", 1)

    if len(query) != 2:
        event.notice_doc()
        return

    target = query[0]
    message = query[1].strip()
    sender = nick

    if not can_send_to_user(conn, mask, target):
        event.notice("You may not send a tell to that user.")
        return

    if target.lower() == sender.lower():
        event.notice("Have you looked in a mirror lately?")
        return

    if (
        not event.is_nick_valid(target.lower())
        or target.lower() == conn.nick.lower()
    ):
        event.notice(f"Invalid nick '{target}'.")
        return

    if count_unread(db, conn.name, target.lower()) >= 10:
        event.notice(f"Sorry, {target} has too many messages queued already.")
        return

    add_tell(db, conn.name, sender, target.lower(), message)
    event.notice(
        f"Your message has been saved, and {target} will be notified once they are active."
    )


async def check_permissions(event: Event, *perms: str) -> bool:
    for perm in perms:
        if await event.has_permission(perm):
            return True

    return False


@hook.command("telldisable", autohelp=False)
def tell_disable(
    conn: Client,
    db: Session,
    text: str,
    nick: str,
    event: Event,
    bot: AbstractBot,
) -> str | None:
    """[nick] - Disable the sending of tells to [nick]"""
    is_self = False
    if not text or text.casefold() == nick.casefold():
        text = nick
        is_self = True
    elif not bot.run_coro_from_thread(
        check_permissions, event, "botcontrol", "ignore"
    ):
        event.notice("Sorry, you are not allowed to use this command.")
        return None

    target = text.split()[0]
    if is_disable(conn, target):
        return f"Tells are already disabled for {('you' if is_self else f'{target!r}')}."

    add_disable(db, conn, nick, target)
    return (
        f"Tells are now disabled for {('you' if is_self else f'{target!r}')}."
    )


@hook.command("tellenable", autohelp=False)
def tell_enable(
    conn: Client,
    db: Session,
    text: str,
    event: Event,
    nick: str,
    bot: AbstractBot,
) -> str | None:
    """[nick] - Enable the sending of tells to [nick]"""
    is_self = False
    if not text or text.casefold() == nick.casefold():
        text = nick
        is_self = True
    elif not bot.run_coro_from_thread(
        check_permissions, event, "botcontrol", "ignore"
    ):
        event.notice("Sorry, you are not allowed to use this command.")
        return None

    target = text.split()[0]
    if not is_disable(conn, target):
        return f"Tells are already enabled for {('you' if is_self else f'{target!r}')}."

    del_disable(db, conn, target)
    return f"Tells are now enabled for {('you' if is_self else f'{target!r}')}."


@hook.command(
    "listtelldisabled", permissions=["botcontrol", "ignore"], autohelp=False
)
def list_tell_disabled(conn: Client, db: Session) -> str:
    """- Returns the current list of people who are not able to receive tells"""
    ignores = list(list_disabled(db, conn))
    md = gen_markdown_table(
        ["Connection", "Target", "Setter", "Set At"], ignores
    )
    return web.paste(md, Syntax.MARKDOWN)


@hook.command("tellignore")
def tell_ignore(
    db: Session, conn: Client, nick: str, text: str, notice: EventNotice
) -> None:
    """<mask> - Disallow users matching <mask> from sending you tells"""
    mask = text.split(maxsplit=1)[0].lower()
    if ignore_exists(conn, nick, mask):
        notice(f"You are already ignoring tells from {mask!r}")
        return

    add_ignore(db, conn, nick, mask)
    notice(f"You are now ignoring tells from {mask!r}")


@hook.command("tellunignore")
def tell_unignore(
    db: Session, conn: Client, nick: str, text: str, notice: EventNotice
) -> None:
    """<mask> - Remove a tell ignore"""
    mask = text.split(maxsplit=1)[0].lower()
    if not ignore_exists(conn, nick, mask):
        notice(f"No ignore matching {mask!r} exists.")
        return

    del_ignore(db, conn, nick, mask)
    notice(f"{mask!r} has been unignored")


@hook.command(
    "listtellignores", permissions=["botcontrol", "ignore"], autohelp=False
)
def list_tell_ignores(conn: Client, nick: str) -> str:
    """- Returns the current list of masks who may not send you tells"""
    ignores = list(list_ignores(conn, nick))
    if not ignores:
        return "You are not ignoring tells from any users"

    return f"You are ignoring tell from: {', '.join(map(repr, ignores))}"
