from __future__ import annotations

import logging
import os
import os.path
import time
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

import cloudbot
from cloudbot import hook
from cloudbot.event import Event, EventType
from cloudbot.util.formatting import strip_colors

if TYPE_CHECKING:
    from cloudbot.client import Client

logger = logging.getLogger("cloudbot")

# +---------+
# | Formats |
# +---------+
base_formats = {
    EventType.message: "[{server}:{channel}] <{nick}> {content}",
    EventType.notice: "[{server}:{channel}] -{nick}- {content}",
    EventType.action: "[{server}:{channel}] * {nick} {content}",
    EventType.join: "[{server}:{channel}] -!- {nick} [{user}@{host}] has joined",
    EventType.part: "[{server}:{channel}] -!- {nick} [{user}@{host}] has left ({content})",
    EventType.kick: "[{server}:{channel}] -!- {nick} has kicked {target} ({content})",
}

irc_formats = {
    "MODE": "[{server}:{channel}] -!- mode/{channel} [{param_tail}] by {nick}",
    "TOPIC": "[{server}:{channel}] -!- {nick} has changed the topic to: {content}",
    "QUIT": "[{server}] -!- {nick} has quit ({content})",
    "INVITE": "[{server}] -!- {nick} has invited {target} to {channel}",
    "NICK": "[{server}] {nick} is now known as {content}",
}

irc_default = "[{server}] {irc_raw}"

ctcp_known = "[{server}:{channel}] {nick} [{user}@{host}] has requested CTCP {ctcp_command}"
ctcp_known_with_message = (
    "[{server}:{channel}] {nick} [{user}@{host}] "
    "has requested CTCP {ctcp_command}: {ctcp_message}"
)
ctcp_unknown = "[{server}:{channel}] {nick} [{user}@{host}] has requested unknown CTCP {ctcp_command}"
ctcp_unknown_with_message = (
    "[{server}:{channel}] {nick} [{user}@{host}] "
    "has requested unknown CTCP {ctcp_command}: {ctcp_message}"
)

server_info_numerics = (
    "003",
    "005",
    "250",
    "251",
    "252",
    "253",
    "254",
    "255",
    "256",
)


# +------------+
# | Formatting |
# +------------+


def format_event(event: Event, conn: Client):
    """
    Format an event
    """

    # Setup arguments

    args = {
        "server": conn.name,
        "target": event.target,
        "channel": event.chan,
        "nick": event.nick,
        "user": event.user,
        "host": event.host,
    }

    if event.content is not None:
        # We can't strip colors from None
        args["content"] = strip_colors(event.content)
    else:
        args["content"] = None

    # Try formatting with non-connection-specific formats

    if event.type in base_formats:
        return base_formats[event.type].format_map(args)

    # Try formatting with IRC-formats, if this is an IRC event
    if event.irc_command is not None:
        return format_irc_event(event, conn, args)

    return None


def format_irc_event(event: Event, conn: Client, args: dict[str, str | None]):
    """
    Format an IRC event
    :param event: The event to format
    :param args: The pre-created arguments
    :return:
    """

    # Setup arguments

    # Add the IRC-specific param_tail argument to the generic arguments
    args["param_tail"] = " ".join(event.irc_paramlist[1:])

    # Try formatting with the IRC command

    if event.irc_command in irc_formats:
        return irc_formats[event.irc_command].format_map(args)

    # Try formatting with the CTCP command

    if event.irc_ctcp_text is not None:
        ctcp_command, _, ctcp_message = event.irc_ctcp_text.partition(" ")
        args["ctcp_command"] = ctcp_command
        args["ctcp_message"] = ctcp_message

        if ctcp_command in ("VERSION", "PING", "TIME", "FINGER"):
            if ctcp_message:
                return ctcp_known_with_message.format_map(args)

            return ctcp_known.format(**args)

        if ctcp_message:
            return ctcp_unknown_with_message.format_map(args)

        return ctcp_unknown.format_map(args)

    # No formats have been found, resort to the default

    # Check if the command is blacklisted for raw output

    logging_config = event.bot.settings.logging

    if not logging_config.show_motd and event.irc_command in (
        "375",
        "372",
        "376",
    ):
        return None

    if (
        not logging_config.show_server_info
        and event.irc_command in server_info_numerics
    ):
        return None

    if event.irc_command == "PING":
        return None

    # Format using the default raw format

    return irc_default.format(server=conn.name, irc_raw=event.irc_raw)


# +--------------+
# | File logging |
# +--------------+

file_format = "{server}_{chan}_%Y%m%d.log"
raw_file_format = "{server}_%Y%m%d.log"

folder_format = "%Y"

# Stream cache, (server, chan) -> (file_name, stream)
stream_cache: dict[tuple[str, str], tuple[str, TextIO]] = {}
# Raw stream cache, server -> (file_name, stream)
raw_cache: dict[str, tuple[str, TextIO]] = {}


def get_log_filename(server: str, chan: str) -> str:
    current_time = time.gmtime()
    folder_name = time.strftime(folder_format, current_time)
    file_name = time.strftime(
        file_format.format(chan=chan, server=server), current_time
    ).lower()
    return cloudbot.logging_info.add_path(folder_name, file_name)


def get_log_stream(server: str, chan: str) -> TextIO:
    new_filename = get_log_filename(server, chan)
    cache_key = (server, chan)
    old_filename, log_stream = stream_cache.get(cache_key, (None, None))

    if log_stream is not None and new_filename == old_filename:
        # Keep the current stream
        return log_stream

    # If the filename has changed since we opened the stream, we should re-open
    # If we had a stream open before, we should close it
    if log_stream is not None:
        log_stream.flush()
        log_stream.close()

    p = Path(new_filename)
    logging_dir = p.parent
    logging_dir.mkdir(parents=True, exist_ok=True)

    # a dumb hack to bypass the fact windows does not allow * in file names
    new_filename = new_filename.replace("*", "server")

    log_stream = p.open(mode="a", encoding="utf-8", buffering=1)
    stream_cache[cache_key] = (new_filename, log_stream)

    return log_stream


def get_raw_log_filename(server: str) -> str:
    current_time = time.gmtime()
    folder_name = time.strftime(folder_format, current_time)
    file_name = time.strftime(
        raw_file_format.format(server=server), current_time
    ).lower()
    return cloudbot.logging_info.add_path("raw", folder_name, file_name)


def get_raw_log_stream(server: str) -> TextIO:
    new_filename = get_raw_log_filename(server)
    old_filename, log_stream = raw_cache.get(server, (None, None))

    if log_stream is not None and new_filename == old_filename:
        # Keep the current stream
        return log_stream

    # If the filename has changed since we opened the stream, we should re-open
    # If we had a stream open before, we should close it
    if log_stream is not None:
        log_stream.flush()
        log_stream.close()

    p = Path(new_filename)
    logging_dir = p.parent
    logging_dir.mkdir(parents=True, exist_ok=True)
    log_stream = p.open(mode="a", encoding="utf-8", buffering=1)
    raw_cache[server] = (new_filename, log_stream)

    return log_stream


@hook.irc_raw("*", singlethread=True)
def log_raw(event: Event, conn: Client) -> None:
    logging_config = event.bot.settings.logging
    if not logging_config.raw_file_log:
        return

    stream = get_raw_log_stream(conn.name)
    stream.write(event.irc_raw + os.linesep)
    stream.flush()


@hook.irc_raw("*", singlethread=True)
def log(event: Event, conn: Client) -> None:
    logging_config = event.bot.settings.logging
    if not logging_config.file_log:
        return

    if (text := format_event(event, conn)) is not None and (
        event.irc_command
        in ["PRIVMSG", "PART", "JOIN", "MODE", "TOPIC", "QUIT", "NOTICE"]
        and event.chan
    ):
        stream = get_log_stream(conn.name, event.chan)
        stream.write(text + os.linesep)
        stream.flush()


# Log console separately to prevent lag
@hook.irc_raw("*")
async def console_log(event: Event, conn: Client) -> None:
    text = format_event(event, conn)
    if text is not None:
        logger.info(text)


@hook.command("flushlog", permissions=["botcontrol"])
def flush_log() -> None:
    """- Flush all log streams"""
    for _, stream in stream_cache.values():
        stream.flush()

    for _, stream in raw_cache.values():
        stream.flush()


@hook.on_stop()
def close_logs() -> None:
    for _, stream in stream_cache.values():
        stream.flush()
        stream.close()

    stream_cache.clear()

    for _, stream in raw_cache.values():
        stream.flush()
        stream.close()

    raw_cache.clear()
