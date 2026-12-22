# Plugin by Infinity - <https://github.com/infinitylabs/UguuBot>
from __future__ import annotations

from typing import TYPE_CHECKING, Literal, final

import requests
from sqlalchemy import select
from sqlalchemy.orm import Mapped, Session, mapped_column
from yarl import URL

from cloudbot import hook
from cloudbot.util import colors, database
from cloudbot.util.http import parse_soup

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event import CommandEvent


@final
class HoroscopeSign(database.Base):
    __tablename__ = "horoscope"

    nick: Mapped[str] = mapped_column(primary_key=True)
    sign: Mapped[str | None]


BASE_URL = URL("http://www.horoscope.com/us/horoscopes/general/")
DAILY_URL = BASE_URL / "horoscope-general-daily-today.aspx"

SIGN_MAP = {
    "aries": "1",
    "taurus": "2",
    "gemini": "3",
    "cancer": "4",
    "leo": "5",
    "virgo": "6",
    "libra": "7",
    "scorpio": "8",
    "sagittarius": "9",
    "capricorn": "10",
    "aquarius": "11",
    "pisces": "12",
}


def get_sign(db: Session, nick: str) -> str | None:
    return db.scalar(
        select(HoroscopeSign.sign).where(HoroscopeSign.nick == nick.lower())
    )


def set_sign(db: Session, nick: str, sign: str) -> None:
    db.merge(HoroscopeSign(nick=nick.lower(), sign=sign.lower()))
    db.commit()


def parse_input(text: str) -> tuple[str, bool] | tuple[None, Literal[False]]:
    """
    >>> parse_input("")
    (None, False)
    >>> parse_input("aries")
    ('aries', False)
    >>> parse_input("aries dontsave")
    ('aries', True)
    """
    if not text:
        return None, False

    args = text.split()
    sign = args.pop(0)

    dontsave = "dontsave" in args

    return sign, dontsave


def parse_or_lookup(
    text: str, db: Session, nick: str, event: CommandEvent
) -> tuple[str, bool] | tuple[None, None]:
    sign, dontsave = parse_input(text)

    if not sign:
        sign = get_sign(db, nick)
        if not sign:
            event.notice_doc()
            return None, None

        sign = sign.strip().lower()

    if sign not in SIGN_MAP:
        event.notice(f"Unknown sign: {sign}")
        return None, None

    return sign, dontsave


class HoroscopeParseError(Exception):
    def __init__(self, msg: str, content: str) -> None:
        super().__init__(msg)
        self.content = content


def parse_page(content: str) -> str:
    """Parse the horoscope page

    >>> parse_page("")
    Traceback (most recent call last):
        [...]
    plugins.horoscope.HoroscopeParseError: Unable to parse horoscope
    >>> parse_page('<div class="main-horoscope"><div>hello world</div></div>')
    Traceback (most recent call last):
        [...]
    plugins.horoscope.HoroscopeParseError: Unable to parse horoscope
    >>> parse_page('<div class="main-horoscope"><p>hello world</p></div>')
    'hello world'
    """
    soup = parse_soup(content)
    container = soup.find("div", class_="main-horoscope")
    if not container:
        raise HoroscopeParseError("Unable to parse horoscope", content)

    para = container.p
    if not para:
        raise HoroscopeParseError("Unable to parse horoscope", content)

    return para.text


@hook.command(autohelp=False)
def horoscope(
    text: str, db: Session, bot: AbstractBot, nick: str, event: CommandEvent
) -> None:
    """[sign] - get your horoscope"""

    headers = {"User-Agent": bot.user_agent}

    sign, dontsave = parse_or_lookup(text, db, nick, event)

    if not sign:
        return

    params = {"sign": SIGN_MAP[sign]}

    try:
        with requests.get(
            str(DAILY_URL), params=params, headers=headers
        ) as request:
            request.raise_for_status()
    except (
        requests.exceptions.HTTPError,
        requests.exceptions.ConnectionError,
    ) as e:
        event.reply(f"Could not get horoscope: {e}. URL Error")
        raise

    try:
        horoscope_text = parse_page(request.text)
    except HoroscopeParseError:
        event.reply("Unable to parse horoscope posting")
        raise

    result = colors.parse("$(b){}$(b) {}").format(sign, horoscope_text)

    if text and not dontsave:
        set_sign(db, nick, sign)

    event.message(result)
