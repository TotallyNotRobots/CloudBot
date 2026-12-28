from __future__ import annotations

import asyncio
import logging
from collections import ChainMap
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, overload

from irclib.parser import CapList
from typing_extensions import ParamSpec

from cloudbot import hook
from cloudbot.event import CapEvent, Event
from cloudbot.util import async_util
from cloudbot.util.func_utils import call_with_args

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.clients.irc import IrcClient
    from cloudbot.typedefs import AsyncCallable

logger = logging.getLogger("cloudbot")


@hook.on_connect(priority=-10, clients="irc")
def send_cap_ls(conn: IrcClient) -> None:
    conn.cmd("CAP", "LS", "302")
    conn.memory.setdefault("available_caps", CapList()).clear()
    conn.memory.setdefault("cap_queue", {}).clear()


async def handle_available_caps(
    conn: IrcClient, caplist, event: Event, irc_paramlist, bot: AbstractBot
) -> None:
    available_caps: CapList = conn.memory["available_caps"]
    available_caps.extend(caplist)
    cap_queue = conn.memory["cap_queue"]
    for cap in caplist:
        name = cap.name
        name_cf = name.casefold()
        cap_event = partial(
            CapEvent, base_event=event, cap=name, cap_param=cap.value
        )
        tasks = [
            bot.plugin_manager.internal_launch(_hook, cap_event(hook=_hook))
            for _hook in bot.plugin_manager.cap_hooks["on_available"][name_cf]
        ]
        results = await asyncio.gather(*tasks)
        if any(ok and (res or res is None) for ok, res in results):
            cap_queue[name_cf] = conn.loop.create_future()
            conn.cmd("CAP", "REQ", name)

    if irc_paramlist[2] != "*":
        await asyncio.gather(*cap_queue.values())
        cap_queue.clear()
        conn.send("CAP END")


HANDLERS: dict[str, Callable[..., None] | AsyncCallable[..., None]] = {}
_P = ParamSpec("_P")


@dataclass
class _Decorator:
    types: Sequence[str]

    @overload
    def __call__(
        self, func: AsyncCallable[_P, None], /
    ) -> AsyncCallable[_P, None]: ...
    @overload
    def __call__(self, func: Callable[_P, None], /) -> Callable[_P, None]: ...

    def __call__(
        self, func: Callable[_P, None] | AsyncCallable[_P, None], /
    ) -> Callable[_P, None] | AsyncCallable[_P, None]:
        for subcmd in self.types:
            HANDLERS[subcmd.upper()] = func

        return func


def _subcmd_handler(*types: str) -> _Decorator:
    return _Decorator(types)


async def _launch_handler(subcmd, event: Event, **kwargs) -> None:
    subcmd = subcmd.upper()
    kwargs["subcmd"] = subcmd
    try:
        handler = HANDLERS[subcmd]
    except LookupError:
        return

    args = ChainMap[str, Any](event, kwargs)
    if async_util.iscoroutinefunction(handler):
        await call_with_args(handler, args)
    else:
        await event.async_call(call_with_args, handler, args)


@_subcmd_handler("LS")
async def cap_ls(
    conn: IrcClient, caplist, event: Event, irc_paramlist, bot: AbstractBot
) -> None:
    logger.info("[%s|cap] Available capabilities: %s", conn.name, caplist)
    await handle_available_caps(conn, caplist, event, irc_paramlist, bot)


async def handle_req_resp(
    enabled, conn: Client, caplist, event: Event, bot: AbstractBot
) -> None:
    server_caps = conn.memory.setdefault("server_caps", {})
    cap_queue = conn.memory.get("cap_queue", {})
    caps = (cap.name.casefold() for cap in caplist)
    for cap in caps:
        server_caps[cap] = enabled
        if enabled:
            cap_event = partial(CapEvent, base_event=event, cap=cap)
            tasks = [
                bot.plugin_manager.launch(_hook, cap_event(hook=_hook))
                for _hook in bot.plugin_manager.cap_hooks["on_ack"][cap]
            ]
            await asyncio.gather(*tasks)

        if cap in cap_queue:
            cap_queue[cap].set_result(enabled)


@_subcmd_handler("ACK")
async def cap_ack_nak(
    conn: Client, caplist, event: Event, bot: AbstractBot
) -> None:
    await handle_req_resp(True, conn, caplist, event, bot)


@_subcmd_handler("NAK")
async def cap_nak(
    conn: Client, caplist, event: Event, bot: AbstractBot
) -> None:
    await handle_req_resp(False, conn, caplist, event, bot)


@_subcmd_handler("LIST")
def cap_list(caplist, conn: Client) -> None:
    logger.info("[%s|cap] Enabled Capabilities: %s", conn.name, caplist)


@_subcmd_handler("NEW")
async def cap_new(
    caplist, conn: IrcClient, event: Event, bot: AbstractBot, irc_paramlist
) -> None:
    logger.info("[%s|cap] New capabilities advertised: %s", conn.name, caplist)
    await handle_available_caps(conn, caplist, event, irc_paramlist, bot)


@_subcmd_handler("DEL")
def cap_del(conn: Client, caplist) -> None:
    # TODO add hooks for CAP removal
    logger.info(
        "[%s|cap] Capabilities removed by server: %s", conn.name, caplist
    )
    server_caps = conn.memory.setdefault("server_caps", {})
    for cap in caplist:
        server_caps[cap.name.casefold()] = False


@hook.irc_raw("CAP")
async def on_cap(irc_paramlist, event: Event) -> None:
    args: dict[str, Any] = {}
    if len(irc_paramlist) > 2:
        args["caplist"] = CapList.parse(irc_paramlist[-1])

    await _launch_handler(irc_paramlist[1], event, **args)
