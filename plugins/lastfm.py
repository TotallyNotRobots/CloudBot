from __future__ import annotations

import math
import string
from datetime import datetime
from json import JSONDecodeError
from typing import TYPE_CHECKING, Any, final

import requests
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from cloudbot import hook
from cloudbot.util import database, timeformat, web

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.bot import AbstractBot
    from cloudbot.event import CommandEvent

api_url = "http://ws.audioscrobbler.com/2.0/?format=json"


@final
class LastfmAccount(database.Base):
    __tablename__ = "lastfm"

    nick: Mapped[str] = mapped_column(primary_key=True)
    acc: Mapped[str | None]


def format_user(user: str) -> str:
    """
    >>> format_user("someuser")
    's\u200bomeuser'
    """
    return f"{user[:1]}\u200b{user[1:]}"


def filter_tags(tags, artist, limit=4) -> list[str]:
    """
    Takes a list of tags (strings) and an artist name.
    returns a new list of N tags with the following changes:
     * All lowercase
     * Artist name removed
     * Blacklist of words removed

    >>> filter_tags(
    ...     [
    ...         "sometag",
    ...         "artist",
    ...         "seen live",
    ...         "Some RaNDoM tAG",
    ...         "tag5",
    ...         "tag6",
    ...         "tag7",
    ...     ],
    ...     "artist",
    ... )
    ['sometag', 'some random tag', 'tag5', 'tag6']
    """

    # We never want to see these specific tags
    blacklist = ["seen live"]

    # Force all tags to lowercase first
    # This allows easy comparisons with artist and blacklist
    tags = [tag.lower() for tag in tags]

    # Remove punctuation marks from artist name and force to lowercase
    # This accounts for inconsistencies in naming, e.g. "Panic! at the disco"
    translator = str.maketrans(dict.fromkeys(string.punctuation))
    artist = artist.translate(translator).lower()

    # Perform the actual filtering, stop when we reach the desired number of tags
    filtered_tags: list[str] = []
    for tag in tags:
        if not tag == artist and tag not in blacklist:
            filtered_tags.append(tag)

        if len(filtered_tags) >= limit:
            break

    return filtered_tags


last_cache: dict[str, str] = {}


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache: dict[str, str] = {
        row.nick: row.acc
        for row in db.scalars(select(LastfmAccount))
        if row.acc is not None
    }

    last_cache.clear()
    last_cache.update(new_cache)


def get_account(nick, text=None):
    """looks in last_cache for the lastfm account name"""
    return last_cache.get(nick.lower(), text)


def api_request(api_key: str, method: str, /, **params: str | int):
    params.update({"method": method, "api_key": api_key})
    request = requests.get(api_url, params=params)

    try:
        data = request.json()
    except JSONDecodeError:
        # Raise an exception if the HTTP request returned an error
        request.raise_for_status()

        # If raise_for_status() doesn't raise an exception, just re-reraise the
        # existing error
        raise

    if "error" in data:
        return data, f"Error: {data['message']}."

    return data, None


def get_tags(
    api_key: str, method: str, artist: str, /, **params: str | int
) -> str:
    tag_list: list[str] = []
    tags, _ = api_request(
        api_key, f"{method}.getTopTags", artist=artist, autocorrect=1, **params
    )

    # if artist doesn't exist return no tags
    if tags.get("error") == 6:
        return "no tags"

    if "tag" in tags["toptags"]:
        for item in tags["toptags"]["tag"]:
            tag_list.append(item["name"])

    tag_list = filter_tags(tag_list, artist)

    return ", ".join(tag_list) if tag_list else "no tags"


def getartisttags(api_key: str, artist: str) -> str:
    """Get tags for [artist]"""
    return get_tags(api_key, "artist", artist)


def gettracktags(api_key: str, artist: str, title: str) -> str:
    """Get tags for [title] by [artist]"""
    return get_tags(api_key, "track", artist, track=title)


def getsimilarartists(api_key: str, artist: str):
    artist_list: list[str] = []
    similar, _ = api_request(
        api_key, "artist.getsimilar", artist=artist, autocorrect=1
    )

    # check it's a list
    if isinstance(similar["similarartists"]["artist"], list):
        for item in similar["similarartists"]["artist"]:
            artist_list.append(item["name"])

    artist_list = artist_list[:4]

    return ", ".join(artist_list) if artist_list else "no similar artists"


def getusertrackplaycount(api_key: str, artist: str, track: str, user: str):
    track_info, err = api_request(
        api_key, "track.getInfo", artist=artist, track=track, username=user
    )
    if err and not track_info:
        return err

    # if track doesn't exist return 0 playcount
    if track_info.get("error") == 6:
        return 0

    return track_info["track"].get("userplaycount")


def getartistinfo(api_key: str, artist: str, user: str = ""):
    params: dict[str, str] = {}
    if user:
        params["username"] = user

    artist, _ = api_request(
        api_key, "artist.getInfo", artist=artist, autocorrect=1, **params
    )
    return artist


def check_key_and_user(
    bot: AbstractBot, nick: str, text: str
) -> tuple[tuple[str, str], None] | tuple[tuple[None, None], str]:
    """
    Verify an API key is set and perform basic user lookups

    Used as a prerequisite for multiple API commands

    :param bot: Bot instance
    :param nick: The nick of the calling user
    :param text: The text passed to the command, possibly a different username to use
    :return: The parsed username and any error message that occurred
    """
    api_key = bot.config_manager.get_api_key("lastfm")
    if not api_key:
        return (None, None), "Error: No API key set."

    username = text or get_account(nick)

    if not username:
        return (
            (None, None),
            "No last.fm username specified and no last.fm username is set in the database.",
        )

    return (username, api_key), None


def _topartists(
    bot: AbstractBot,
    text: str,
    nick: str,
    period: str | None = None,
    limit: int = 10,
) -> str:
    res = check_key_and_user(bot, nick, text)
    if res[1] is not None:
        return res[1]

    username, api_key = res[0]

    params: dict[str, str] = {}
    if period:
        params["period"] = period

    data, err = api_request(
        api_key, "user.gettopartists", user=username, limit=limit, **params
    )
    if err:
        return err

    artists = data["topartists"]["artist"][:limit]

    out = f"{format_user(username)}'s favorite artists: "
    for artist in artists:
        artist_name = artist["name"]
        play_count = artist["playcount"]
        out += f"{artist_name} [{int(play_count):,}] "

    return out


@hook.command("lastfm", "last", "np", "l", autohelp=False)
def lastfm(
    event: CommandEvent, db: Session, text: str, nick: str, bot: AbstractBot
) -> str | None:
    """[user] [dontsave] - displays the now playing (or last played) track of LastFM user [user]"""
    api_key = bot.config_manager.get_api_key("lastfm")
    if not api_key:
        return "error: no api key set"

    # check if the user asked us not to save his details
    dontsave = text.endswith(" dontsave")
    if dontsave:
        user = text[:-9].strip().lower()
    else:
        user = text

    if not user:
        user = get_account(nick)
        if not user:
            event.notice_doc()
            return None

    response, err = api_request(
        api_key, "user.getrecenttracks", user=user, limit=1
    )
    if err:
        return err

    if (
        "track" not in response["recenttracks"]
        or not response["recenttracks"]["track"]
    ):
        return f'No recent tracks for user "{format_user(user)}" found.'

    tracks = response["recenttracks"]["track"]

    if isinstance(tracks, list):
        track = tracks[0]

        if (
            "@attr" in track
            and "nowplaying" in track["@attr"]
            and track["@attr"]["nowplaying"] == "true"
        ):
            # if the user is listening to something, the first track (a dict) of the
            # tracks list will contain an item with the "@attr" key.
            # this item will will contain another item with the "nowplaying" key
            # which value will be "true"
            status = "is listening to"
            ending = "."
        else:
            # otherwise, the user is not listening to anything right now
            status = "last listened to"
            # lets see how long ago they listened to it
            time_listened = datetime.fromtimestamp(int(track["date"]["uts"]))
            time_since = timeformat.time_since(time_listened)
            ending = f" ({time_since} ago)"
    else:
        return "error: could not parse track listing"

    title = track["name"]
    album = track["album"]["#text"]
    artist = track["artist"]["#text"]

    tags = gettracktags(api_key, artist, title)
    if tags == "no tags":
        tags = getartisttags(api_key, artist)

    playcount = getusertrackplaycount(api_key, artist, title, user)

    out = f'{format_user(user)} {status} "{title}"'
    if artist:
        out += f" by \x02{artist}\x0f"

    if album:
        out += f" from the album \x02{album}\x0f"

    if playcount:
        out += f" [playcount: {playcount}]"
    else:
        out += " [playcount: 0]"

    if url := web.try_shorten(track["url"]):
        out += f" {url}"

    out += f" ({tags})"

    # append ending based on what type it was
    out += ending

    if text and not dontsave:
        if get_account(nick):
            db.execute(
                update(LastfmAccount)
                .values(acc=user)
                .where(LastfmAccount.nick == nick.lower())
            )
            db.commit()
        else:
            db.execute(
                insert(LastfmAccount).values(nick=nick.lower(), acc=user)
            )
            db.commit()

        load_cache(db)

    return out


@hook.command("plays")
def getuserartistplaycount(
    event: CommandEvent, text: str, nick, bot: AbstractBot
) -> str | None:
    """[artist] - displays the current user's playcount for [artist]. You must have your username saved."""
    api_key = bot.config_manager.get_api_key("lastfm")
    if not api_key:
        return "error: no api key set"

    user = get_account(nick)
    if not user:
        event.notice_doc()
        return None

    artist_info = getartistinfo(api_key, text, user)

    if "error" in artist_info:
        return "No such artist."

    if "userplaycount" not in artist_info["artist"]["stats"]:
        return f'"{format_user(user)}" has never listened to {text}.'

    playcount = artist_info["artist"]["stats"]["userplaycount"]

    return f'"{format_user(user)}" has {int(playcount):,} {text} plays.'


@hook.command("band", "la")
def displaybandinfo(text: str, bot: AbstractBot) -> str:
    """[artist] - displays information about [artist]."""
    api_key = bot.config_manager.get_api_key("lastfm")
    if not api_key:
        return "error: no api key set"

    artist = getartistinfo(api_key, text)

    if "error" in artist:
        return "No such artist."

    a = artist["artist"]
    similar = getsimilarartists(api_key, text)
    tags = getartisttags(api_key, text)

    out = f"{text} has {int(a['stats']['playcount']):,} plays and {int(a['stats']['listeners']):,} listeners."
    out += f" Similar artists include {similar}. Tags: ({tags})."

    return out


@hook.command("lastfmcompare", "compare", "lc")
def lastfmcompare(text: str, nick, bot: AbstractBot) -> str:
    """<user1> [user2] - displays the now playing (or last played) track of LastFM user [user]"""
    api_key = bot.config_manager.get_api_key("lastfm")
    if not api_key:
        return "error: no api key set"

    if not text:
        return "please specify a lastfm username to compare"

    users = text.split(None, 2)
    user1 = users.pop(0)

    if users:
        user2 = users.pop(0)
    else:
        user2 = user1
        user1 = nick

    if user2_check := get_account(user2):
        user2 = user2_check

    if user1_check := get_account(user1):
        user1 = user1_check

    data, err = api_request(
        api_key,
        "tasteometer.compare",
        type1="user",
        value1=user1,
        type2="user",
        value2=user2,
    )
    if err:
        return err

    score = float(data["comparison"]["result"]["score"])
    score = float(f"{score * 100:.3f}")
    if score == 0:
        return f"{format_user(user2)} and {format_user(user1)} have no common listening history."

    levels = (
        ("Super", 95),
        ("Very High", 80),
        ("High", 60),
        ("Medium", 40),
        ("Low", 10),
        # Everything is > -math.inf so this acts as an `else:`
        ("Very Low", -math.inf),
    )
    level = ""
    for name, threshold in levels:
        if score > threshold:
            level = name
            break

    artists: list[Any] = []
    if isinstance(data["comparison"]["result"]["artists"]["artist"], list):
        artists = data["comparison"]["result"]["artists"]["artist"]
    elif "artist" in data["comparison"]["result"]["artists"]:
        artists = [data["comparison"]["result"]["artists"]["artist"]]

    artists = [artist["name"] for artist in artists]

    artist_string = (
        f"\x02In Common:\x02 {', '.join(artists)}" if artists else ""
    )

    return f"Musical compatibility between \x02{format_user(user1)}\x02 and \x02{format_user(user2)}\x02: {level} (\x02{score}%\x02) {artist_string}"


@hook.command("ltop", "ltt", autohelp=False)
def toptrack(text: str, nick, bot: AbstractBot) -> str:
    """[username] - Grabs a list of the top tracks for a last.fm username"""
    res = check_key_and_user(bot, nick, text)
    if res[1] is not None:
        return res[1]

    username, api_key = res[0]

    data, err = api_request(
        api_key, "user.gettoptracks", user=username, limit=5
    )
    if err:
        return err

    songs = data["toptracks"]["track"][:5]
    out = f"{format_user(username)}'s favorite songs: "
    for song in songs:
        track_name = song["name"]
        artist_name = song["artist"]["name"]
        play_count = song["playcount"]
        out += f"{track_name} by {artist_name} listened to {int(play_count):,} times. "

    return out


@hook.command("lta", "topartist", autohelp=False)
def topartists(text: str, nick, bot: AbstractBot) -> str:
    """[username] - Grabs a list of the top artists for a last.fm username. You can set your lastfm username with
    .l username"""
    return _topartists(bot, text, nick)


@hook.command("ltw", "topweek", autohelp=False)
def topweek(text: str, nick, bot: AbstractBot) -> str:
    """[username] - Grabs a list of the top artists in the last week for a last.fm username. You can set your lastfm
    username with .l username"""
    return _topartists(bot, text, nick, "7day")


@hook.command("ltm", "topmonth", autohelp=False)
def topmonth(text: str, nick, bot: AbstractBot) -> str:
    """[username] - Grabs a list of the top artists in the last month for a last.fm username. You can set your lastfm
    username with .l username"""
    return _topartists(bot, text, nick, "1month")


@hook.command("lty", "topyear", autohelp=False)
def topall(text: str, nick, bot: AbstractBot) -> str:
    """[username] - Grabs a list of the top artists in the last year for a last.fm username. You can set your lastfm
    username with .l username"""
    return _topartists(bot, text, nick, "1year")
