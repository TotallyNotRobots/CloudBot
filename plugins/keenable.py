"""
keenable.py

An optional web search command backed by the Keenable Search API, offered as a
replacement for the Google Custom Search JSON API web results, which Google
stops serving on 1 January 2027.

The command is opt-in: it only runs when a Keenable API key is configured
(`api_keys.keenable`), or when keyless access is explicitly enabled with
`plugins.keenable.keyless`.

License:
    GNU General Public License (Version 3)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import requests
from pydantic import BaseModel, ValidationError

from cloudbot import hook
from cloudbot.util import formatting

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot

API_SEARCH = "https://api.keenable.ai/v1/search"
API_SEARCH_PUBLIC = "https://api.keenable.ai/v1/search/public"
TIMEOUT = 15

HEADERS = {"Content-Type": "application/json"}
KEYED_HEADER = "X-API-Key"
KEYLESS_HEADERS = {**HEADERS, "X-Keenable-Title": "CloudBot"}

NO_KEY = (
    "This command requires a Keenable API key (api_keys.keenable). "
    "To use Keenable without a key instead, set plugins.keenable.keyless to true."
)


class KeenableResult(BaseModel):
    url: str
    title: str = ""
    snippet: str | None = None
    description: str | None = None


class KeenableResponse(BaseModel):
    results: list[KeenableResult] = []


def _format_result(result: KeenableResult) -> str:
    title = formatting.truncate_str(result.title, 60)
    content = result.snippet or result.description
    if not content:
        content = "No description available."
    else:
        content = formatting.truncate_str(content.replace("\n", ""), 150)
    return f'{result.url} -- \x02{title}\x02: "{content}"'


@hook.command("ks", "keenable")
def keenable(text: str, bot: AbstractBot) -> str:
    """<query> - Returns first Keenable search result for <query>."""
    api_key = bot.config_manager.get_api_key("keenable")
    if api_key:
        url = API_SEARCH
        headers = {**HEADERS, KEYED_HEADER: api_key}
    elif bot.settings.plugins.keenable.keyless:
        url = API_SEARCH_PUBLIC
        headers = KEYLESS_HEADERS
    else:
        return NO_KEY

    try:
        with requests.post(
            url, json={"query": text}, headers=headers, timeout=TIMEOUT
        ) as response:
            response.raise_for_status()
            parsed = KeenableResponse.model_validate_json(response.text)
    except (requests.RequestException, ValidationError):
        return "Error performing search."

    if not parsed.results:
        return "No results found."

    return _format_result(parsed.results[0])
