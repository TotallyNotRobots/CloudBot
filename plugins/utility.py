"""
utility.py

Provides a number of simple commands for working with strings.

Created By:
    - Luke Rogers <https://github.com/lukeroge>
    - Dabo Ross <https://github.com/daboross>

Special Thanks:
    - Fletcher Boyd <https://github.com/thenoodle68>

License: GPL v3
"""

from __future__ import annotations

import base64
import binascii
import codecs
import collections
import hashlib
import json
import random
import re
import urllib.parse
from typing import TYPE_CHECKING

from typing_extensions import Protocol, TypeVar

from cloudbot import hook
from cloudbot.util import colors, formatting, web

if TYPE_CHECKING:
    from collections.abc import Iterable

    from cloudbot.bot import AbstractBot
    from cloudbot.event_functions import EventNotice

COLORS = collections.OrderedDict(
    [
        ("red", "\x0304"),
        ("orange", "\x0307"),
        ("yellow", "\x0308"),
        ("green", "\x0309"),
        ("cyan", "\x0303"),
        ("ltblue", "\x0310"),
        ("rylblue", "\x0312"),
        ("blue", "\x0302"),
        ("magenta", "\x0306"),
        ("pink", "\x0313"),
        ("maroon", "\x0305"),
    ]
)

leet_text: dict[str, list[str]] = {}

# helper functions

strip_re = re.compile(r"[\u0003\u0002\u001F\u000F](?:,?\d{1,2}(?:,\d{1,2})?)?")


def strip(string: str) -> str:
    return strip_re.sub("", string)


_K_co = TypeVar("_K_co", covariant=True)
_V_co = TypeVar("_V_co", covariant=True)


class SupportsItems(Protocol[_K_co, _V_co]):
    def items(self) -> Iterable[tuple[_K_co, _V_co]]: ...


def translate(text: str, dic: SupportsItems[str, str]) -> str:
    for i, j in dic.items():
        text = text.replace(i, j)

    return text


# on_start


@hook.on_start()
def load_text(bot: AbstractBot) -> None:
    leet_text.clear()
    with (bot.data_path / "leet.json").open(encoding="utf-8") as f:
        leet_text.update(json.load(f))


# misc


@hook.command("qrcode", "qr")
def qrcode(text: str) -> str:
    """<link> - returns a link to a QR code image for <link>"""

    args = {
        "cht": "qr",  # chart type (QR)
        "chs": "200x200",  # dimensions
        "chl": text,  # data
    }

    argstring = urllib.parse.urlencode(args)

    link = f"http://chart.googleapis.com/chart?{argstring}"
    return web.try_shorten(link)


# basic text tools


@hook.command("capitalize", "capitalise")
def capitalize(text: str) -> str:
    """<string> - Capitalizes <string>."""
    return ". ".join([sentence.capitalize() for sentence in text.split(". ")])


@hook.command()
def upper(text: str) -> str:
    """<string> - Convert string to uppercase."""
    return text.upper()


@hook.command()
def lower(text: str) -> str:
    """<string> - Convert string to lowercase."""
    return text.lower()


@hook.command()
def titlecase(text: str) -> str:
    """<string> - Convert string to title case."""
    return text.title()


@hook.command()
def swapcase(text: str) -> str:
    """<string> - Swaps the capitalization of <string>."""
    return text.swapcase()


HALFWIDTH_TO_FULLWIDTH = str.maketrans(
    '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ!"#$%&()*+,-./:;<=>?@[]^_`{|}~ ',
    "\uff10\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff41\uff42\uff43\uff44\uff45\uff46\uff47\uff48\uff49\uff4a\uff4b\uff4c\uff4d\uff4e\uff4f\uff50\uff51\uff52\uff53\uff54\uff55\uff56\uff57\uff58\uff59\uff5a\uff21\uff22\uff23\uff24\uff25\uff26\uff27\uff28\uff29\uff2a\uff2b\uff2c\uff2d\uff2e\uff2f\uff30\uff31\uff32\uff33\uff34\uff35\uff36\uff37\uff38\uff39\uff3a\uff01\u309b\uff03\uff04\uff05\uff06\uff08\uff09\uff0a\uff0b\u3001\u30fc\u3002\uff0f\uff1a\uff1b\u3008\uff1d\u3009\uff1f\uff20\uff3b\uff3d\uff3e\uff3f\u2018\uff5b\uff5c\uff5d\uff5e\u3000",
)


@hook.command("aesthetic", "vapor", "fw")
def fullwidth(text: str) -> str:
    """<string> - Converts <string> to full width characters."""

    return text.translate(HALFWIDTH_TO_FULLWIDTH)


# encoding


@hook.command("rot13")
def rot13_encode(text: str) -> str:
    """<string> - Encode <string> with rot13."""
    return codecs.encode(text, "rot13")


@hook.command("base64")
def base64_encode(text: str) -> str:
    """<string> - Encode <string> with base64."""
    return base64.b64encode(text.encode()).decode()


@hook.command("debase64", "unbase64")
def base64_decode(text: str, notice: EventNotice) -> str | None:
    """<string> - Decode <string> with base64."""
    try:
        decoded = base64.b64decode(text.encode()).decode(errors="ignore")
    except binascii.Error:
        notice(f"Invalid base64 string '{text}'")
        return None

    if repr(decoded)[1:-1] != decoded:
        return f"Non printable characters detected in output, escaped output: {decoded!r}"

    return decoded


@hook.command("isbase64", "checkbase64")
def base64_check(text: str) -> str:
    """<string> - Checks if <string> is a valid base64 encoded string"""
    try:
        base64.b64decode(text.encode())
    except binascii.Error:
        return f"'{text}' is not a valid base64 encoded string"
    else:
        return f"'{text}' is a valid base64 encoded string"


@hook.command()
def unescape(text: str) -> str:
    """<string> - Unicode unescapes <string>."""
    return " ".join(codecs.decode(text, "unicode_escape").splitlines())


@hook.command()
def escape(text: str) -> str:
    """<string> - Unicode escapes <string>."""
    return " ".join(codecs.encode(text, "unicode_escape").decode().splitlines())


# length


@hook.command()
def length(text: str) -> str:
    """<string> - Gets the length of <string>"""
    return f"The length of that string is {len(text)} characters."


# reverse


@hook.command()
def reverse(text: str) -> str:
    """<string> - Reverses <string>."""
    return text[::-1]


# hashing
_hashers = {"md5": hashlib.md5, "sha1": hashlib.sha1, "sha256": hashlib.sha256}


def _make_hash(hash_type: str, text: str) -> str:
    return (
        f"{hash_type}: {_hashers[hash_type](text.encode('utf-8')).hexdigest()}"
    )


@hook.command("hash")
def hash_command(text: str) -> str:
    """<string> - Returns hashes of <string>."""
    return ", ".join(_make_hash(x, text) for x in ["md5", "sha1", "sha256"])


# novelty


@hook.command()
def munge(text: str) -> str:
    """<text> - Munges up <text>."""
    return formatting.munge(text)


@hook.command()
def leet(text: str) -> str:
    """<text> - Makes <text> more 1337h4x0rz."""
    return "".join(
        random.choice(leet_text[ch]) if ch.isalpha() else ch
        for ch in text.lower()
    )


# Based on plugin by FurCode - <https://github.com/FurCode/RoboCop2>
@hook.command()
def derpify(text: str) -> str:
    """<text> - returns some amusing responses from your input."""
    string = text.upper()
    pick_the = random.choice(["TEH", "DA"])  # codespell:ignore teh
    pick_e = random.choice(["E", "3", "A"])
    pick_qt = random.choice(["?!?!??", "???!!!!??", "?!??!?", "?!?!?!???"])
    pick_ex = random.choice(
        ["1111!11", "1!11", "!!1!", "1!!!!111", "!1!111!1", "!11!111"]
    )
    pick_end = random.choice(["", "OMG", "LOL", "WTF", "WTF LOL", "OMG LOL"])
    rules = {
        "YOU'RE": "UR",
        "YOUR": "UR",
        "YOU": "U",
        "WHAT THE HECK": "WTH",  # codespell:ignore wth
        "WHAT THE HELL": "WTH",  # codespell:ignore wth
        "WHAT THE FUCK": "WTF",
        "WHAT THE": "WT",
        "WHAT": "WUT",
        "ARE": "R",
        "WHY": "Y",
        "BE RIGHT BACK": "BRB",
        "BECAUSE": "B/C",
        "OH MY GOD": "OMG",
        "O": "OH",
        "THE": pick_the,
        "TOO": "2",
        "TO": "2",
        "BE": "B",
        "CK": "K",
        "ING": "NG",
        "PLEASE": "PLS",
        "SEE YOU": "CYA",
        "SEE YA": "CYA",
        "SCHOOL": "SKOOL",  # codespell:ignore skool
        "AM": "M",
        "AM GOING TO": "IAM GOING TO",
        "THAT": "DAT",
        "ICK": "IK",
        "LIKE": "LIEK",  # codespell:ignore liek
        "HELP": "HALP",  # codespell:ignore halp
        "KE": "EK",
        "E": pick_e,
        "!": pick_ex,
        "?": pick_qt,
    }
    return f"{translate(string, rules)} {pick_end}"


# colors
@hook.command()
def color_parse(text: str) -> str:
    """<text> - Parse colors and formatting in <text> using $(thing) syntax"""
    return colors.parse(text)


# colors - based on code by Reece Selwood - <https://github.com/hitzler/homero>
@hook.command()
def rainbow(text: str) -> str:
    """<text> - Gives <text> rainbow colors."""
    text = strip(text)
    col = list(COLORS.items())
    out = ""
    l = len(COLORS)
    for i, t in enumerate(text):
        if t == " ":
            out += t
        else:
            out += col[i % l][1] + t

    return out


@hook.command()
def wrainbow(text: str) -> str:
    """<text> - Gives each word in <text> rainbow colors."""
    col = list(COLORS.items())
    l = len(COLORS)

    return " ".join(
        col[i % l][1] + t for i, t in enumerate(strip(text).split(" "))
    )


@hook.command()
def usa(text: str) -> str:
    """<text> - Makes <text> more patriotic."""
    text = strip(text)
    c = [COLORS["red"], "\x0300", COLORS["blue"]]
    l = len(c)
    out = ""
    for i, t in enumerate(text):
        out += c[i % l] + t

    return out


_SUPERSCRIPT = str.maketrans(
    "abcdefghijklmnoprstuvwxyzABDEGHIJKLMNOPRTUVW0123456789+-=()",
    "\u1d43\u1d47\u1d9c\u1d48\u1d49\u1da0\u1d4d\u02b0\u2071\u02b2\u1d4f\u02e1\u1d50\u207f\u1d52\u1d56\u02b3\u02e2\u1d57\u1d58\u1d5b\u02b7\u02e3\u02b8\u1dbb\u1d2c\u1d2e\u1d30\u1d31\u1d33\u1d34\u1d35\u1d36\u1d37\u1d38\u1d39\u1d3a\u1d3c\u1d3e\u1d3f\u1d40\u1d41\u2c7d\u1d42\u2070\xb9\xb2\xb3\u2074\u2075\u2076\u2077\u2078\u2079\u207a\u207b\u207c\u207d\u207e",
)


@hook.command()
def superscript(text: str) -> str:
    """<text> - Makes <text> superscript."""
    return text.translate(_SUPERSCRIPT)
