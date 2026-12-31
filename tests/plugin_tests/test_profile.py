from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from cloudbot.event import CommandEvent, Event
from plugins import profile
from tests.util import HookResult, wrap_hook_response

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB

FORMATTED_MESSAGE = "\U0001f600 \xfcber https://example.com/?q=1&b=%20 \x02bold\x02 \x0304red\x03"


@pytest.fixture(autouse=True)
def clear_state() -> Generator[None]:
    def clear() -> None:
        profile.profile_cache.clear()
        profile.cat_pages.clear()
        profile.confirm_keys.clear()

    clear()
    yield
    clear()


@pytest.fixture(autouse=True)
def profile_table(mock_db: MockDB) -> None:
    mock_db.create_table(profile.Profile)


def add_profiles(mock_db: MockDB, *rows: tuple[str, str, str, str]) -> None:
    for chan, nick, category, text in rows:
        mock_db.add_row(
            profile.Profile, chan=chan, nick=nick, category=category, text=text
        )

    profile.load_cache(mock_db.session())


def run_command(
    mock_db: MockDB,
    mock_bot: MockBot,
    func: Callable[..., Any],
    text: str,
    *,
    nick: str = "nick",
    chan: str = "#chan",
) -> list[HookResult]:
    """Call a command using the values from an event, as the running bot does"""
    conn = MagicMock()
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot, conn=conn, nick=nick, channel=chan, hook=MagicMock()
        ),
        hook=MagicMock(),
        text=text,
        triggered_command=func.__name__,
        cmd_prefix=".",
    )
    event.db = mock_db.session()
    res = wrap_hook_response(func, event)
    assert conn.mock_calls == []
    return res


def notice(nick: str, text: str) -> HookResult:
    return HookResult("notice_or_pm", (nick, text))


class TestLoadCache:
    def test_ordered_by_category(self, mock_db: MockDB) -> None:
        add_profiles(
            mock_db,
            ("#chan", "nick", "foo", "1"),
            ("#chan", "nick", "bar", "2"),
        )
        assert list(profile.profile_cache["#chan"]["nick"].items()) == [
            ("bar", "2"),
            ("foo", "1"),
        ]

    def test_replaces_stale_entries(self, mock_db: MockDB) -> None:
        profile.profile_cache["#old"] = {"nick": {"foo": "bar"}}
        profile.load_cache(mock_db.session())
        assert profile.profile_cache == {}


class TestModel:
    def test_unique(self, mock_db: MockDB) -> None:
        row = ("#chan", "nick", "foo", "bar")
        add_profiles(mock_db, row)
        with pytest.raises(IntegrityError):
            add_profiles(mock_db, row)


class TestProfile:
    def test_private_message(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        res = run_command(
            mock_db, mock_bot, profile.profile, "nick", chan="Nick"
        )
        assert res == [
            ("return", "Profile data not available outside of channels")
        ]

    def test_unknown_user(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        res = run_command(mock_db, mock_bot, profile.profile, "Other")
        assert res == [
            notice(
                "nick", "User Other has no profile data saved in this channel"
            )
        ]

    def test_list_categories(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        add_profiles(
            mock_db,
            ("#chan", "other", "os", "Debian"),
            ("#chan", "other", "editor", "vim"),
        )
        res = run_command(
            mock_db, mock_bot, profile.profile, "OTHER", chan="#Chan"
        )
        assert res == [notice("nick", "Categories: editor, os")]

    def test_unknown_category(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        add_profiles(mock_db, ("#chan", "other", "os", "Debian"))
        res = run_command(mock_db, mock_bot, profile.profile, "other foo")
        assert res == [
            notice(
                "nick",
                "User other has no profile data for category foo in this channel",
            )
        ]

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("other os", "o\u200bther->os: Debian"),
            ("OTHER OS", "O\u200bTHER->OS: Debian"),
        ],
    )
    def test_view(
        self, mock_db: MockDB, mock_bot: MockBot, text: str, expected: str
    ) -> None:
        add_profiles(mock_db, ("#chan", "other", "os", "Debian"))
        res = run_command(
            mock_db, mock_bot, profile.profile, text, chan="#CHAN"
        )
        assert res == [("return", expected)]


class TestProfileAdd:
    def test_private_message(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        res = run_command(
            mock_db, mock_bot, profile.profileadd, "foo bar", chan="Nick"
        )
        assert res == [
            ("return", "Profile data can not be set outside of channels")
        ]
        assert mock_db.get_data(profile.Profile) == []

    @pytest.mark.parametrize("text", ["foo", "f-o bar", "foo "])
    def test_invalid(
        self, mock_db: MockDB, mock_bot: MockBot, text: str
    ) -> None:
        res = run_command(mock_db, mock_bot, profile.profileadd, text)
        assert res == [notice("nick", "Invalid data")]
        assert mock_db.get_data(profile.Profile) == []

    @pytest.mark.parametrize(
        ("nick", "chan", "text", "row"),
        [
            ("nick", "#chan", "foo bar", ("#chan", "nick", "foo", "bar")),
            (
                "LinuxDaemon",
                "#CloudBot",
                f"OS {FORMATTED_MESSAGE}",
                ("#cloudbot", "linuxdaemon", "os", FORMATTED_MESSAGE),
            ),
            (
                "Stra\xdfe",
                "#Stra\xdfe",
                "Editor vim  +  Tmux",
                ("#strasse", "strasse", "editor", "vim  +  Tmux"),
            ),
        ],
    )
    def test_create(
        self,
        mock_db: MockDB,
        mock_bot: MockBot,
        nick: str,
        chan: str,
        text: str,
        row: tuple[str, str, str, str],
    ) -> None:
        res = run_command(
            mock_db, mock_bot, profile.profileadd, text, nick=nick, chan=chan
        )
        category = text.split(maxsplit=1)[0]
        assert res == [("return", f"Created new profile category {category}")]
        assert mock_db.get_data(profile.Profile) == [row]
        chan_cf, nick_cf, cat_cf, data = row
        assert profile.profile_cache == {chan_cf: {nick_cf: {cat_cf: data}}}

    def test_update(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        others = [
            ("#chan", "nick", "bar", "text"),
            ("#chan", "other", "foo", "text"),
            ("#other", "nick", "foo", "text"),
        ]
        add_profiles(mock_db, ("#chan", "nick", "foo", "text"), *others)
        res = run_command(
            mock_db,
            mock_bot,
            profile.profileadd,
            "FOO new",
            nick="Nick",
            chan="#Chan",
        )
        assert res == [("return", "Updated profile category FOO")]
        assert sorted(mock_db.get_data(profile.Profile)) == sorted(
            [("#chan", "nick", "foo", "new"), *others]
        )
        assert profile.profile_cache["#chan"]["nick"]["foo"] == "new"


class TestProfileDelete:
    def test_private_message(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        res = run_command(
            mock_db, mock_bot, profile.profiledel, "foo", chan="Nick"
        )
        assert res == [
            ("return", "Profile data can not be set outside of channels")
        ]

    def test_unknown_category(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        res = run_command(mock_db, mock_bot, profile.profiledel, "foo")
        assert res == [
            notice("nick", "That category does not exist in your profile")
        ]

    def test_delete(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        others = [
            ("#chan", "nick", "bar", "text"),
            ("#chan", "other", "foo", "text"),
            ("#other", "nick", "foo", "text"),
        ]
        add_profiles(mock_db, ("#chan", "nick", "foo", "text"), *others)
        res = run_command(
            mock_db,
            mock_bot,
            profile.profiledel,
            "FOO",
            nick="Nick",
            chan="#Chan",
        )
        assert res == [("return", "Deleted profile category FOO")]
        assert sorted(mock_db.get_data(profile.Profile)) == others
        assert profile.profile_cache["#chan"]["nick"] == {"bar": "text"}


class TestProfileClear:
    def test_private_message(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        res = run_command(
            mock_db, mock_bot, profile.profileclear, "", chan="Nick"
        )
        assert res == [
            ("return", "Profile data can not be set outside of channels")
        ]

    def test_clear(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        """A key can be used regardless of the case of the nick and channel"""
        others = [
            ("#chan", "other", "foo", "text"),
            ("#other", "nick", "foo", "text"),
        ]
        add_profiles(
            mock_db,
            ("#chan", "nick", "foo", "text"),
            ("#chan", "nick", "bar", "thing"),
            *others,
        )

        res = run_command(
            mock_db,
            mock_bot,
            profile.profileclear,
            "",
            nick="Nick",
            chan="#Chan",
        )
        key = profile.confirm_keys["#chan"]["nick"]
        assert res == [
            notice(
                "Nick",
                f'Are you sure you want to clear all of your profile data in #Chan? use ".profileclear {key}" to confirm',
            )
        ]
        assert len(mock_db.get_data(profile.Profile)) == 4

        res = run_command(
            mock_db,
            mock_bot,
            profile.profileclear,
            key,
            nick="NICK",
            chan="#CHAN",
        )
        assert res == [("return", "Profile data cleared for NICK.")]
        assert sorted(mock_db.get_data(profile.Profile)) == others
        assert "nick" not in profile.profile_cache["#chan"]
        assert "nick" not in profile.confirm_keys["#chan"]

    @pytest.mark.parametrize("keys", [{}, {"nick": "abc"}, {"other": "wrong"}])
    def test_invalid_key(
        self, mock_db: MockDB, mock_bot: MockBot, keys: dict[str, str]
    ) -> None:
        row = ("#chan", "nick", "foo", "text")
        add_profiles(mock_db, row)
        profile.confirm_keys["#chan"].update(keys)
        res = run_command(mock_db, mock_bot, profile.profileclear, "wrong")
        assert res == [notice("nick", "Invalid confirm key")]
        assert mock_db.get_data(profile.Profile) == [row]
