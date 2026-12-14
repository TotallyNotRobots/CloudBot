from __future__ import annotations

from typing import TYPE_CHECKING

import requests
from requests import HTTPError

from cloudbot import hook
from cloudbot.util import web

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event_functions import EventReply

#
api_url = "http://api.lyricsnmusic.com/songs"


@hook.command("lyrics")
def lyricsnmusic(text: str, reply: EventReply, bot: AbstractBot) -> str:
    """<artist and/or song> - will fetch the first 150 characters of a song and a link to the full lyrics."""
    api_key = bot.config_manager.get_api_key("lyricsnmusic")
    params = {"api_key": api_key, "q": text}
    r = requests.get(api_url, params=params)
    try:
        r.raise_for_status()
    except HTTPError:
        reply("There was an error returned by the LyricsNMusic API.")
        raise

    if r.status_code != 200:
        return "There was an error returned by the LyricsNMusic API."

    json = r.json()
    data = json[0]
    snippet = data["snippet"].replace("\r\n", " ")
    url = web.try_shorten(data["url"])
    title = data["title"]
    viewable = data["viewable"]
    out = f"\x02{title}\x02 -- {snippet} {url}"
    if not viewable:
        out += " Full lyrics not available."

    return out
