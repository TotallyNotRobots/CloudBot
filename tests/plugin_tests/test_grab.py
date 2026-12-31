from __future__ import annotations

import datetime as dt
import time
from collections import deque
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from cloudbot.event import Event, EventType
from plugins import grab
from plugins.core import history
from tests.util import with_frozen_time
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.util.mock_bot import CloudBotLogCaptureFixture, MockBot
    from tests.util.mock_db import MockDB

FORMATTED_MESSAGE = "\U0001f600 \xfcber https://example.com/?q=1&b=%20 \x02bold\x02 \x0304red\x03"


@pytest.fixture(autouse=True)
def clear_state() -> Generator[None]:
    grab.grab_cache.clear()
    grab.search_pages.clear()
    yield
    grab.grab_cache.clear()
    grab.search_pages.clear()


@pytest.fixture
def grab_table(mock_db: MockDB) -> None:
    mock_db.create_table(grab.Grab)


def send_message(
    bot: MockBot,
    conn: MockClient,
    nick: str,
    content: str,
    *,
    chan: str = "#foo",
    event_type: EventType = EventType.message,
) -> None:
    """Record a message the same way the running bot does"""
    event = Event(
        bot=bot,
        conn=conn,
        hook=MagicMock(),
        event_type=event_type,
        nick=nick,
        channel=chan,
        content=content,
    )
    history.chat_tracker(event, conn)


@pytest.mark.usefixtures("grab_table")
class TestLoadCache:
    def test_ordered_by_time(self, mock_db: MockDB) -> None:
        now = dt.datetime(2026, 12, 31, 12)
        mock_db.add_all(
            [
                grab.Grab(name="foo", time=now, quote="newest", chan="#foo"),
                grab.Grab(
                    name="foo",
                    time=now - dt.timedelta(days=1),
                    quote="oldest",
                    chan="#foo",
                ),
            ]
        )

        grab.load_cache(mock_db.session())

        assert grab.grab_cache == {"#foo": {"foo": ["oldest", "newest"]}}

    def test_replaces_stale_entries(self, mock_db: MockDB) -> None:
        grab.grab_cache["#old"] = {"foo": ["bar"]}

        grab.load_cache(mock_db.session())

        assert grab.grab_cache == {}


@pytest.mark.usefixtures("grab_table")
class TestGrabAdd:
    def test_add(self, mock_db: MockDB) -> None:
        grab.grab_add("foo", 123.5, "foobar", "#foo", mock_db.session())

        assert mock_db.get_data(grab.Grab) == [
            ("foo", dt.datetime.fromtimestamp(123.5), "foobar", "#foo")
        ]
        assert grab.grab_cache == {"#foo": {"foo": ["foobar"]}}

    @pytest.mark.parametrize(
        ("nick", "chan", "stored_nick", "stored_chan"),
        [
            ("LinuxDaemon", "#CloudBot", "linuxdaemon", "#cloudbot"),
            ("[Foo]^", "##Foo", "[foo]^", "##foo"),
            ("Stra\xdfe", "#Stra\xdfe", "strasse", "#strasse"),
        ],
    )
    def test_casefolds(
        self,
        mock_db: MockDB,
        nick: str,
        chan: str,
        stored_nick: str,
        stored_chan: str,
    ) -> None:
        grab.grab_add(nick, 123.5, "FooBar", chan, mock_db.session())

        assert mock_db.get_data(grab.Grab) == [
            (
                stored_nick,
                dt.datetime.fromtimestamp(123.5),
                "FooBar",
                stored_chan,
            )
        ]

    def test_duplicate(self, mock_db: MockDB) -> None:
        db = mock_db.session()
        grab.grab_add("foo", 123.5, "foobar", "#foo", db)

        with pytest.raises(IntegrityError):
            grab.grab_add("Foo", 124.5, "foobar", "#Foo", db)


class TestCheckGrabs:
    @pytest.mark.parametrize(
        ("nick", "quote", "chan", "expected"),
        [
            ("foo", "bar", "#foo", True),
            ("FOO", "bar", "#FOO", True),
            ("foo", "BAR", "#foo", False),
            ("other", "bar", "#foo", False),
            ("foo", "bar", "#other", False),
        ],
    )
    def test_check(
        self, nick: str, quote: str, chan: str, expected: bool
    ) -> None:
        grab.grab_cache["#foo"] = {"foo": ["bar"]}
        assert grab.check_grabs(nick, quote, chan) is expected


@pytest.mark.usefixtures("grab_table")
class TestGrab:
    @pytest.mark.parametrize("text", ["foo", "FOO"])
    async def test_self(
        self, mock_db: MockDB, mock_bot: MockBot, text: str
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        res = grab.grab(text, "Foo", "#foo", mock_db.session(), conn)
        assert res == "Didn't your mother teach you not to grab yourself?"

    async def test_no_data(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient)
        res = grab.grab("bar", "foo", "#foo", mock_db.session(), conn)
        assert res == "I couldn't find anything from bar in recent history."

    async def test_empty_message(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        send_message(mock_bot, conn, "bar", "")
        res = grab.grab("bar", "foo", "#foo", mock_db.session(), conn)
        assert res == "I couldn't find anything from bar in recent history."

    @with_frozen_time()
    @pytest.mark.parametrize(
        ("event_type", "content", "stored"),
        [
            (EventType.message, FORMATTED_MESSAGE, FORMATTED_MESSAGE),
            (EventType.message, "* waves", "* waves"),
            (
                EventType.action,
                "waves at everyone",
                "\x01ACTION waves at everyone\x01",
            ),
        ],
    )
    async def test_success(
        self,
        mock_db: MockDB,
        mock_bot: MockBot,
        event_type: EventType,
        content: str,
        stored: str,
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        send_message(
            mock_bot, conn, "LinuxDaemon", content, event_type=event_type
        )

        res = grab.grab("LINUXDAEMON", "other", "#foo", mock_db.session(), conn)

        assert res == "the operation succeeded."
        assert mock_db.get_data(grab.Grab) == [
            (
                "linuxdaemon",
                dt.datetime.fromtimestamp(time.time()),
                stored,
                "#foo",
            )
        ]
        assert grab.grab_cache == {"#foo": {"linuxdaemon": [stored]}}

    async def test_latest_message(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        send_message(mock_bot, conn, "bar", "first")
        send_message(mock_bot, conn, "bar", "second")
        send_message(mock_bot, conn, "baz", "third")

        grab.grab("bar", "foo", "#foo", mock_db.session(), conn)

        assert grab.grab_cache == {"#foo": {"bar": ["second"]}}

    async def test_duplicate(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient)
        send_message(mock_bot, conn, "Bar", "foo bar baz")
        db = mock_db.session()
        grab.grab("bar", "foo", "#foo", db, conn)

        res = grab.grab("BAR", "foo", "#foo", db, conn)

        assert res == "I already have that quote from BAR in the database"
        assert len(mock_db.get_data(grab.Grab)) == 1

    async def test_duplicate_missing_from_cache(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        """The session must still work after the insert is rejected"""
        conn = await mock_bot.build_client(MockClient)
        send_message(mock_bot, conn, "bar", "foo bar baz")
        db = mock_db.session()
        grab.grab("bar", "foo", "#foo", db, conn)
        grab.grab_cache.clear()

        assert grab.grab("bar", "foo", "#foo", db, conn) == "Error occurred."
        assert len(db.scalars(select(grab.Grab)).all()) == 1


class TestGrabDatabaseError:
    async def test_missing_table(
        self,
        mock_db: MockDB,
        caplog_bot: CloudBotLogCaptureFixture,
        mock_bot: MockBot,
    ) -> None:
        chan = "#foo"
        conn = await mock_bot.build_client(MockClient)
        conn.history[chan] = deque([("bar", 1234, "foo bar baz")])
        res = grab.grab("bar", "foo", chan, mock_db.session(), conn)
        assert res == "Error occurred."
        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                20,
                "[testconn|permissions] Created permission manager for testconn.",
            ),
            ("cloudbot", 40, "Error occurred when grabbing bar in #foo"),
        ]


class TestFormatGrab:
    @pytest.mark.parametrize(
        ("nick", "quote", "out"),
        [
            ("foo", "bar baz", "<f\u200boo> bar baz"),
            ("foo", "\1ACTION bar baz\1", "* f\u200boo bar baz"),
        ],
    )
    def test_format(self, nick: str, quote: str, out: str) -> None:
        assert grab.format_grab(nick, quote) == out


class TestLastGrab:
    @pytest.mark.parametrize(
        "cache", [{}, {"#foo": {}}, {"#foo": {"bar": list[str]()}}]
    )
    def test_never_grabbed(
        self, cache: dict[str, dict[str, list[str]]]
    ) -> None:
        grab.grab_cache.update(cache)
        event = MagicMock()
        res = grab.lastgrab("bar", "#foo", event.message)
        assert res == "bar has never been grabbed."
        assert event.mock_calls == []

    def test_empty_quote(self) -> None:
        grab.grab_cache["#foo"] = {"bar": [""]}
        event = MagicMock()
        assert grab.lastgrab("bar", "#foo", event.message) is None
        assert event.mock_calls == []

    def test_latest(self) -> None:
        grab.grab_cache["#foo"] = {"bar": ["old", "bar baz"]}
        event = MagicMock()
        assert grab.lastgrab("bar", "#foo", event.message) is None
        assert event.mock_calls == [call.message("<b\u200bar> bar baz", "#foo")]

    def test_case_insensitive(self) -> None:
        grab.grab_cache["#foo"] = {"strasse": ["bar baz"]}
        event = MagicMock()
        assert grab.lastgrab("Stra\xdfe", "#FOO", event.message) is None
        assert event.mock_calls == [
            call.message("<S\u200btra\xdfe> bar baz", "#FOO")
        ]


class TestGrabRandom:
    @pytest.mark.parametrize("text", ["", "bar"])
    @pytest.mark.parametrize("cache", [{}, {"#foo": {"foo": list[str]()}}])
    def test_no_data(
        self, text: str, cache: dict[str, dict[str, list[str]]]
    ) -> None:
        grab.grab_cache.update(cache)
        event = MagicMock()
        res = grab.grabrandom(text, "#foo", event.message)
        assert res == "I couldn't find any grabs in #foo."
        assert event.mock_calls == []

    def test_no_text(self) -> None:
        grab.grab_cache["#foo"] = {"foo": ["bar baz"]}
        event = MagicMock()
        assert grab.grabrandom("", "#foo", event.message) is None
        assert event.mock_calls == [call.message("<f\u200boo> bar baz")]

    def test_case_insensitive(self) -> None:
        grab.grab_cache["#foo"] = {"foo": ["bar baz"], "other": ["thing"]}
        event = MagicMock()
        assert grab.grabrandom("FOO", "#FOO", event.message) is None
        assert event.mock_calls == [call.message("<F\u200bOO> bar baz")]


class TestGrabSearch:
    @pytest.mark.parametrize(
        ("text", "chan", "expected"),
        [
            ("bar", "#foo", ["<f\u200boo> Bar baz"]),
            ("foo", "#foo", ["<f\u200boo> Bar baz"]),
            ("FOO", "#FOO", ["<F\u200bOO> Bar baz"]),
            ("other", "#foo", "I couldn't find any matches for other."),
            ("foo", "#other", "I couldn't find any grabs in #other."),
        ],
    )
    async def test_search(
        self, mock_bot: MockBot, text: str, chan: str, expected: list[str] | str
    ) -> None:
        grab.grab_cache["#foo"] = {"foo": ["Bar baz"]}
        conn = await mock_bot.build_client(MockClient)
        assert grab.grabsearch(text, chan, conn) == expected


class TestMoreGrab:
    async def test_case_insensitive(self, mock_bot: MockBot) -> None:
        grab.grab_cache["#foo"] = {
            "foo": [f"quote {i} " * 10 for i in range(10)]
        }
        conn = await mock_bot.build_client(MockClient, name="TestConn")

        first_page = grab.grabsearch("foo", "#Foo", conn)
        second_page = grab.moregrab("", "#foo", conn)

        assert first_page[-1].endswith(" .moregrab")
        assert "(page 2/" in second_page[-1]
