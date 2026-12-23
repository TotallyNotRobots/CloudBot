from __future__ import annotations

import random
import re
from collections import defaultdict
from datetime import datetime
from typing import TYPE_CHECKING

import requests
from requests import HTTPError, Response
from yarl import URL

from cloudbot import hook
from cloudbot.util import colors, formatting, timeformat
from cloudbot.util.formatting import pluralize_auto
from cloudbot.util.pager import CommandPager, paginated_list

if TYPE_CHECKING:
    from cloudbot.client import Client
    from cloudbot.event_functions import EventReply

search_pages: dict[str, dict[str, CommandPager]] = defaultdict(dict)
user_re = re.compile(
    r"^(?:/?(?:u(?:ser)?/)?)?(?P<name>.+?)/?$",  # codespell:ignore
    re.IGNORECASE,
)
sub_re = re.compile(r"^(?:/?(?:r/)?)?(?P<name>.+?)/?$", re.IGNORECASE)

user_url = "https://reddit.com/user/{}/"
subreddit_url = "https://reddit.com/r/{}/"
short_url = "https://redd.it/{}"
post_url = "https://reddit.com/comments/{}.json"
# This agent should be unique for your cloudbot instance
agent = {
    "User-Agent": "gonzobot a cloudbot (IRCbot) implementation for snoonet.org by /u/bloodygonzo"
}

post_re = re.compile(
    r"""
    (?:\.|[^a-z0-9]|^)  # Don't allow 'fakereddit.com' or anything else
    (?:
        redd\.it|
        reddit\.com/(?:r/[^/\s]+/)?comments
    )
    /([a-z0-9]+)
    """,
    re.IGNORECASE | re.VERBOSE,
)


def get_user(text: str) -> str | None:
    if match := user_re.match(text):
        return match.group("name")

    return None


def get_sub(text: str) -> str | None:
    if match := sub_re.match(text):
        return match.group("name")

    return None


def api_request(url):
    url = url.with_query("").with_scheme("https") / ".json"
    r = requests.get(str(url), headers=agent)
    r.raise_for_status()
    return r.json()


def get_post(post_id):
    with requests.get(post_url.format(post_id), headers=agent) as response:
        response.raise_for_status()
        return response.json()


def format_output(item, show_url=False):
    """takes a reddit post and returns a formatted string"""
    item["title"] = formatting.truncate(item["title"], 70)
    item["link"] = short_url.format(item["id"])

    raw_time = datetime.fromtimestamp(int(item["created_utc"]))
    item["timesince"] = timeformat.time_since(raw_time, count=1, simple=True)

    item["comments"] = formatting.pluralize_auto(
        item["num_comments"], "comment"
    )
    item["points"] = formatting.pluralize_auto(item["score"], "point")

    if item["over_18"]:
        item["warning"] = colors.parse(" $(b, red)NSFW$(clear)")
    else:
        item["warning"] = ""

    if show_url:
        item["url"] = f" - {item['link']}"
    else:
        item["url"] = ""

    return colors.parse(
        "$(b){title} : {subreddit}$(b) - {comments}, {points}"
        " - $(b){author}$(b) {timesince} ago{url}{warning}"
    ).format_map(item)


def statuscheck(response: Response | None, item: str | None) -> str:
    """since we are doing this a lot might as well return something more meaningful"""
    if response is None:
        return "Unknown HTTP error"

    status = response.status_code
    if status == 404:
        out = f"It appears {item} does not exist."
    elif status == 403:
        out = f"Sorry {item} is set to private and I cannot access it."
    elif status == 429:
        out = "Reddit appears to be rate-limiting me. Please try again in a few minutes."
    elif status == 503:
        out = "Reddit is having problems, it would be best to check back later."
    else:
        out = f"Reddit returned an error, response: {status}"

    return out


@hook.command("moremod", autohelp=False)
def moremod(text: str, chan: str, conn: Client) -> str | list[str]:
    """[page] - if a sub or mod list has lots of results the results are pagintated. If the most recent search is
    paginated the pages are stored for retrieval. If no argument is given the next page will be returned else a page
    number can be specified."""
    chan_cf = chan.casefold()
    pages = search_pages[conn.name].get(chan_cf)
    if not pages:
        return "There are no modlist pages to show."

    return pages.handle_lookup(text)


@hook.regex(post_re, singlethread=True)
def reddit_post_url(match) -> str | None:
    post_id = match.group(1)
    try:
        data = get_post(post_id)
    except HTTPError as e:
        if e.response is not None and e.response.status_code in (403, 404):
            return None

        raise

    item = data[0]["data"]["children"][0]["data"]

    return format_output(item)


@hook.command(autohelp=False, singlethread=True)
def reddit(text: str, reply: EventReply) -> str:
    """[subreddit] [n] - gets a random post from <subreddit>, or gets the [n]th post in the subreddit"""
    id_num = None

    if text:
        # clean and split the input
        parts = text.lower().strip().split()
        sub = get_sub(parts.pop(0).strip())
        url = subreddit_url.format(sub)

        # find the requested post number (if any)
        if parts:
            try:
                id_num = int(parts[0]) - 1
            except ValueError:
                return "Invalid post number."
    else:
        url = "https://reddit.com"

    try:
        data = api_request(URL(url))
    except Exception as e:
        reply(f"Error: {e!s}")
        raise

    data = data["data"]["children"]

    if not data:
        return "There do not appear to be any posts to show."

    # get the requested/random post
    if id_num is not None:
        try:
            item = data[id_num]
        except IndexError:
            length = len(data)
            return (
                f"Invalid post number. Number must be between 1 and {length}."
            )
    else:
        item = random.choice(data)

    return format_output(item["data"], show_url=True)


@hook.command("subs", "moderates", singlethread=True)
def moderates(
    text: str, chan, conn: Client, reply: EventReply
) -> str | list[str]:
    """<username> - This plugin prints the list of subreddits a user moderates listed in a reddit users profile.
    Private subreddits will not be listed."""
    user = get_user(text)
    r = requests.get(
        f"{user_url.format(user)}moderated_subreddits.json", headers=agent
    )
    try:
        r.raise_for_status()
    except HTTPError as e:
        reply(statuscheck(e.response, user))
        raise

    data = r.json()
    subs = data["data"]
    out = colors.parse(f"$(b){user}$(b) moderates these public subreddits: ")
    pager = paginated_list([sub["sr"] for sub in subs], pager_cls=CommandPager)
    search_pages[conn.name][chan.casefold()] = pager
    page = pager.next()
    if page is None:
        return "No results"

    if len(pager) > 1:
        page[-1] += " .moremod"

    page[0] = out + page[0]
    return page


def get_user_data(page, user, reply: EventReply):
    url = user_url + page
    r = requests.get(url.format(user), headers=agent)
    try:
        r.raise_for_status()
    except HTTPError as e:
        reply(statuscheck(e.response, user))
        raise

    return r.json()


@hook.command("karma", "ruser", singlethread=True)
def karma(text: str, reply: EventReply) -> str:
    """<reddituser> - will return the information about the specified reddit username"""
    user = get_user(text)
    data = get_user_data("about.json", user, reply)
    data = data["data"]

    out = f"$(b){user}$(b) "

    parts = [
        f"$(b){data['link_karma']:,}$(b) link karma and $(b){data['comment_karma']:,}$(b) comment karma"
    ]

    if data["is_gold"]:
        parts.append("has reddit gold")

    if data["is_mod"]:
        parts.append("moderates a subreddit")

    if data["has_verified_email"]:
        parts.append("email has been verified")

    parts.append(
        f"cake day is {datetime.fromtimestamp(data['created_utc']).strftime('%B %d')}"
    )

    account_age = datetime.now() - datetime.fromtimestamp(data["created"])
    age = account_age.days
    age_unit = "day"
    if age > 365:
        age //= 365
        age_unit = "year"

    parts.append(f"redditor for {pluralize_auto(age, age_unit)}.")
    return colors.parse(out + " | ".join(parts))


@hook.command("cakeday", singlethread=True)
def cake_day(text: str, reply: EventReply) -> str:
    """<reddituser> - will return the cakeday for the given reddit username."""
    user = get_user(text)
    data = get_user_data("about.json", user, reply)
    out = colors.parse(f"$(b){user}'s$(b) ")
    out += f"cake day is {datetime.fromtimestamp(data['data']['created_utc']).strftime('%B %d')}, "
    account_age = datetime.now() - datetime.fromtimestamp(
        data["data"]["created"]
    )
    age = account_age.days
    age_unit = "day"
    if age > 365:
        age //= 365
        age_unit = "year"

    out += f"they have been a redditor for {pluralize_auto(age, age_unit)}."
    return out


def time_format(numdays):
    if numdays >= 365:
        age = (int(numdays / 365), "y")
        if age[0] > 1:
            age = (age[0], "y")
    else:
        age = (numdays, "d")

    return age


def get_sub_data(url, sub, reply: EventReply):
    r = requests.get(url.format(sub), headers=agent)

    try:
        r.raise_for_status()
    except HTTPError as e:
        reply(statuscheck(e.response, f"r/{sub}"))
        if e.response is None or e.response.status_code not in (404, 403):
            raise

        return None

    return r.json()


@hook.command("submods", "mods", "rmods", singlethread=True)
def submods(
    text: str, chan, conn: Client, reply: EventReply
) -> str | list[str] | None:
    """<subreddit> - prints the moderators of the specified subreddit."""
    sub = get_sub(text)
    url = f"{subreddit_url}about/moderators.json"
    data = get_sub_data(url, sub, reply)
    if data is None:
        return None

    moderators: list[str] = []
    for mod in data["data"]["children"]:
        username = mod["name"]
        # Showing the modtime makes the message too long for larger subs
        # if you want to show this information add modtime.days to out below
        _modtime = datetime.now() - datetime.fromtimestamp(mod["date"])
        modtime = time_format(_modtime.days)
        moderators.append(f"{username} ({modtime[0]}{modtime[1]})")

    pager = paginated_list(moderators, pager_cls=CommandPager)
    search_pages[conn.name][chan.casefold()] = pager
    page = pager.next()
    if page is None:
        return "No results"

    if len(pager) > 1:
        page[-1] += " .moremod"

    out = colors.parse(f"/r/$(b){sub}$(b) mods: ")
    page[0] = out + page[0]

    return page


@hook.command("subinfo", "subreddit", "sub", "rinfo", singlethread=True)
def subinfo(text: str, reply: EventReply) -> str | None:
    """<subreddit> - fetches information about the specified subreddit."""
    sub = get_sub(text)
    url = f"{subreddit_url}about.json"
    data = get_sub_data(url, sub, reply)
    if data is None:
        return None

    if data["kind"] == "Listing":
        return f"It appears r/{sub} does not exist."

    name = data["data"]["display_name"]
    title = data["data"]["title"]
    nsfw = data["data"]["over18"]
    subscribers = data["data"]["subscribers"]
    active = data["data"]["accounts_active"]
    sub_age = datetime.now() - datetime.fromtimestamp(data["data"]["created"])
    age, age_unit = time_format(sub_age.days)
    out = (
        f"/r/$(b){name}$(clear) - {title} - a community for {age}{age_unit}, there are {subscribers:,} subscribers and {active:,} people online "
        "now."
    )
    if nsfw:
        out += " $(red)NSFW$(clear)"

    return colors.parse(out)
