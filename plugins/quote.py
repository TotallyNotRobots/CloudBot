from __future__ import annotations

import random
import re
import time
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Column,
    PrimaryKeyConstraint,
    String,
    Table,
    func,
    insert,
    not_,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.types import REAL

from cloudbot import hook
from cloudbot.util import database

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.event import CommandEvent

qtable = Table(
    "new_quote",
    database.metadata,
    Column("chan", String),
    Column("nick", String),
    Column("add_nick", String),
    Column("msg", String),
    Column("time", REAL),
    Column("deleted", Boolean, default=False),
    PrimaryKeyConstraint("chan", "nick", "msg"),
)


def format_quote(q, num, n_quotes) -> str:
    """Returns a formatted string of a quote"""
    _, nick, msg = q
    return f"[{num}/{n_quotes}] <{nick[:1]}\u200b{nick[1:]}> {msg}"


def add_quote(db: Session, chan, target, sender, message: str) -> str:
    """Adds a quote to a nick, returns message string"""
    try:
        query = insert(qtable).values(
            chan=chan,
            nick=target.lower(),
            add_nick=sender.lower(),
            msg=message,
            time=time.time(),
        )
        db.execute(query)
        db.commit()
    except IntegrityError:
        return "Message already stored, doing nothing."

    return "Quote added."


def get_quote_num(num, count, name):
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


def get_quote_by_nick(db: Session, nick, num=False) -> str:
    """Returns a formatted quote from a nick, random or selected by number"""

    count_query = (
        select(func.count(qtable.c.msg))
        .where(not_(qtable.c.deleted))
        .where(qtable.c.nick == nick.lower())
    )
    count = db.execute(count_query).fetchall()[0][0]

    try:
        num = get_quote_num(num, count, nick)
    except Exception as error_message:
        return str(error_message)

    query = (
        select(qtable.c.time, qtable.c.nick, qtable.c.msg)
        .where(not_(qtable.c.deleted))
        .where(qtable.c.nick == nick.lower())
        .order_by(qtable.c.time)
        .limit(1)
        .offset(num - 1)
    )
    data = db.execute(query).fetchall()[0]
    return format_quote(data, num, count)


def get_quote_by_nick_chan(db: Session, chan, nick, num=False) -> str:
    """Returns a formatted quote from a nick in a channel, random or selected by number"""
    count_query = (
        select(func.count(qtable.c.msg))
        .where(not_(qtable.c.deleted))
        .where(qtable.c.chan == chan)
        .where(qtable.c.nick == nick.lower())
    )
    count = db.execute(count_query).fetchall()[0][0]

    try:
        num = get_quote_num(num, count, nick)
    except Exception as error_message:
        return str(error_message)

    query = (
        select(qtable.c.time, qtable.c.nick, qtable.c.msg)
        .where(not_(qtable.c.deleted))
        .where(qtable.c.chan == chan)
        .where(qtable.c.nick == nick.lower())
        .order_by(qtable.c.time)
        .limit(1)
        .offset(num - 1)
    )
    data = db.execute(query).fetchall()[0]
    return format_quote(data, num, count)


def get_quote_by_chan(db: Session, chan, num=False) -> str:
    """Returns a formatted quote from a channel, random or selected by number"""
    count_query = (
        select(func.count(qtable.c.msg))
        .where(not_(qtable.c.deleted))
        .where(qtable.c.chan == chan)
    )
    count = db.execute(count_query).fetchall()[0][0]

    try:
        num = get_quote_num(num, count, chan)
    except Exception as error_message:
        return str(error_message)

    query = (
        select(qtable.c.time, qtable.c.nick, qtable.c.msg)
        .where(not_(qtable.c.deleted))
        .where(qtable.c.chan == chan)
        .order_by(qtable.c.time)
        .limit(1)
        .offset(num - 1)
    )
    data = db.execute(query).fetchall()[0]
    return format_quote(data, num, count)


@hook.command("q", "quote")
def quote(
    text: str, nick, chan, db: Session, event: CommandEvent
) -> str | None:
    """[#chan] [nick] [#n] OR add <nick> <message> - gets the [#n]th quote by <nick> (defaulting to random)
    OR adds <message> as a quote for <nick> in the caller's channel"""
    add = re.match(r"add[^\w@]+(\S+?)>?\s+(.*)", text, re.I)
    retrieve = re.match(r"(\S+)(?:\s+#?(-?\d+))?$", text)
    retrieve_chan = re.match(r"(#\S+)\s+(\S+)(?:\s+#?(-?\d+))?$", text)

    if add:
        quoted_nick, msg = add.groups()
        event.notice(add_quote(db, chan, quoted_nick, nick, msg))
        return None

    if retrieve:
        selected, num = retrieve.groups()
        if selected.startswith("#"):
            return get_quote_by_chan(db, selected, num)

        return get_quote_by_nick(db, selected, num)

    if retrieve_chan:
        chan, nick, num = retrieve_chan.groups()
        return get_quote_by_nick_chan(db, chan, nick, num)

    event.notice_doc()
    return None
