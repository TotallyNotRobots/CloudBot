from __future__ import annotations

import operator
import re
from collections import defaultdict
from re import Match
from typing import TYPE_CHECKING, final

import sqlalchemy
from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from cloudbot import hook
from cloudbot.util import database

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.engine.row import Row
    from sqlalchemy.sql.base import Executable

    from cloudbot.event_functions import EventNotice

karmaplus_re = re.compile(r"^.*\+\+$")
karmaminus_re = re.compile("^.*--$")


@final
class Karma(database.Base):
    __tablename__ = "karma"

    name: Mapped[str] = mapped_column(primary_key=True)
    chan: Mapped[str] = mapped_column(primary_key=True)
    thing: Mapped[str] = mapped_column(primary_key=True)
    score: Mapped[int]


@hook.on_start()
def remove_non_channel_points(db: Session) -> None:
    """Temporary on_start hook to remove non-channel points"""
    db.execute(delete(Karma).where(sqlalchemy.not_(Karma.chan.startswith("#"))))
    db.commit()


def update_score(
    nick: str, chan: str, thing: str, score: int, db: Session
) -> None:
    if nick.casefold() == chan.casefold():
        # This is a PM, don't set points in a PM
        return

    thing = thing.strip()
    clause = and_(
        Karma.name == nick, Karma.chan == chan, Karma.thing == thing.lower()
    )
    query: Executable
    if karma := db.execute(select(Karma.score).where(clause)).fetchone():
        score += karma.score
        query = update(Karma).values(score=score).where(clause)
    else:
        query = insert(Karma).values(
            name=nick, chan=chan, thing=thing.lower(), score=score
        )

    db.execute(query)
    db.commit()


@hook.command("pp", "addpoint")
def addpoint(text: str, nick: str, chan: str, db: Session) -> None:
    """<thing> - adds a point to the <thing>"""
    update_score(nick, chan, text, 1, db)


@hook.regex(karmaplus_re)
def re_addpt(
    match: Match[str], nick: str, chan: str, db: Session, notice: EventNotice
) -> None:
    """no useful help txt"""
    if thing := match.group().split("++")[0]:
        addpoint(thing, nick, chan, db)
    else:
        out = pluspts(nick, chan, db)
        if out:
            notice(out)


@hook.command("mm", "rmpoint")
def rmpoint(text: str, nick: str, chan: str, db: Session) -> None:
    """<thing> - subtracts a point from the <thing>"""
    update_score(nick, chan, text, -1, db)


@hook.command("pluspts", autohelp=False)
def pluspts(nick: str, chan: str, db: Session) -> str:
    """- prints the things you have liked and their scores"""
    output = ""
    clause = and_(Karma.name == nick, Karma.chan == chan, Karma.score >= 0)
    query = (
        select(Karma.thing, Karma.score)
        .where(clause)
        .order_by(Karma.score.desc())
    )

    likes = db.execute(query).fetchall()

    for like in likes:
        output += f"{like[0]} has {like[1]} points "

    return output


@hook.command("minuspts", autohelp=False)
def minuspts(nick: str, chan: str, db: Session) -> str:
    """- prints the things you have disliked and their scores"""
    output = ""
    clause = and_(Karma.name == nick, Karma.chan == chan, Karma.score <= 0)
    query = select(Karma.thing, Karma.score).where(clause).order_by(Karma.score)
    likes = db.execute(query).fetchall()

    for like in likes:
        output += f"{like[0]} has {like[1]} points "

    return output


@hook.regex(karmaminus_re)
def re_rmpt(
    match: Match[str], nick: str, chan: str, db: Session, notice: EventNotice
) -> None:
    """no useful help txt"""
    if thing := match.group().split("--")[0]:
        rmpoint(thing, nick, chan, db)
    else:
        out = minuspts(nick, chan, db)
        if out:
            notice(out)


@hook.command("points")
def points_cmd(text: str, chan: str, db: Session) -> str:
    """<thing> - will print the total points for <thing> in the channel."""
    score = 0
    thing = ""
    if text.endswith(("-global", " global")):
        thing = text[:-7].strip()
        query = select(Karma.score).where(Karma.thing == thing.lower())
    else:
        text = text.strip()
        query = (
            select(Karma.score)
            .where(Karma.thing == text.lower())
            .where(Karma.chan == chan)
        )

    if karma := db.execute(query).fetchall():
        pos = 0
        neg = 0
        for k in karma:
            if k[0] < 0:
                neg += k[0]
            else:
                pos += k[0]

            score += k[0]

        if thing:
            return f"{thing} has a total score of {score} (+{pos}/{neg}) across all channels I know about."

        return f"{text} has a total score of {score} (+{pos}/{neg}) in {chan}."

    return f"I couldn't find {text} in the database."


def parse_lookup(
    text: str, db: Session, chan: str, name: str
) -> tuple[str, Sequence[Row[str, int]]]:
    if text in ("global", "-global"):
        items = db.execute(select(Karma.thing, Karma.score)).fetchall()
        out = f"The {{}} most {name} things in all channels are: "
    else:
        items = db.execute(
            select(Karma.thing, Karma.score).where(Karma.chan == chan)
        ).fetchall()
        out = f"The {{}} most {name} things in {{}} are: "

    return out, items


def do_list(
    text: str, db: Session, chan: str, loved: bool = True
) -> str | None:
    counts: dict[str, int] = defaultdict(int)
    out, items = parse_lookup(text, db, chan, "loved" if loved else "hated")
    if not items:
        return None

    for item in items:
        thing = item[0]
        score = item[1]
        counts[thing] += score

    scores = counts.items()
    sorts = sorted(scores, key=operator.itemgetter(1), reverse=loved)[:10]
    return out.format(len(sorts), chan) + " \u2022 ".join(
        f"{thing[0]} with {thing[1]} points" for thing in sorts
    )


@hook.command("topten", "pointstop", "loved", autohelp=False)
def pointstop(text: str, chan: str, db: Session) -> str | None:
    """- prints the top 10 things with the highest points in the channel. To see the top 10 items in all of the
    channels the bot sits in use .topten global."""
    return do_list(text, db, chan)


@hook.command("bottomten", "pointsbottom", "hated", autohelp=False)
def pointsbottom(text: str, chan: str, db: Session) -> str | None:
    """- prints the top 10 things with the lowest points in the channel. To see the bottom 10 items in all of the
    channels the bot sits in use .bottomten global."""
    return do_list(text, db, chan, False)
