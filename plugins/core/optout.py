"""
Bot wide hook opt-out for channels
"""

from __future__ import annotations

from collections import defaultdict
from functools import total_ordering
from threading import RLock
from typing import TYPE_CHECKING, final

from irclib.util.compare import match_mask
from sqlalchemy import and_, delete
from sqlalchemy.orm import Mapped, mapped_column

from cloudbot import hook
from cloudbot.event import Event
from cloudbot.hook import HookType, Priority
from cloudbot.util import database, web
from cloudbot.util.formatting import gen_markdown_table
from cloudbot.util.mapping import DefaultKeyFoldDict
from cloudbot.util.text import parse_bool
from cloudbot.util.web import Syntax

if TYPE_CHECKING:
    from collections.abc import MutableMapping

    from sqlalchemy.orm import Session

    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.event import CommandEvent, Event
    from cloudbot.event_functions import EventAsyncCall


optout_cache: MutableMapping[str, list[OptOut]] = DefaultKeyFoldDict(list)

cache_lock = RLock()


@total_ordering
@final
class OptOut(database.Base):
    __tablename__ = "optout"

    network: Mapped[str] = mapped_column(primary_key=True)
    chan: Mapped[str] = mapped_column(primary_key=True)
    hook: Mapped[str] = mapped_column(primary_key=True)
    allow: Mapped[bool | None] = mapped_column(default=False)

    def __lt__(self, other):
        if isinstance(other, OptOut):
            return (self.chan.rstrip("*"), self.hook.rstrip("*")) < (
                other.chan.rstrip("*"),
                other.hook.rstrip("*"),
            )

        return NotImplemented

    def __eq__(self, other):
        if isinstance(other, OptOut):
            return self.chan == other.chan and self.hook == other.hook

        return NotImplemented

    def match(self, channel, hook_name):
        return self.match_chan(channel) and match_mask(
            hook_name.casefold(), self.hook
        )

    def match_chan(self, channel):
        return match_mask(channel.casefold(), self.chan)


async def check_channel_permissions(event: Event, chan, *perms):
    old_chan = event.chan
    event.chan = chan

    allowed = await event.check_permissions(*perms)

    event.chan = old_chan
    return allowed


def get_conn_optouts(conn_name) -> list[OptOut]:
    with cache_lock:
        return optout_cache[conn_name.casefold()]


def get_channel_optouts(conn_name, chan=None) -> list[OptOut]:
    with cache_lock:
        return [
            opt
            for opt in get_conn_optouts(conn_name)
            if not chan or opt.match_chan(chan)
        ]


def get_first_matching_optout(conn_name, chan, hook_name) -> OptOut | None:
    for optout in get_conn_optouts(conn_name):
        if optout.match(chan, hook_name):
            return optout

    return None


def format_optout_list(opts: list[OptOut]) -> str:
    headers = ("Channel Pattern", "Hook Pattern", "Allowed")
    table = [
        (opt.chan, opt.hook, "true" if opt.allow else "false") for opt in opts
    ]
    return gen_markdown_table(headers, table)


def set_optout(
    db: Session, conn: str, chan: str, pattern: str, allowed: bool
) -> None:
    conn_cf = conn.casefold()
    chan_cf = chan.casefold()
    pattern_cf = pattern.casefold()
    db.merge(
        OptOut(network=conn_cf, chan=chan_cf, hook=pattern_cf, allow=allowed)
    )
    db.commit()
    load_cache(db)


def del_optout(db: Session, conn: str, chan: str, pattern: str) -> bool:
    conn_cf = conn.casefold()
    chan_cf = chan.casefold()
    pattern_cf = pattern.casefold()
    res = db.execute(
        delete(OptOut).where(
            and_(
                OptOut.network == conn_cf,
                OptOut.chan == chan_cf,
                OptOut.hook == pattern_cf,
            )
        )
    )

    db.commit()
    load_cache(db)

    return res.rowcount > 0  # pyrefly: ignore[missing-attribute] # TODO: switch to more reliable upsert


def clear_optout(db: Session, conn: str, chan: str | None = None):
    conn_cf = conn.casefold()
    if chan:
        chan_cf = chan.casefold()
        clause = and_(OptOut.network == conn_cf, OptOut.chan == chan_cf)
    else:
        clause = OptOut.network == conn_cf

    res = db.execute(delete(OptOut).where(clause))
    db.commit()
    load_cache(db)

    return res.rowcount  # pyrefly: ignore[missing-attribute] # TODO: switch to more reliable upsert


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache: defaultdict[str, list[OptOut]] = defaultdict(list)
    for row in db.query(OptOut).all():
        new_cache[row.network].append(row)

    for opts in new_cache.values():
        opts.sort(reverse=True)

    with cache_lock:
        optout_cache.clear()
        optout_cache.update(new_cache)


@hook.sieve(priority=Priority.HIGHEST)
def optout_sieve(bot: AbstractBot, event: Event, _hook):  # pyrefly: ignore[unused-parameter, unannotated-return]  # noqa: ARG001
    if not event.chan or not event.conn:
        return event

    if _hook.plugin.title.startswith("core."):
        return event

    hook_name = f"{_hook.plugin.title}.{_hook.function_name}"
    _optout = get_first_matching_optout(event.conn.name, event.chan, hook_name)
    if _optout and not _optout.allow:
        if _hook.type == HookType.COMMAND:
            event.notice("Sorry, that command is disabled in this channel.")

        return None

    return event


@hook.command()
async def optout(
    text: str, event: Event, chan: str, db: Session, conn: Client
) -> str | None:
    """[chan] <pattern> [allow] - Set the global allow option for hooks matching <pattern> in [chan], or the current
    channel if not specified
    """
    args = text.split()
    if args[0].startswith("#") and len(args) > 1:
        chan = args.pop(0)

    has_perm = await check_channel_permissions(
        event, chan, "op", "chanop", "snoonetstaff", "botcontrol"
    )

    if not has_perm:
        event.notice(
            "Sorry, you may not configure optout settings for that channel."
        )
        return None

    pattern = args.pop(0)

    allowed: bool = False
    if args:
        allow = args.pop(0)
        try:
            allowed = parse_bool(allow)
        except KeyError:
            return "Invalid allow option."

    await event.async_call(set_optout, db, conn.name, chan, pattern, allowed)

    return f"{'Enabled' if allowed else 'Disabled'} hooks matching {pattern} in {chan}."


@hook.command()
async def deloptout(
    text: str, event: Event, chan: str, db: Session, conn: Client
) -> str | None:
    """[chan] <pattern> - Delete global optout hooks matching <pattern> in [chan], or the current channel if not
    specified"""
    args = text.split()
    if len(args) > 1:
        chan = args.pop(0)

    has_perm = await check_channel_permissions(
        event, chan, "op", "chanop", "snoonetstaff", "botcontrol"
    )

    if not has_perm:
        event.notice(
            "Sorry, you may not configure optout settings for that channel."
        )
        return None

    pattern = args.pop(0)

    deleted = await event.async_call(del_optout, db, conn.name, chan, pattern)

    if deleted:
        return f"Deleted optout '{pattern}' in channel '{chan}'."

    return f"No matching optouts in channel '{chan}'."


async def check_global_perms(event: CommandEvent):
    chan = event.chan
    text = event.text
    if text:
        chan = text.split()[0]

    can_global = await event.check_permissions("snoonetstaff", "botcontrol")
    allowed = can_global or (
        await check_channel_permissions(event, chan, "op", "chanop")
    )

    if not allowed:
        event.notice("Sorry, you are not allowed to use this command.")

    if chan.lower() == "global":  # pyrefly: ignore[missing-attribute] # TODO: type events
        if not can_global:
            event.notice("You do not have permission to access global opt outs")
            allowed = False

        chan = None

    return chan, allowed


@hook.command("listoptout", autohelp=False)
async def list_optout(
    conn: Client, event: CommandEvent, async_call: EventAsyncCall
) -> str | None:
    """[channel] - View the opt out data for <channel> or the current channel if not specified. Specify "global" to
    view all data for this network
    """
    chan, allowed = await check_global_perms(event)

    if not allowed:
        return None

    opts = await async_call(get_channel_optouts, conn.name, chan)
    table = await async_call(format_optout_list, opts)

    return await async_call(web.paste, table, Syntax.MARKDOWN, "hastebin")


@hook.command("clearoptout", autohelp=False)
async def clear(
    conn: Client, event: CommandEvent, db: Session, async_call: EventAsyncCall
) -> str | None:
    """[channel] - Clears the optout list for a channel. Specify "global" to clear all data for this network"""
    chan, allowed = await check_global_perms(event)

    if not allowed:
        return None

    count = await async_call(clear_optout, db, conn.name, chan)

    return f"Cleared {count} opt outs from the list."
