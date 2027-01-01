from __future__ import annotations

from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

import anyio

from cloudbot import hook
from cloudbot.plugin import LoadStatus
from cloudbot.util import web
from cloudbot.util.formatting import gen_markdown_table

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event_functions import EventReply


@hook.command(permissions=["botcontrol"], autohelp=False)
def pluginlist(bot: AbstractBot) -> str:
    """- List all currently loaded plugins"""
    manager = bot.plugin_manager
    plugins = [
        (
            plugin.title,
            str(Path(plugin.file_path).resolve().relative_to(bot.base_dir)),
        )
        for plugin in manager.plugins.values()
    ]
    plugins.sort(key=itemgetter(0))
    table = gen_markdown_table(["Plugin", "Path"], plugins)
    return web.paste(table)


@hook.command(permissions=["botcontrol"])
async def pluginload(bot: AbstractBot, text: str, reply: EventReply) -> str:
    """<plugin path> - (Re)load <plugin> manually"""
    manager = bot.plugin_manager
    path = str(await anyio.Path(text.strip()).resolve())
    was_loaded = path in manager.plugins
    coro = bot.plugin_manager.load_plugin(path)

    try:
        res = await coro
    except Exception:
        reply("Plugin failed to load.")
        raise

    match res.status:
        case LoadStatus.DISABLED:
            return "Plugin is disabled, not loaded."
        case LoadStatus.FAILED:
            if res.exc_info:
                exc = res.exc_info[1]
                # Some errors have multiple lines
                msg = " ".join(f"{type(exc).__name__}: {exc}".split())
            else:
                msg = "on_start hook errored, check the logs for details"

            return f"Plugin failed to load: {msg}"
        case LoadStatus.LOADED:
            return f"Plugin {'re' if was_loaded else ''}loaded successfully."
        case _:
            assert_never(res.status)


@hook.command(permissions=["botcontrol"])
async def pluginunload(bot: AbstractBot, text: str) -> str:
    """<plugin path> - Unload <plugin> manually"""
    manager = bot.plugin_manager
    path = str(await anyio.Path(text.strip()).resolve())
    is_loaded = path in manager.plugins

    if not is_loaded:
        return "Plugin not loaded, unable to unload."

    if await manager.unload_plugin(path):
        return "Plugin unloaded successfully."

    return "Plugin failed to unload."
