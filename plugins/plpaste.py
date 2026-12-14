from __future__ import annotations

from os import listdir
from typing import TYPE_CHECKING

from cloudbot import hook
from cloudbot.util import web
from cloudbot.util.web import Syntax

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot


@hook.command(permissions=["botcontrol"])
def plpaste(text: str, bot: AbstractBot) -> str:
    """<command> - pastes the plugin file that contains <command>"""
    if text in bot.plugin_manager.commands:
        file_path = bot.plugin_manager.commands[text].plugin.file_path
        with open(file_path, encoding="utf-8") as f:
            return web.paste(f.read(), Syntax.PYTHON)
    elif f"{text}.py" in listdir("plugins/"):
        with open(f"plugins/{text}.py", encoding="utf-8") as f:
            return web.paste(f.read(), Syntax.PYTHON)
    else:
        return "Could not find specified plugin."
