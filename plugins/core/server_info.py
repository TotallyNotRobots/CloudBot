"""
Tracks various server info like ISUPPORT tokens
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from cloudbot import hook
from cloudbot.util.irc import ChannelMode, ModeType, StatusMode

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from irclib.parser import ParamList

    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client

DEFAULT_STATUS = (StatusMode.make("@", "o", 2), StatusMode.make("+", "v", 1))


@hook.on_start()
def do_isupport(bot: AbstractBot) -> None:
    for conn in bot.connections.values():
        if conn.connected:
            clear_isupport(conn)
            conn.send("VERSION")


@hook.on_connect()
def clear_isupport(conn: Client) -> None:
    serv_info = get_server_info(conn)
    serv_info.status_modes = make_default_status_modes()
    serv_info.channel_modes.clear()
    serv_info.isupport_tokens.clear()


def make_default_status_modes() -> dict[str, StatusMode]:
    return make_status_mode_map(DEFAULT_STATUS)


def make_status_mode_map(
    statuses: Iterable[StatusMode],
) -> dict[str, StatusMode]:
    out: dict[str, StatusMode] = {}
    for s in statuses:
        out[s.prefix] = s
        out[s.character] = s

    return out


@dataclass
class ServerInfo:
    isupport_tokens: dict[str, str | None] = field(default_factory=dict)
    channel_modes: dict[str, ChannelMode] = field(default_factory=dict)
    status_modes: dict[str, StatusMode] = field(
        default_factory=make_default_status_modes
    )
    extbans: str = ""
    extban_prefix: str = ""

    def sync_statuses(self) -> None:
        """
        Copy channel status modes to the modelist
        """
        statuses = self.status_modes
        modes = self.channel_modes

        for status in statuses.values():
            modes[status.character] = status


MEMORY_KEY: Final = "server_info"


def get_server_info(conn: Client) -> ServerInfo:
    if MEMORY_KEY not in conn.memory:
        conn.memory[MEMORY_KEY] = ServerInfo()

    return conn.memory[MEMORY_KEY]


def handle_prefixes(data: str, serv_info: ServerInfo) -> None:
    modes, prefixes = data.split(")", 1)
    modes = modes.strip("(")
    serv_info.status_modes = make_status_mode_map(
        StatusMode.make(prefix, mode, lvl + 1)
        for lvl, (mode, prefix) in enumerate(
            reversed(list(zip(modes, prefixes)))
        )
    )

    serv_info.sync_statuses()


def handle_chan_modes(value: str, serv_info: ServerInfo) -> None:
    types = "ABCD"
    modelist = serv_info.channel_modes
    modelist.clear()
    for i, modes in enumerate(value.split(",")):
        if i >= len(types):
            break

        for mode in modes:
            modelist[mode] = ChannelMode(mode, ModeType(types[i]))

    serv_info.sync_statuses()


def handle_extbans(value: str, serv_info: ServerInfo) -> None:
    pfx, extbans = value.split(",", 1)
    serv_info.extbans = extbans
    serv_info.extban_prefix = pfx


isupport_handlers: dict[str, (Callable[[str, ServerInfo], None])] = {
    "PREFIX": handle_prefixes,
    "CHANMODES": handle_chan_modes,
    "EXTBAN": handle_extbans,
}


@hook.irc_raw("005", singlethread=True)
def on_isupport(conn: Client, irc_paramlist: ParamList) -> None:
    serv_info = get_server_info(conn)
    token_data = serv_info.isupport_tokens
    # strip the nick and trailing ':are supported by this server' message
    tokens = irc_paramlist[1:-1]
    for token in tokens:
        name, _, value = token.partition("=")
        name = name.upper()
        token_data[name] = value or None
        handler = isupport_handlers.get(name)
        if handler:
            handler(value, serv_info)
