from __future__ import annotations

from typing import TYPE_CHECKING

from yarl import URL

from cloudbot import hook
from cloudbot.util import web

if TYPE_CHECKING:
    from cloudbot.event_functions import EventReply


@hook.command()
def shorten(text: str, reply: EventReply) -> str:
    """<url> [custom] - shortens a url with [custom] as an optional custom shortlink"""
    args = text.split()
    url = args[0]
    custom = args[1] if len(args) > 1 else None

    try:
        return web.shorten(url, custom=custom)
    except web.ServiceError as e:
        reply(str(e))
        raise


@hook.command()
def expand(text: str, reply: EventReply) -> str:
    """<url> - unshortens <url>"""
    args = text.split()
    url = args[0]

    try:
        return web.expand(url)
    except web.ServiceError as e:
        reply(str(e))
        raise


@hook.command()
def isgd(text: str, reply: EventReply) -> str:
    """<url> [custom] - shortens a url using is.gd with [custom] as an optional custom shortlink,
    or unshortens <url> if already short"""
    args = text.split()
    url = args[0]
    custom = args[1] if len(args) > 1 else None

    try:
        if URL(url).host == "is.gd":
            return web.expand(url, "is.gd")

        return web.shorten(url, custom=custom, service="is.gd")
    except web.ServiceError as e:
        reply(str(e))
        raise
