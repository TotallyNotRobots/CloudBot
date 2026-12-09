from __future__ import annotations

import datetime as dt
import random
import re
from collections import defaultdict
from typing import TYPE_CHECKING

from sqlalchemy import (
    Column,
    PrimaryKeyConstraint,
    String,
    Table,
    delete,
    insert,
    select,
    update,
)

from cloudbot import hook
from cloudbot.util import database

if TYPE_CHECKING:
    from cloudbot.bot import CloudBot
    from cloudbot.client import Client
    from cloudbot.event_functions import EventMessage, EventReply

table = Table(
    "herald",
    database.metadata,
    Column("name", String),
    Column("chan", String),
    Column("quote", String),
    PrimaryKeyConstraint("name", "chan"),
)


class ChannelData:
    def __init__(
        self,
        chan_interval=dt.timedelta(seconds=10),
        user_interval=dt.timedelta(minutes=5),
    ) -> None:
        self.user_interval = user_interval
        self.chan_interval = chan_interval
        self.next_send = dt.datetime.min
        self.user_times: dict[str, dt.datetime] = defaultdict(
            lambda: dt.datetime.min
        )

    def can_send(self, nick: str, join_time: dt.datetime) -> bool:
        if join_time < self.next_send:
            return False

        nick_lower = nick.lower()
        if join_time < self.user_times[nick_lower]:
            return False

        self.user_times[nick_lower] = join_time + self.user_interval
        self.next_send = join_time + self.chan_interval
        return True


user_join: dict[str, dict[str, ChannelData]] = defaultdict(
    lambda: defaultdict(ChannelData)
)
herald_cache: dict[str, dict[str, str]] = defaultdict(dict)


@hook.on_start()
def load_cache(db) -> None:
    new_cache = herald_cache.copy()
    new_cache.clear()
    for row in db.execute(select(table)):
        new_cache[row.chan][row.name] = row.quote

    herald_cache.clear()
    herald_cache.update(new_cache)


@hook.command()
def herald(text: str, nick, chan, db, reply: EventReply) -> str | None:
    """{<message>|show|delete|remove} - adds a greeting for your nick that will be announced every time you join the
    channel. Using .herald show will show your current herald and .herald delete will remove your greeting.
    """
    if text.lower() == "show":
        greeting = herald_cache[chan.casefold()].get(nick.casefold())
        if greeting is None:
            return "you don't have a herald set try .herald <message> to set your greeting."

        return greeting

    if text.lower() in ["delete", "remove"]:
        greeting = herald_cache[chan.casefold()].get(nick.casefold())
        if greeting is None:
            return "no herald set, unable to delete."

        query = (
            delete(table)
            .where(table.c.name == nick.lower())
            .where(table.c.chan == chan.lower())
        )
        db.execute(query)
        db.commit()

        reply(f"greeting '{greeting}' for {nick} has been removed")

        load_cache(db)
        return None

    res = db.execute(
        update(table)
        .where(table.c.name == nick.lower())
        .where(table.c.chan == chan.lower())
        .values(quote=text)
    )
    if res.rowcount == 0:
        db.execute(
            insert(table).values(
                name=nick.lower(), chan=chan.lower(), quote=text
            )
        )

    db.commit()
    reply("greeting successfully added")

    load_cache(db)

    return None


@hook.command(
    permissions=["botcontrol", "snoonetstaff", "deleteherald", "chanop"]
)
def deleteherald(text: str, chan, db, reply: EventReply) -> None:
    """<nickname> - Delete [nickname]'s herald."""

    nick = text.strip()

    res = db.execute(
        delete(table)
        .where(table.c.name == nick.lower())
        .where(table.c.chan == chan.lower())
    )

    db.commit()

    if res.rowcount > 0:
        reply(f"greeting for {text.lower()} has been removed")
    else:
        reply(f"{text.lower()} does not have a herald")

    load_cache(db)


def should_send(conn: str, chan, nick, join_time) -> bool:
    chan_data = user_join[conn.lower()][chan.lower()]
    return chan_data.can_send(nick, join_time)


@hook.irc_raw("JOIN", singlethread=True)
def welcome(
    nick: str, message: EventMessage, bot: CloudBot, chan: str, conn: Client
) -> None:
    decoy = re.compile(
        "[\xd2o\u25cbO0\xf6\xf8\xf3\u022f\xf4\u0151\u014f\u1d0f\u014d\u03bf][<>\uff1c]"
    )
    colors_re = re.compile(r"\x02|\x03(?:\d{1,2}(?:,\d{1,2})?)?", re.UNICODE)
    bino_re = re.compile("b+i+n+o+", re.IGNORECASE)
    offensive_re = re.compile("\u5350")

    grab = bot.plugin_manager.find_plugin("grab")

    greet = herald_cache[chan.casefold()].get(nick.casefold())
    if not greet:
        return

    if not should_send(conn.name, chan, nick, dt.datetime.now()):
        return

    stripped = greet.translate(
        dict.fromkeys(map(ord, ["\u200b", " ", "\u202f", "\x02"]))
    )
    stripped = colors_re.sub("", stripped)
    greet = re.sub(bino_re, "flenny", greet)
    greet = re.sub(offensive_re, " freespeech oppression ", greet)

    words = greet.lower().split()
    cmd = words.pop(0)
    if cmd == ".grabrandom":
        text = ""
        if words:
            text = random.choice(words)

        if grab is not None:
            out = grab.code.grabrandom(text, chan, message)
        else:
            out = f"grab.py not loaded, original herald: {greet}"

        if out:
            message(out, chan)
    elif decoy.search(stripped):
        message(f"DECOY DUCK --> {greet}", chan)
    else:
        message(f"\u200b {greet}", chan)
