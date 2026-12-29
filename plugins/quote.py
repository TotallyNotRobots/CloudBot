from __future__ import annotations

import datetime as dt
import random
import re
from typing import TYPE_CHECKING, final

from sqlalchemy import func, insert, not_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from cloudbot import hook
from cloudbot.util import database

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.event import CommandEvent


@final
class Quote(database.Base):
    __tablename__ = "new_quote"

    chan: Mapped[str] = mapped_column(primary_key=True)
    nick: Mapped[str] = mapped_column(primary_key=True)
    add_nick: Mapped[str]
    msg: Mapped[str] = mapped_column(primary_key=True)
    time: Mapped[dt.datetime]
    deleted: Mapped[bool] = mapped_column(default=False)


def format_quote(q: Quote, num: int, n_quotes: int) -> str:
    """Returns a formatted string of a quote"""
    return f"[{num}/{n_quotes}] <{q.nick[:1]}\u200b{q.nick[1:]}> {q.msg}"


def add_quote(
    db: Session, chan: str, target: str, sender: str, message: str
) -> str:
    """Adds a quote to a nick, returns message string"""
    try:
        query = insert(Quote).values(
            chan=chan.lower(),
            nick=target.lower(),
            add_nick=sender.lower(),
            msg=message,
            time=dt.datetime.now(),
        )
        db.execute(query)
        db.commit()
    except IntegrityError:
        db.rollback()
        return "Message already stored, doing nothing."

    return "Quote added."


def get_quote_num(num: str | int | None, count: int, name: str) -> int:
    """Returns the quote number to fetch from the DB"""
    if num:  # Make sure num is a number if it isn't false
        num = int(num)

    if count == 0:  # Error on no quotes
        raise Exception(f"No quotes found for {name}.")

    if num and num < 0:  # Count back if possible
        num = count + num + 1 if num + count > -1 else count + 1

    if num and num > count:  # If there are not enough quotes, raise an error
        raise Exception(
            f"I only have {count} quote{('s', '')[count == 1]} for {name}."
        )

    if num and num == 0:  # If the number is zero, set it to one
        num = 1

    if not num:  # If a number is not given, select a random one
        num = random.randint(1, count)

    return num


def get_quote_by_nick(db: Session, nick: str, num: str | int | None) -> str:
    """Returns a formatted quote from a nick, random or selected by number"""

    count_query = (
        select(func.count(Quote.msg))
        .where(not_(Quote.deleted))
        .where(Quote.nick == nick.lower())
    )
    count = db.execute(count_query).fetchall()[0][0]

    try:
        num = get_quote_num(num, count, nick)
    except Exception as error_message:
        return str(error_message)

    query = (
        select(Quote)
        .where(not_(Quote.deleted))
        .where(Quote.nick == nick.lower())
        .order_by(Quote.time)
        .limit(1)
        .offset(num - 1)
    )
    data = db.scalars(query).one()
    return format_quote(data, num, count)


def get_quote_by_nick_chan(
    db: Session, chan: str, nick: str, num: str | int | None
) -> str:
    """Returns a formatted quote from a nick in a channel, random or selected by number"""
    count_query = (
        select(func.count(Quote.msg))
        .where(not_(Quote.deleted))
        .where(Quote.chan == chan.lower())
        .where(Quote.nick == nick.lower())
    )
    count = db.execute(count_query).fetchall()[0][0]

    try:
        num = get_quote_num(num, count, nick)
    except Exception as error_message:
        return str(error_message)

    query = (
        select(Quote)
        .where(not_(Quote.deleted))
        .where(Quote.chan == chan.lower())
        .where(Quote.nick == nick.lower())
        .order_by(Quote.time)
        .limit(1)
        .offset(num - 1)
    )
    data = db.scalars(query).one()
    return format_quote(data, num, count)


def get_quote_by_chan(db: Session, chan: str, num: str | int | None) -> str:
    """Returns a formatted quote from a channel, random or selected by number"""
    count_query = (
        select(func.count(Quote.msg))
        .where(not_(Quote.deleted))
        .where(Quote.chan == chan.lower())
    )
    count = db.execute(count_query).fetchall()[0][0]

    try:
        num = get_quote_num(num, count, chan)
    except Exception as error_message:
        return str(error_message)

    query = (
        select(Quote)
        .where(not_(Quote.deleted))
        .where(Quote.chan == chan.lower())
        .order_by(Quote.time)
        .limit(1)
        .offset(num - 1)
    )
    data = db.scalars(query).one()
    return format_quote(data, num, count)


@hook.command("q", "quote")
def quote(
    text: str, nick: str, chan: str, db: Session, event: CommandEvent
) -> str | None:
    """[#chan] [nick] [#n] OR add <nick> <message> - gets the [#n]th quote by <nick> (defaulting to random)
    OR adds <message> as a quote for <nick> in the caller's channel"""
    add = re.match(r"add[^\w@]+(\S+?)>?\s+(.*)", text, re.I)
    retrieve = re.match(r"(\S+)(?:\s+#?(-?\d+))?$", text)
    retrieve_chan = re.match(r"(#\S+)\s+(\S+)(?:\s+#?(-?\d+))?$", text)

    if add:
        quoted_nick: str = add.group(1)
        msg: str = add.group(2)
        event.notice(add_quote(db, chan, quoted_nick, nick, msg))
        return None

    if retrieve:
        selected: str = retrieve.group(1)
        num: str | None = retrieve.group(2)
        if selected.startswith("#"):
            return get_quote_by_chan(db, selected, num)

        return get_quote_by_nick(db, selected, num)

    if retrieve_chan:
        chan: str = retrieve_chan.group(1)
        nick: str = retrieve_chan.group(2)
        num: str | None = retrieve_chan.group(3)
        return get_quote_by_nick_chan(db, chan, nick, num)

    event.notice_doc()
    return None
