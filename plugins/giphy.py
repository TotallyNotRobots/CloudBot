from __future__ import annotations

import random
from typing import TYPE_CHECKING

import requests

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot

api_url = "http://api.giphy.com/v1/gifs"


@hook.command("gif", "giphy")
def giphy(text: str, bot: AbstractBot) -> str:
    """<query> - Searches giphy.com for a gif using the provided search term."""
    api_key = bot.config_manager.get_api_key("giphy")
    term = text.strip()
    search_url = f"{api_url}/search"
    params = {"q": term, "limit": 10, "fmt": "json", "api_key": api_key}
    results = requests.get(search_url, params=params)
    results.raise_for_status()
    r = results.json()
    if not r["data"]:
        return "no results found."

    gif = random.choice(r["data"])
    if gif["rating"]:
        out = f"{gif['embed_url']} content rating: \x02{gif['rating'].upper()}\x02. (Powered by GIPHY)"
    else:
        out = f"{gif['embed_url']} - (Powered by GIPHY)"

    return out
