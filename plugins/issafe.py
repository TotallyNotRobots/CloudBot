"""
issafe.py

Check the Google Safe Browsing list to see a website's safety rating.

Created By:
    - Foxlet <http://furcode.tk/>

License:
    GNU General Public License (Version 3)
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlparse

import requests

import cloudbot
from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot

API_SB = "https://sb-ssl.google.com/safebrowsing/api/lookup"


@hook.command()
def issafe(text: str, bot: AbstractBot) -> str:
    """<website> - Checks the website against Google's Safe Browsing List."""
    if urlparse(text).scheme not in ["https", "http"]:
        return "Check your URL (it should be a complete URI)."

    dev_key = bot.config_manager.get_api_key("google_dev_key")
    parsed = requests.get(
        API_SB,
        params={
            "url": text,
            "client": "cloudbot",
            "key": dev_key,
            "pver": "3.1",
            "appver": str(cloudbot.__version__),
        },
    )
    parsed.raise_for_status()

    if parsed.status_code == 204:
        condition = f"\x02{text}\x02 is safe."
    else:
        condition = f"\x02{text}\x02 is known to contain: {parsed.text}"

    return condition
