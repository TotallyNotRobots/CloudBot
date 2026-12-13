import re
from urllib.parse import unquote

from cloudbot import hook

spamurl = re.compile(r".*(((www\.)?google\.com/url\?)[^ ]+)", re.I)


@hook.regex(spamurl)
def google_url(match) -> str:
    matches = match.group(1)
    url = matches

    url = f"http://{url}"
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
