from __future__ import annotations

import re
import string
from collections import defaultdict
from re import Match
from typing import TYPE_CHECKING, final

from sqlalchemy import and_, delete, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from cloudbot import hook
from cloudbot.util import colors, database, web
from cloudbot.util.formatting import gen_markdown_table, get_text_list
from cloudbot.util.web import NoPasteException, Syntax

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.event import CommandEvent
    from cloudbot.event_functions import EventAction, EventMessage, EventNotice

# below is the default factoid in every channel you can modify it however you like
default_dict = {"commands": "https://snoonet.org/gonzobot"}
factoid_cache: dict[str, dict[str, str]] = defaultdict(default_dict.copy)

FACTOID_CHAR = "?"  # TODO: config


@final
class Factoid(database.Base):
    __tablename__ = "factoids"

    word: Mapped[str] = mapped_column(primary_key=True)
    data: Mapped[str | None]
    nick: Mapped[str | None]
    chan: Mapped[str] = mapped_column(primary_key=True)


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache = factoid_cache.copy()
    new_cache.clear()
    for row in db.scalars(select(Factoid)):
        # assign variables
        chan = row.chan
        word = row.word
        data = row.data
        if data:
            new_cache[chan][word] = data

    factoid_cache.clear()
    factoid_cache.update(new_cache)


def add_factoid(
    db: Session, word: str, chan: str, data: str, nick: str
) -> None:
    if word in factoid_cache[chan]:
        # if we have a set value, update
        db.execute(
            update(Factoid)
            .values(data=data, nick=nick, chan=chan)
            .where(Factoid.chan == chan)
            .where(Factoid.word == word)
        )
        db.commit()
    else:
        # otherwise, insert
        db.add(Factoid(word=word, data=data, nick=nick, chan=chan))
        db.commit()

    load_cache(db)


def del_factoid(db: Session, chan: str, word: list[str] | None = None) -> None:
    clause = Factoid.chan == chan

    if word is not None:
        clause = and_(clause, Factoid.word.in_(word))

    db.execute(delete(Factoid).where(clause))
    db.commit()
    load_cache(db)


@hook.command("r", "remember", permissions=["op", "chanop"])
def remember(
    text: str,
    nick: str,
    db: Session,
    chan: str,
    notice: EventNotice,
    event: CommandEvent,
) -> None:
    """<word> [+]<data> - remembers <data> with <word> - add + to <data> to append. If the input starts with <act> the
    message will be sent as an action. If <user> in in the message it will be replaced by input arguments when command
    is called."""
    try:
        word, data = text.split(None, 1)
    except ValueError:
        event.notice_doc()
        return

    word = word.lower()
    try:
        old_data = factoid_cache[chan][word]
    except LookupError:
        old_data = None

    if data.startswith("+") and old_data:
        # remove + symbol
        new_data = data[1:]
        # append new_data to the old_data
        puncts = f"{string.punctuation} "
        if len(new_data) > 1 and new_data[1] in puncts:
            data = old_data + new_data
        else:
            data = f"{old_data} {new_data}"

        notice(f"Appending \x02{new_data}\x02 to \x02{old_data}\x02")
    else:
        notice(
            f"Remembering \x02{data}\x02 for \x02{word}\x02. Type {FACTOID_CHAR}{word} to see it."
        )
        if old_data:
            notice(f"Previous data was \x02{old_data}\x02")

    add_factoid(db, word, chan, data, nick)


def paste_facts(facts: dict[str, str], raise_on_no_paste: bool = False) -> str:
    headers = ("Command", "Output")
    data = [(FACTOID_CHAR + fact[0], fact[1]) for fact in sorted(facts.items())]
    tbl = gen_markdown_table(headers, data)
    return web.paste(tbl, Syntax.MARKDOWN, raise_on_no_paste=raise_on_no_paste)


def remove_fact(
    chan: str, names: list[str], db: Session, notice: EventNotice
) -> None:
    found: dict[str, str] = {}
    missing: list[str] = []
    for name in names:
        data = factoid_cache[chan].get(name.lower())
        if data:
            found[name] = data
        else:
            missing.append(name)

    if missing:
        notice(
            f"Unknown factoids: {get_text_list([repr(s) for s in missing], 'and')}"
        )

    if found:
        try:
            notice(f"Removed Data: {paste_facts(found, True)}")
        except NoPasteException:
            notice("Unable to paste removed data, not removing facts")
            return

        del_factoid(db, chan, list(found.keys()))


@hook.command("f", "forget", permissions=["op", "chanop"])
def forget(text: str, chan: str, db: Session, notice: EventNotice) -> None:
    """<word>... - Remove factoids with the specified names"""
    remove_fact(chan, text.split(), db, notice)


@hook.command(
    "forgetall", "clearfacts", autohelp=False, permissions=["op", "chanop"]
)
def forget_all(chan: str, db: Session) -> str:
    """- Remove all factoids in the current channel"""
    del_factoid(db, chan)
    return "Facts cleared."


@hook.command()
def info(text: str, chan: str, notice: EventNotice) -> None:
    """<factoid> - shows the source of a factoid"""

    text = text.strip().lower()

    if text in factoid_cache[chan]:
        notice(factoid_cache[chan][text])
    else:
        notice("Unknown Factoid.")


factoid_re = re.compile(rf"^{re.escape(FACTOID_CHAR)} ?(.+)", re.I)


@hook.regex(factoid_re)
def factoid(
    content: str,
    match: Match[str],
    chan: str,
    message: EventMessage,
    action: EventAction,
) -> None:
    """<word> - shows what data is associated with <word>"""
    arg1 = ""
    if len(content.split()) >= 2:
        arg1 = content.split()[1]
    # split up the input
    split = match.group(1).strip().split(" ")
    factoid_id = split[0].lower()

    if factoid_id in factoid_cache[chan]:
        data = factoid_cache[chan][factoid_id]
        result = data

        # factoid post-processors
        result = colors.parse(result)
        if arg1:
            result = result.replace("<user>", arg1)

        if result.startswith("<act>"):
            result = result[5:].strip()
            action(result)
        else:
            message(result)


@hook.command("listfacts", autohelp=False)
def listfactoids(notice: EventNotice, chan: str) -> None:
    """- lists all available factoids"""
    reply_text: list[str] = []
    reply_text_length = 0
    for word in sorted(factoid_cache[chan].keys()):
        text = FACTOID_CHAR + word
        added_length = len(text) + 2
        if reply_text_length + added_length > 400:
            notice(", ".join(reply_text))
            reply_text = []
            reply_text_length = 0

        reply_text.append(text)
        reply_text_length += added_length

    notice(", ".join(reply_text))


@hook.command("listdetailedfacts", autohelp=False)
def listdetailedfactoids(chan: str) -> str:
    """- lists all available factoids with their respective data"""
    return paste_facts(factoid_cache[chan])
