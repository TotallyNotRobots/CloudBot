from __future__ import annotations

from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING

import anyio

from cloudbot import hook
from cloudbot.util import web
from cloudbot.util.formatting import gen_markdown_table

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot, CloudBot
    from cloudbot.event_functions import EventReply


@hook.command(permissions=["botcontrol"], autohelp=False)
def pluginlist(bot: CloudBot) -> str:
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
        await coro
    except Exception:
        reply("Plugin failed to load.")
        raise
    else:
        return f"Plugin {'re' if was_loaded else ''}loaded successfully."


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
