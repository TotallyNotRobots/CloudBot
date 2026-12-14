from __future__ import annotations

from typing import TYPE_CHECKING

from cleverwrap import CleverWrap

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot


class APIContainer:
    api: CleverWrap | None = None


container = APIContainer()


@hook.on_start()
def make_api(bot: AbstractBot) -> None:
    container.api = CleverWrap(bot.config_manager.get_api_key("cleverbot"))


@hook.command("ask", "gonzo", "gonzobot", "cleverbot", "cb")
def chitchat(text: str) -> str:
    """<text> - chat with cleverbot.com"""
    if not container.api:
        return "Please add an API key from http://www.cleverbot.com/api to enable this feature."

    return container.api.say(text)
