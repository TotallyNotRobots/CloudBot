from __future__ import annotations

import operator
import re
from collections import defaultdict
from typing import TYPE_CHECKING

import sqlalchemy
from sqlalchemy import (
    Column,
    Integer,
    PrimaryKeyConstraint,
    String,
    Table,
    and_,
    delete,
    insert,
    select,
    update,
)

from cloudbot import hook
from cloudbot.util import database

if TYPE_CHECKING:
    from sqlalchemy.sql.base import Executable

    from cloudbot.event_functions import EventNotice

karmaplus_re = re.compile(r"^.*\+\+$")
karmaminus_re = re.compile("^.*--$")

karma_table = Table(
    "karma",
    database.metadata,
    Column("name", String),
    Column("chan", String),
    Column("thing", String),
    Column("score", Integer),
    PrimaryKeyConstraint("name", "chan", "thing"),
)


@hook.on_start()
def remove_non_channel_points(db) -> None:
    """Temporary on_start hook to remove non-channel points"""
    db.execute(
        delete(karma_table).where(
            sqlalchemy.not_(karma_table.c.chan.startswith("#"))
        )
    )
    db.commit()


def update_score(nick, chan, thing, score, db) -> None:
    if nick.casefold() == chan.casefold():
        # This is a PM, don't set points in a PM
        return

    thing = thing.strip()
    clause = and_(
        karma_table.c.name == nick,
        karma_table.c.chan == chan,
        karma_table.c.thing == thing.lower(),
    )
    query: Executable
    if karma := db.execute(
        select(karma_table.c.score).where(clause)
    ).fetchone():
        score += karma.score
        query = update(karma_table).values(score=score).where(clause)
    else:
        query = insert(karma_table).values(
            name=nick, chan=chan, thing=thing.lower(), score=score
        )

    db.execute(query)
    db.commit()


@hook.command("pp", "addpoint")
def addpoint(text: str, nick, chan, db) -> None:
    """<thing> - adds a point to the <thing>"""
    update_score(nick, chan, text, 1, db)


@hook.regex(karmaplus_re)
def re_addpt(match, nick, chan, db, notice: EventNotice) -> None:
    """no useful help txt"""
    if thing := match.group().split("++")[0]:
        addpoint(thing, nick, chan, db)
    else:
        out = pluspts(nick, chan, db)
        if out:
            notice(out)


@hook.command("mm", "rmpoint")
def rmpoint(text: str, nick, chan, db) -> None:
    """<thing> - subtracts a point from the <thing>"""
    update_score(nick, chan, text, -1, db)


@hook.command("pluspts", autohelp=False)
def pluspts(nick, chan, db) -> str:
    """- prints the things you have liked and their scores"""
    output = ""
    clause = and_(
        karma_table.c.name == nick,
        karma_table.c.chan == chan,
        karma_table.c.score >= 0,
    )
    query = (
        select(karma_table.c.thing, karma_table.c.score)
        .where(clause)
        .order_by(karma_table.c.score.desc())
    )

    likes = db.execute(query).fetchall()

    for like in likes:
        output += f"{like[0]} has {like[1]} points "

    return output


@hook.command("minuspts", autohelp=False)
def minuspts(nick, chan, db) -> str:
    """- prints the things you have disliked and their scores"""
    output = ""
    clause = and_(
        karma_table.c.name == nick,
        karma_table.c.chan == chan,
        karma_table.c.score <= 0,
    )
    query = (
        select(karma_table.c.thing, karma_table.c.score)
        .where(clause)
        .order_by(karma_table.c.score)
    )
    likes = db.execute(query).fetchall()

    for like in likes:
        output += f"{like[0]} has {like[1]} points "

    return output


@hook.regex(karmaminus_re)
def re_rmpt(match, nick, chan, db, notice: EventNotice) -> None:
    """no useful help txt"""
    if thing := match.group().split("--")[0]:
        rmpoint(thing, nick, chan, db)
    else:
        out = minuspts(nick, chan, db)
        if out:
            notice(out)


@hook.command("points")
def points_cmd(text: str, chan, db) -> str:
    """<thing> - will print the total points for <thing> in the channel."""
    score = 0
    thing = ""
    if text.endswith(("-global", " global")):
        thing = text[:-7].strip()
        query = select(karma_table.c.score).where(
            karma_table.c.thing == thing.lower()
        )
    else:
        text = text.strip()
        query = (
            select(karma_table.c.score)
            .where(karma_table.c.thing == text.lower())
            .where(karma_table.c.chan == chan)
        )

    if karma := db.execute(query).fetchall():
        pos = 0
        neg = 0
        for k in karma:
            if int(k[0]) < 0:
                neg += int(k[0])
            else:
                pos += int(k[0])

            score += int(k[0])

        if thing:
            return f"{thing} has a total score of {score} (+{pos}/{neg}) across all channels I know about."

        return f"{text} has a total score of {score} (+{pos}/{neg}) in {chan}."

    return f"I couldn't find {text} in the database."


def parse_lookup(text: str, db, chan, name):
    if text in ("global", "-global"):
        items = db.execute(
            select(karma_table.c.thing, karma_table.c.score)
        ).fetchall()
        out = f"The {{}} most {name} things in all channels are: "
    else:
        items = db.execute(
            select(karma_table.c.thing, karma_table.c.score).where(
                karma_table.c.chan == chan
            )
        ).fetchall()
        out = f"The {{}} most {name} things in {{}} are: "

    return out, items


def do_list(text: str, db, chan, loved=True):
    counts: dict[str, int] = defaultdict(int)
    out, items = parse_lookup(text, db, chan, "loved" if loved else "hated")
    if not items:
        return None

    for item in items:
        thing = item[0]
        score = int(item[1])
        counts[thing] += score

    scores = counts.items()
    sorts = sorted(scores, key=operator.itemgetter(1), reverse=loved)[:10]
    return out.format(len(sorts), chan) + " \u2022 ".join(
        f"{thing[0]} with {thing[1]} points" for thing in sorts
    )


@hook.command("topten", "pointstop", "loved", autohelp=False)
def pointstop(text: str, chan, db) -> str | None:
    """- prints the top 10 things with the highest points in the channel. To see the top 10 items in all of the
    channels the bot sits in use .topten global."""
    return do_list(text, db, chan)


@hook.command("bottomten", "pointsbottom", "hated", autohelp=False)
def pointsbottom(text: str, chan, db) -> str | None:
    """- prints the top 10 things with the lowest points in the channel. To see the bottom 10 items in all of the
    channels the bot sits in use .bottomten global."""
    return do_list(text, db, chan, False)
