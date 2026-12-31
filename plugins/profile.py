from __future__ import annotations

import random
import re
import string
from collections import defaultdict
from typing import TYPE_CHECKING, final

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.orm import Mapped, mapped_column

from cloudbot import hook
from cloudbot.util import database
from cloudbot.util.pager import CommandPager, paginated_list

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.event_functions import EventNotice

category_re = r"[A-Za-z0-9]+"
data_re = re.compile(rf"({category_re})\s(.+)")

# borrowed pagination code from grab.py
cat_pages: dict[str, dict[str, CommandPager]] = defaultdict(dict)
confirm_keys: dict[str, dict[str, str]] = defaultdict(dict)


@final
class Profile(database.Base):
    __tablename__ = "profile"

    chan: Mapped[str] = mapped_column(primary_key=True)
    nick: Mapped[str] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(primary_key=True)
    text: Mapped[str]


profile_cache: dict[str, dict[str, dict[str, str]]] = {}


@hook.on_start()
def load_cache(db: Session) -> None:
    new_cache = profile_cache.copy()
    new_cache.clear()
    for row in db.scalars(select(Profile).order_by(Profile.category)):
        nick = row.nick.casefold()
        cat = row.category.casefold()
        chan = row.chan.casefold()
        new_cache.setdefault(chan, {}).setdefault(nick, {})[cat] = row.text

    profile_cache.clear()
    profile_cache.update(new_cache)


def format_profile(nick: str, category: str, text: str) -> str:
    # Add zwsp to avoid pinging users
    nick = f"{nick[0]}\u200b{nick[1:]}"
    return f"{nick}->{category}: {text}"


# modified from grab.py
@hook.command("moreprofile", autohelp=False)
def moreprofile(text: str, chan: str, nick: str, notice: EventNotice) -> None:
    """[page] - If a category search has lots of results the results are paginated. If the most recent search is
    paginated the pages are stored for retrieval. If no argument is given the next page will be returned else a page
    number can be specified."""
    chan_pages = cat_pages[chan.casefold()]
    pages = chan_pages.get(nick.casefold())
    if not pages:
        notice("There are no category pages to show.")
        return

    page = pages.handle_lookup(text)
    for line in page:
        notice(line)


@hook.command()
def profile(text: str, chan: str, notice: EventNotice, nick: str) -> str | None:
    """<nick> [category] - Returns a user's saved profile data from \"<category>\", or lists all available profile
    categories for the user if no category specified"""
    chan_cf = chan.casefold()
    nick_cf = nick.casefold()

    # Check if we are in a PM with the user
    if nick_cf == chan_cf:
        return "Profile data not available outside of channels"

    chan_profiles = profile_cache.get(chan_cf, {})

    # Split the text in to the nick and requested category
    unpck = text.split(None, 1)
    pnick = unpck.pop(0)
    pnick_cf = pnick.casefold()
    user_profile = chan_profiles.get(pnick_cf, {})
    if not user_profile:
        notice(f"User {pnick} has no profile data saved in this channel")
        return None

    # Check if the caller specified a profile category, if not, send a NOTICE with the users registered categories
    if not unpck:
        cats = list(user_profile.keys())

        pager = paginated_list(cats, ", ", pager_cls=CommandPager)
        cat_pages[chan_cf][nick_cf] = pager
        page = pager.next()
        if page is None:
            notice("No results")
            return None

        page[0] = f"Categories: {page[0]}"
        if len(pager) > 1:
            page[-1] += " .moreprofile"

        for line in page:
            notice(line)

        return None

    category = unpck.pop(0)
    cat_cf = category.casefold()
    if cat_cf not in user_profile:
        notice(
            f"User {pnick} has no profile data for category {category} in this channel"
        )
        return None

    content = user_profile[cat_cf]
    return format_profile(pnick, category, content)


@hook.command()
def profileadd(
    text: str, chan: str, nick: str, notice: EventNotice, db: Session
) -> str | None:
    """<category> <content> - Adds data to your profile in the current channel under \"<category>\"."""
    if nick.casefold() == chan.casefold():
        return "Profile data can not be set outside of channels"

    match = data_re.match(text)

    if not match:
        notice("Invalid data")
        return None

    chan_profiles = profile_cache.get(chan.casefold(), {})
    user_profile = chan_profiles.get(nick.casefold(), {})
    cat, data = match.groups()
    if cat.casefold() not in user_profile:
        db.execute(
            insert(Profile).values(
                chan=chan.casefold(),
                nick=nick.casefold(),
                category=cat.casefold(),
                text=data,
            )
        )
        db.commit()
        load_cache(db)
        return f"Created new profile category {cat}"

    db.execute(
        update(Profile)
        .values(text=data)
        .where(
            and_(
                Profile.nick == nick.casefold(),
                Profile.chan == chan.casefold(),
                Profile.category == cat.casefold(),
            )
        )
    )
    db.commit()
    load_cache(db)
    return f"Updated profile category {cat}"


@hook.command()
def profiledel(
    nick: str, chan: str, text: str, notice: EventNotice, db: Session
) -> str | None:
    """<category> - Deletes \"<category>\" from a user's profile"""
    if nick.casefold() == chan.casefold():
        return "Profile data can not be set outside of channels"

    category = text.split(maxsplit=1)[0]

    chan_profiles = profile_cache.get(chan.casefold(), {})
    user_profile = chan_profiles.get(nick.casefold(), {})
    if category.casefold() not in user_profile:
        notice("That category does not exist in your profile")
        return None

    db.execute(
        delete(Profile).where(
            and_(
                Profile.nick == nick.casefold(),
                Profile.chan == chan.casefold(),
                Profile.category == category.casefold(),
            )
        )
    )
    db.commit()
    load_cache(db)
    return f"Deleted profile category {category}"


@hook.command(autohelp=False)
def profileclear(
    nick: str, chan: str, text: str, notice: EventNotice, db: Session
) -> str | None:
    """[key] - Clears all of your profile data in the current channel"""
    if nick.casefold() == chan.casefold():
        return "Profile data can not be set outside of channels"

    if text:
        if (
            nick.casefold() in confirm_keys[chan.casefold()]
            and text == confirm_keys[chan.casefold()][nick.casefold()]
        ):
            del confirm_keys[chan.casefold()][nick.casefold()]
            db.execute(
                delete(Profile).where(
                    and_(
                        Profile.nick == nick.casefold(),
                        Profile.chan == chan.casefold(),
                    )
                )
            )
            db.commit()
            load_cache(db)
            return f"Profile data cleared for {nick}."

        notice("Invalid confirm key")
        return None

    key = "".join(
        random.choice(string.ascii_letters + string.digits) for _ in range(10)
    )
    confirm_keys[chan.casefold()][nick.casefold()] = key
    notice(
        f'Are you sure you want to clear all of your profile data in {chan}? use ".profileclear {key}" to confirm'
    )
    return None
