from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, final

from sqlalchemy import delete, insert, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from cloudbot import hook
from cloudbot.hook import HookType
from cloudbot.util import database

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.event import CommandEvent, Event
    from cloudbot.event_functions import EventMessage, EventNotice
    from cloudbot.plugin_hooks import Hook


@final
class RegexChans(database.Base):
    __tablename__ = "regex_chans"

    connection: Mapped[str] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(primary_key=True)
    status: Mapped[str | None]


ENABLED = "ENABLED"
DISABLED = "DISABLED"

# Default value.
# If True, all channels without a setting will have regex enabled
# If False, all channels without a setting will have regex disabled
default_enabled = True
status_cache: dict[tuple[str, str], bool] = {}
logger = logging.getLogger("cloudbot")


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache: dict[tuple[str, str], bool] = {}
    for row in db.query(RegexChans).all():
        conn = row.connection
        chan = row.channel
        status = row.status
        if status == ENABLED:
            value = True
        elif status == DISABLED:
            value = False
        else:
            # Unknown values just use the default (existing behavior)
            logger.warning(
                "[regex_chans] Unknown status: %s, falling back to default", row
            )
            continue

        new_cache[(conn, chan)] = value

    status_cache.clear()
    status_cache.update(new_cache)


def set_status(db: Session, conn: str, chan: str, status: bool) -> None:
    status_value = ENABLED if status else DISABLED
    if (conn, chan) in status_cache:
        # if we have a set value, update
        db.execute(
            update(RegexChans)
            .values(status=status_value)
            .where(RegexChans.connection == conn)
            .where(RegexChans.channel == chan)
        )
    else:
        # otherwise, insert
        db.execute(
            insert(RegexChans).values(
                connection=conn, channel=chan, status=status_value
            )
        )

    db.commit()
    load_cache(db)


def delete_status(db: Session, conn: str, chan: str) -> None:
    db.execute(
        delete(RegexChans)
        .where(RegexChans.connection == conn)
        .where(RegexChans.channel == chan)
    )

    db.commit()
    load_cache(db)


def get_status(conn: Client, chan: str) -> bool:
    return status_cache.get((conn.name, chan), default_enabled)


def parse_args(text: str, chan: str) -> str:
    text = text.strip().lower()
    if not text:
        channel = chan
    elif text.startswith("#"):
        channel = text
    else:
        channel = f"#{text}"

    return channel


def change_status(
    db: Session, event: CommandEvent, status: bool, conn: Client
) -> None:
    channel = parse_args(event.text, event.chan)
    action = "Enabling" if status else "Disabling"
    event.message(
        f"{action} regex matching (youtube, etc) (issued by {event.nick})",
        target=channel,
    )

    event.notice(f"{action} regex matching (youtube, etc) in channel {channel}")
    set_status(db, conn.name, channel, status)


@hook.sieve()
def sieve_regex(
    bot: AbstractBot,  # pyrefly: ignore[unused-parameter]  # noqa: ARG001
    event: Event,
    _hook: Hook[Any, Any],
) -> Event | None:
    if (
        _hook.type == HookType.REGEX
        and event.chan is not None
        and event.chan.startswith("#")
        and _hook.plugin.title != "factoids"
        and event.conn is not None
    ):
        if not get_status(event.conn, event.chan):
            logger.info(
                "[%s] Denying %s from %s",
                event.conn.name,
                _hook.function_name,
                event.chan,
            )
            return None

        logger.info(
            "[%s] Allowing %s to %s",
            event.conn.name,
            _hook.function_name,
            event.chan,
        )

    return event


@hook.command(autohelp=False, permissions=["botcontrol"])
def enableregex(db: Session, event: CommandEvent, conn: Client) -> None:
    """[chan] - Enable regex hooks in [chan] (default: current channel)"""
    return change_status(db, event, True, conn)


@hook.command(autohelp=False, permissions=["botcontrol"])
def disableregex(db: Session, event: CommandEvent, conn: Client) -> None:
    """[chan] - Disable regex hooks in [chan] (default: current channel)"""
    return change_status(db, event, False, conn)


@hook.command(autohelp=False, permissions=["botcontrol"])
def resetregex(
    text: str,
    db: Session,
    conn: Client,
    chan,
    nick,
    message: EventMessage,
    notice: EventNotice,
) -> None:
    """[chan] - Reset regex hook status in [chan] (default: current channel)"""
    channel = parse_args(text, chan)
    message(
        f"Resetting regex matching setting (youtube, etc) (issued by {nick})",
        target=channel,
    )

    notice(
        f"Resetting regex matching setting (youtube, etc) in channel {channel}"
    )

    delete_status(db, conn.name, channel)


@hook.command(autohelp=False, permissions=["botcontrol"])
def regexstatus(text: str, conn: Client, chan: str) -> str:
    """[chan] - Get status of regex hooks in [chan] (default: current channel)"""
    channel = parse_args(text, chan)
    status = get_status(conn, channel)
    return f"Regex status for {channel}: {ENABLED if status else DISABLED}"


@hook.command(autohelp=False, permissions=["botcontrol"])
def listregex(conn: Client) -> str:
    """- List non-default regex statuses for channels"""
    values: list[str] = []
    for (conn_name, chan), status in status_cache.items():
        if conn_name != conn.name:
            continue

        values.append(f"{chan}: {ENABLED if status else DISABLED}")

    return ", ".join(values)
