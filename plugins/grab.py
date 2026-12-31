from __future__ import annotations

import datetime as dt
import logging
import random
from collections import defaultdict
from threading import RLock
from typing import TYPE_CHECKING, final

from sqlalchemy import insert, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, mapped_column

from cloudbot import hook
from cloudbot.util import database
from cloudbot.util.pager import CommandPager, paginated_list

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.client import Client
    from cloudbot.event_functions import EventMessage

search_pages: dict[str, dict[str, CommandPager]] = defaultdict(dict)


@final
class Grab(database.Base):
    __tablename__ = "grab"

    name: Mapped[str] = mapped_column(primary_key=True)
    time: Mapped[dt.datetime]
    quote: Mapped[str] = mapped_column(primary_key=True)
    chan: Mapped[str] = mapped_column(primary_key=True)


grab_cache: dict[str, dict[str, list[str]]] = {}
grab_locks: dict[str, dict[str, RLock]] = defaultdict(dict)
grab_locks_lock = RLock()
cache_lock = RLock()

logger = logging.getLogger("cloudbot")


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache = grab_cache.copy()
    new_cache.clear()
    for row in db.scalars(select(Grab).order_by(Grab.time)):
        name = row.name.casefold()
        chan = row.chan.casefold()
        new_cache.setdefault(chan, {}).setdefault(name, []).append(row.quote)

    with cache_lock:
        grab_cache.clear()
        grab_cache.update(new_cache)


@hook.command("moregrab", autohelp=False)
def moregrab(text: str, chan: str, conn: Client) -> str | list[str]:
    """[page] - if a grab search has lots of results the results are pagintated. If the most recent search is paginated
    the pages are stored for retrieval. If no argument is given the next page will be returned else a page number can
    be specified."""
    pages = search_pages[conn.name.casefold()].get(chan.casefold())
    if not pages:
        return "There are no grabsearch pages to show."

    return pages.handle_lookup(text)


def check_grabs(name: str, quote: str, chan: str) -> bool:
    try:
        if quote in grab_cache[chan.casefold()][name.casefold()]:
            return True

        return False
    except KeyError:
        return False


def grab_add(nick: str, time: float, msg: str, chan: str, db: Session) -> None:
    # Adds a quote to the grab table
    db.execute(
        insert(Grab).values(
            name=nick.casefold(),
            time=dt.datetime.fromtimestamp(time),
            quote=msg,
            chan=chan.casefold(),
        )
    )
    db.commit()
    load_cache(db)


def get_latest_line(
    conn: Client, chan: str, nick: str
) -> tuple[str, float, str] | None:
    history = conn.history[chan]
    for name, timestamp, msg in reversed(history):
        if nick.casefold() == name.casefold():
            return name, timestamp, msg

    return None


@hook.command()
def grab(text: str, nick: str, chan: str, db: Session, conn: Client) -> str:
    """<nick> - grabs the last message from the specified nick and adds it to the quote database"""
    if text.casefold() == nick.casefold():
        return "Didn't your mother teach you not to grab yourself?"

    with grab_locks_lock:
        grab_lock = grab_locks[conn.name.casefold()].setdefault(
            chan.casefold(), RLock()
        )

    with grab_lock:
        latest = get_latest_line(conn, chan, text)
        if latest is None or not latest[2]:
            return f"I couldn't find anything from {text} in recent history."

        name, timestamp, msg = latest
        if check_grabs(text, msg, chan):
            return f"I already have that quote from {text} in the database"

        try:
            grab_add(name, timestamp, msg, chan, db)
        except SQLAlchemyError:
            db.rollback()
            logger.exception(
                "Error occurred when grabbing %s in %s", name, chan
            )
            return "Error occurred."

        if check_grabs(name, msg, chan):
            return "the operation succeeded."

        return "the operation failed"


def format_grab(name: str, quote: str) -> str:
    # add nonbreaking space to nicks to avoid highlighting people with printed grabs
    name = f"{name[0]}\u200b{name[1:]}"
    if quote.startswith("\x01ACTION") or quote.startswith("*"):
        quote = quote.replace("\x01ACTION", "").replace("\x01", "")
        return f"* {name}{quote}"

    return f"<{name}> {quote}"


@hook.command("lastgrab", "lgrab")
def lastgrab(text: str, chan: str, message: EventMessage) -> str | None:
    """<nick> - prints the last grabbed quote from <nick>."""
    try:
        with cache_lock:
            lgrab = grab_cache[chan.casefold()][text.casefold()][-1]
    except (KeyError, IndexError):
        return f"{text} has never been grabbed."

    if lgrab:
        message(format_grab(text, lgrab), chan)

    return None


@hook.command("grabrandom", "grabr", autohelp=False)
def grabrandom(text: str, chan: str, message: EventMessage) -> str | None:
    """[nick] - grabs a random quote from the grab database"""
    with cache_lock:
        try:
            chan_grabs = grab_cache[chan.casefold()]
        except KeyError:
            return f"I couldn't find any grabs in {chan}."

        matching_quotes: list[tuple[str, str]] = []

        if text:
            for nick in text.split():
                try:
                    quotes = chan_grabs[nick.casefold()]
                except LookupError:
                    pass
                else:
                    matching_quotes.extend((nick, quote) for quote in quotes)
        else:
            matching_quotes.extend(
                (name, quote)
                for name, quotes in chan_grabs.items()
                for quote in quotes
            )

    if not matching_quotes:
        return f"I couldn't find any grabs in {chan}."

    name, quote_text = random.choice(matching_quotes)

    message(format_grab(name, quote_text))
    return None


@hook.command("grabsearch", "grabs", autohelp=False)
def grabsearch(text: str, chan: str, conn: Client) -> list[str] | str:
    """[text] - matches "text" against nicks or grab strings in the database"""
    result: list[tuple[str, str]] = []
    lower_text = text.lower()
    search_name = text.casefold()
    with cache_lock:
        try:
            chan_grabs = grab_cache[chan.casefold()]
        except LookupError:
            return f"I couldn't find any grabs in {chan}."

        try:
            quotes = chan_grabs[search_name]
        except KeyError:
            pass
        else:
            result.extend((text, quote) for quote in quotes)

        for name, quotes in chan_grabs.items():
            if name != search_name:
                result.extend(
                    (name, quote)
                    for quote in quotes
                    if lower_text in quote.lower()
                )

    if not result:
        return f"I couldn't find any matches for {text}."

    grabs: list[str] = []
    for name, quote in result:
        if name == search_name:
            name = text

        grabs.append(format_grab(name, quote))

    pager = paginated_list(grabs, pager_cls=CommandPager)
    search_pages[conn.name.casefold()][chan.casefold()] = pager
    page = pager.next()
    if page is None:
        return "No results"

    if len(pager) > 1:
        page[-1] += " .moregrab"

    return page
