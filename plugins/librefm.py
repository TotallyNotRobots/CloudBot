from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, final

import requests
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Mapped, mapped_column

from cloudbot import hook
from cloudbot.util import database, timeformat, web

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.event import CommandEvent

api_url = "https://libre.fm/2.0/?format=json"

# Some of the libre.fm API calls do not have equivalent last.fm calls.
unsupported_msg = "This feature is not supported in the libre.fm API"


@final
class LibrefmAccount(database.Base):
    __tablename__ = "librefm"

    nick: Mapped[str] = mapped_column(primary_key=True)
    acc: Mapped[str | None]


last_cache: list[tuple[str, str]] = []


def api_request(method, **params):
    params.update(method=method)
    request = requests.get(api_url, params=params)

    if request.status_code != requests.codes.ok:
        return None, f"Failed to fetch info ({request.status_code})"

    response = request.json()
    return response, None


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache: list[tuple[str, str]] = [
        (row.nick, row.acc)
        for row in db.scalars(select(LibrefmAccount))
        if row.acc is not None
    ]

    last_cache.clear()
    last_cache.extend(new_cache)


def get_account(nick):
    """looks in last_cache for the libre.fm account name"""
    last_account = [row[1] for row in last_cache if nick.lower() == row[0]]
    if not last_account:
        return None

    return last_account[0]


@hook.command("librefm", "librelast", "librenp", autohelp=False)
def librefm(
    text: str, nick: str, db: Session, event: CommandEvent
) -> str | None:
    """[user] [dontsave] - displays the now playing (or last played) track of libre.fm user [user]"""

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

    response, err = api_request("user.getrecenttracks", user=user, limit=1)
    if err:
        return err

    if "error" in response:
        # return "libre.fm Error: {}.".format(response["message"])
        return f"libre.fm Error: {response['error']['#text']} Code: {response['error']['code']}."

    if (
        "track" not in response["recenttracks"]
        or not response["recenttracks"]["track"]
    ):
        return f'No recent tracks for user "{user}" found.'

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
            return None

    elif isinstance(tracks, dict):
        track = tracks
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
    tags = getartisttags(artist)

    out = f'{user} {status} "{title}"'
    if artist:
        out += f" by \x02{artist}\x0f"

    if album:
        out += f" from the album \x02{album}\x0f"

    if url := web.try_shorten(track["url"]):
        out += f" {url}"

    out += f" ({tags})"

    # append ending based on what type it was
    out += ending

    if text and not dontsave:
        res = db.execute(
            update(LibrefmAccount)
            .values(acc=user)
            .where(LibrefmAccount.nick == nick.lower())
        )
        if res.rowcount <= 0:  # pyrefly: ignore[missing-attribute] # TODO: replace with more reliable upsert
            db.execute(
                insert(LibrefmAccount).values(nick=nick.lower(), acc=user)
            )

        db.commit()
        load_cache(db)

    return out


def getartisttags(artist) -> str:
    tags, err = api_request("artist.getTopTags", artist=artist)
    if err:
        return f"error returning tags ({err})"

    try:
        tag = tags["toptags"]["tag"]
    except LookupError:
        return "no tags"

    if isinstance(tag, dict):
        tag_list = tag["name"]
    elif isinstance(tag, list):
        tag_list: list[str] = []
        for item in tag:
            tag_list.append(item["name"])
    else:
        return "error returning tags"

    if isinstance(tag_list, list):
        tag_list = tag_list[0:4]
        return ", ".join(tag_list)

    return tag_list


@hook.command("libreplays")
def getuserartistplaycount() -> str:
    """- This command is not supported in the libre.fm API"""
    return unsupported_msg


@hook.command("libreband", "librela")
def displaybandinfo(text: str) -> str:
    """<artist> - displays information about <artist>."""
    artist, err = getartistinfo(text)
    if err:
        return err

    if "error" in artist:
        return "No such artist."

    a = artist["artist"]
    summary = a["bio"]["summary"]
    tags = getartisttags(a["name"])

    url = web.try_shorten(a["url"])

    out = f"{a['name']}: "
    out += summary or "No artist summary listed."
    out += f" {url}"
    out += f" ({tags})"

    return out


def getartistinfo(artist, user=""):
    params: dict[str, str] = {}
    if user:
        params["username"] = user

    return api_request("artist.getInfo", artist=artist, autocorrect=1, **params)


@hook.command("librecompare", "librelc")
def librefmcompare() -> str:
    """- This command is not supported in the libre.fm API"""
    return unsupported_msg


@hook.command(
    "libretoptrack", "libretoptracks", "libretop", "librett", autohelp=False
)
def toptrack(text: str, nick) -> str:
    """[username] - Grabs a list of the top tracks for a libre.fm username"""
    if text:
        username = get_account(text)
        if not username:
            username = text
    else:
        username = get_account(nick)

    if not username:
        return "No librefm username specified and no librefm username is set in the database."

    data, err = api_request("user.gettoptracks", user=username, limit=5)
    if err:
        return err

    if "error" in data:
        return f"Error: {data['message']}."

    out = f"{username}'s favorite songs: "
    for r in range(min(5, len(data["toptracks"]["track"]))):
        track_name = data["toptracks"]["track"][r]["name"]
        artist_name = data["toptracks"]["track"][r]["artist"]["name"]
        play_count = data["toptracks"]["track"][r]["playcount"]
        out += f"{track_name} by {artist_name} listened to {int(play_count):,} times. "

    return out


@hook.command("libretopartists", "libreta", autohelp=False)
def libretopartists(text: str, nick) -> str:
    """[username] - Grabs a list of the top artists for a libre.fm username. You can set your libre.fm username
    with .librefm username"""
    if text:
        username = get_account(text)
        if not username:
            username = text
    else:
        username = get_account(nick)

    if not username:
        return "No libre.fm username specified and no libre.fm username is set in the database."

    data, err = api_request("user.gettopartists", user=username, limit=5)
    if err:
        return err

    if "error" in data:
        return f"Error: {data['message']}."

    out = f"{username}'s favorite artists: "
    for r in range(5):
        artist_name = data["topartists"]["artist"][r]["name"]
        play_count = data["topartists"]["artist"][r]["playcount"]
        out += f"{artist_name} listened to {int(play_count):,} times. "

    return out


@hook.command("libreltw", "libretopweek", autohelp=False)
def topweek(text: str, nick) -> str:
    """[username] - Grabs a list of the top artists in the last week for a libre.fm username. You can set your
    librefm username with .l username"""
    return topartists(text, nick, "7day")


@hook.command("libreltm", "libretopmonth", autohelp=False)
def topmonth(text: str, nick) -> str:
    """[username] - Grabs a list of the top artists in the last month for a libre.fm username. You can set your
    librefm username with .l username"""
    return topartists(text, nick, "1month")


@hook.command("librelibrelta", "libretopall", autohelp=False)
def topall(text: str, nick) -> str:
    """[username] - Grabs a list of the top artists in the last year for a libre.fm username. You can set your
    librefm username with .l username"""
    return topartists(text, nick, "12month")


def topartists(text: str, nick, period) -> str:
    if text:
        username = get_account(text)
        if not username:
            username = text
    else:
        username = get_account(nick)

    if not username:
        return "No librefm username specified and no librefm username is set in the database."

    data, err = api_request(
        "user.gettopartists", user=username, period=period, limit=10
    )

    if err:
        return err

    if "error" in data:
        return f"Error: {data['message']}."

    if len(data["topartists"]["artist"]) < 10:
        range_count = len(data["topartists"]["artist"])
    else:
        range_count = 10

    out = f"{username}'s favorite artists: "
    for r in range(range_count):
        artist_name = data["topartists"]["artist"][r]["name"]
        play_count = data["topartists"]["artist"][r]["playcount"]
        out += f"{artist_name} [{int(play_count):,}] "

    return out
