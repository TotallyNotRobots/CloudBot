from typing import Final
from urllib.parse import unquote

from cloudbot import hook
from cloudbot.util.http import link_regex

spamurl: Final = link_regex(
    "google.com", "www.google.com", path=r"(/url\?[^ ]+)", last=True
)


@hook.regex(spamurl)
def google_url(match) -> str:
    url = match.group(1)
    return (
        "".join(
            [
                (unquote(a[4:]) if a[:4] == "url=" else "")
                for a in url.split("&")
            ]
        )
        .replace(", ,", "")
        .strip()
    )
