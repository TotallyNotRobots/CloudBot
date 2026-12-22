from __future__ import annotations

import re
from typing import TYPE_CHECKING

import requests
from requests import HTTPError

from cloudbot import hook
from cloudbot.util import formatting, web

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event import Event

shortcuts: dict[str, tuple[str, str]] = {}
url_re = re.compile(
    r"(?:https?://github\.com/)?(?P<owner>[^/]+)/(?P<repo>[^/]+)"
)


def parse_url(url) -> tuple[str, str]:
    """
    >>> parse_url("https://github.com/TotallyNotRobots/CloudBot/")
    ('TotallyNotRobots', 'CloudBot')
    >>> parse_url("TotallyNotRobots/CloudBot/")
    ('TotallyNotRobots', 'CloudBot')
    >>> parse_url("TotallyNotRobots/CloudBot")
    ('TotallyNotRobots', 'CloudBot')
    """
    match = url_re.match(url)
    if match is None:
        raise ValueError("Failed to match repo name")

    return match.group("owner"), match.group("repo")


@hook.on_start()
def load_shortcuts(bot: AbstractBot) -> None:
    shortcuts["cloudbot"] = parse_url(bot.repo_link)


@hook.command("ghissue", "issue")
def issue_cmd(text: str, event: Event) -> str:
    """<username|repo> [number] - gets issue [number]'s summary, or the open issue count if no issue is specified"""
    args = text.split()
    first = args[0]
    if shortcut := shortcuts.get(first):
        data = shortcut
    else:
        try:
            data = parse_url(first)
        except ValueError:
            return f"Invalid repo: {first}"

    owner, repo = data
    issue = args[1] if len(args) > 1 else None

    if issue:
        r = requests.get(
            f"https://api.github.com/repos/{owner}/{repo}/issues/{issue}"
        )

        try:
            r.raise_for_status()
        except HTTPError as err:
            if err.response.status_code == 404:
                return f"Issue #{issue} doesn't exist in {owner}/{repo}"

            event.reply(str(err))
            raise

        j = r.json()

        url = web.try_shorten(j["html_url"], service="git.io")
        number = j["number"]
        title = j["title"]
        summary = formatting.truncate(j["body"].split("\n")[0], 25)
        if j["state"] == "open":
            state = f"\x033\x02Opened\x02\x0f by {j['user']['login']}"
        else:
            state = f"\x034\x02Closed\x02\x0f by {j['closed_by']['login']}"

        return f"Issue #{number} ({state}): {url} | {title}: {summary}"

    r = requests.get(f"https://api.github.com/repos/{owner}/{repo}/issues")

    r.raise_for_status()
    j = r.json()

    count = len(j)
    if count == 0:
        return "Repository has no open issues."

    return f"Repository has {count} open issues."
