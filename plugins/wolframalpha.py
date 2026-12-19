from __future__ import annotations

import re
import urllib.parse
from typing import TYPE_CHECKING

import requests
from requests import HTTPError

from cloudbot import hook
from cloudbot.util import formatting, web
from cloudbot.util.http import parse_xml

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event_functions import EventReply

api_url = "http://api.wolframalpha.com/v2/query"
query_url = "http://www.wolframalpha.com/input/?i={}"


@hook.command("wolframalpha", "wa", "calc", "ca", "math", "convert")
def wolframalpha(text: str, bot: AbstractBot, reply: EventReply) -> str:
    """<query> - Computes <query> using Wolfram Alpha."""
    api_key = bot.config_manager.get_api_key("wolframalpha")
    if not api_key:
        return "error: missing api key"

    params = {"input": text, "appid": api_key}
    request = requests.get(api_url, params=params)

    try:
        request.raise_for_status()
    except HTTPError as e:
        reply(f"Error getting query: {e.response.status_code}")
        raise

    if request.status_code != requests.codes.ok:
        return f"Error getting query: {request.status_code}"

    result = parse_xml(request.content)

    # get the URL for a user to view this query in a browser
    short_url = web.try_shorten(query_url.format(urllib.parse.quote_plus(text)))

    pod_texts: list[str] = []
    for pod in result.xpath("//pod[@primary='true']"):
        title = pod.attrib["title"]
        if pod.attrib["id"] == "Input":
            continue

        results: list[str] = []
        for subpod in pod.xpath("subpod/plaintext/text()"):
            subpod = subpod.strip().replace("\\n", "; ")
            subpod = re.sub(r"\s+", " ", subpod)
            if subpod:
                results.append(subpod)

        if results:
            pod_texts.append(f"{title}: {', '.join(results)}")

    ret = " - ".join(pod_texts)

    if not pod_texts:
        return "No results."

    # I have no idea what this regex does.
    ret = re.sub(r"\\(.)", r"\1", ret)
    ret = formatting.truncate(ret, 250)

    if not ret:
        return "No results."

    return f"{ret} - {short_url}"
