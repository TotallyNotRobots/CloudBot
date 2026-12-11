"""
keenable.py

An optional web search command backed by the Keenable Search API, offered as a
replacement for the Google Custom Search JSON API web results, which Google
stops serving on 1 January 2027.

The command is opt-in: it only runs when a Keenable API key is configured, or
when keyless access is explicitly enabled.

License:
    GNU General Public License (Version 3)
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, cast

import requests

from cloudbot import hook
from cloudbot.util import formatting

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot

API_SEARCH = "https://api.keenable.ai/v1/search"
API_SEARCH_PUBLIC = "https://api.keenable.ai/v1/search/public"
KEYLESS_TITLE = "CloudBot"
TIMEOUT = 15

NO_KEY = (
    "This command requires a Keenable API key (api_keys.keenable). "
    "To use Keenable without a key instead, set api_keys.keenable_keyless to true."
)


def _keyless_enabled(bot: AbstractBot) -> bool:
    value = bot.config_manager.get_api_key("keenable_keyless")
    if isinstance(value, bool):
        return value
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _format_result(result: dict[str, object]) -> str:
    title = formatting.truncate_str(_text(result.get("title")), 60)
    content = _text(result.get("snippet")) or _text(result.get("description"))
    if not content:
        content = "No description available."
    else:
        content = formatting.truncate_str(content.replace("\n", ""), 150)
    return f'{result.get("url", "")} -- \x02{title}\x02: "{content}"'


@hook.command("ks", "keenable")
def keenable(text: str, bot: AbstractBot) -> str:
    """<query> - Returns first Keenable search result for <query>."""
    api_key = os.environ.get(
        "KEENABLE_API_KEY"
    ) or bot.config_manager.get_api_key("keenable")
    headers = {"Content-Type": "application/json"}
    if api_key:
        url = API_SEARCH
        headers["X-API-Key"] = api_key
    elif _keyless_enabled(bot):
        url = API_SEARCH_PUBLIC
        headers["X-Keenable-Title"] = KEYLESS_TITLE
    else:
        return NO_KEY

    try:
        response = requests.post(
            url, json={"query": text}, headers=headers, timeout=TIMEOUT
        )
        response.raise_for_status()
        parsed: object = response.json()
    except (requests.RequestException, ValueError):
        return "Error performing search."

    if not isinstance(parsed, dict):
        return "No results found."

    results = cast("dict[str, object]", parsed).get("results")
    if not isinstance(results, list) or not results:
        return "No results found."

    first = cast("list[object]", results)[0]
    if not isinstance(first, dict):
        return "No results found."

    return _format_result(cast("dict[str, object]", first))
