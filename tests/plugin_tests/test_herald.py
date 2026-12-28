from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import pytest

from cloudbot.event import Event
from plugins import herald
from tests.util import HookResult, wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Generator

    from freezegun.api import FrozenDateTimeFactory

    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


@pytest.fixture(autouse=True)
def clear_cache() -> Generator[None]:
    try:
        yield
    finally:
        herald.herald_cache.clear()
        herald.user_join.clear()


class TestWelcome:
    def _run(self) -> list[HookResult]:
        conn = MagicMock()
        event = Event(
            hook=MagicMock(),
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
        )
        return wrap_hook_response(herald.welcome, event)

    def test_no_herald(self) -> None:
        result = self._run()
        assert result == []

    @pytest.mark.parametrize(
        ("text", "out"),
        [
            ("Hello world", "\u200b Hello world"),
            ("bino", "\u200b flenny"),
            ("\u200b hi", "\u200b \u200b hi"),
            ("o\u200b<", "DECOY DUCK --> o\u200b<"),
        ],
    )
    def test_char_strip(self, mock_db: MockDB, text: str, out: str) -> None:
        nick = "foobaruser"
        chan = "#foo"
        mock_db.create_table(herald.Herald)
        mock_db.add_row(herald.Herald, name=nick, chan=chan, quote=text)
        herald.load_cache(mock_db.session())
        result = self._run()
        assert result == [("message", (chan, out))]

    async def test_flood(
        self,
        freeze_time: FrozenDateTimeFactory,
        mock_db: MockDB,
        mock_bot: MockBot,
    ) -> None:
        chan = "#foo"
        nick = "foobaruser"
        nick1 = "foonick"
        chan1 = "#barchan"
        mock_db.create_table(herald.Herald)
        mock_db.add_row(
            herald.Herald, name=nick, chan=chan, quote="Some herald"
        )
        mock_db.add_row(
            herald.Herald, name=nick1, chan=chan, quote="Other herald,"
        )
        mock_db.add_row(
            herald.Herald, name=nick, chan=chan1, quote="Someother herald"
        )
        mock_db.add_row(
            herald.Herald, name=nick1, chan=chan1, quote="Yet another herald"
        )

        herald.load_cache(mock_db.session())
        conn = await mock_bot.build_client(MockClient)
        event = Event(
            conn=conn, bot=conn.bot, channel=chan, nick=nick, hook=MagicMock()
        )
        event1 = Event(
            conn=conn, bot=conn.bot, channel=chan, nick=nick1, hook=MagicMock()
        )
        event2 = Event(
            conn=conn, bot=conn.bot, channel=chan1, nick=nick, hook=MagicMock()
        )
        event3 = Event(
            conn=conn, bot=conn.bot, channel=chan1, nick=nick1, hook=MagicMock()
        )

        def check(ev: Event) -> list[HookResult]:
            return wrap_hook_response(herald.welcome, ev)

        assert check(event) == [("message", ("#foo", "\u200b Some herald"))]

        assert check(event) == []
        assert check(event1) == []

        assert check(event2) == [
            ("message", ("#barchan", "\u200b Someother herald"))
        ]
        assert check(event3) == []

        freeze_time.tick(timedelta(seconds=10))
        # Channel spam time expired
        assert check(event1) == [("message", ("#foo", "\u200b Other herald,"))]
        # User spam time still in effect
        assert check(event) == []

        freeze_time.tick(timedelta(minutes=5))

        # User spam time expired
        assert check(event) == [("message", ("#foo", "\u200b Some herald"))]


def test_add_herald(mock_db: MockDB) -> None:
    mock_db.create_table(herald.Herald)
    herald.load_cache(mock_db.session())
    reply = MagicMock()
    res = herald.herald("foobar baz", "nick", "#chan", mock_db.session(), reply)
    assert mock_db.get_data(herald.Herald) == [("nick", "#chan", "foobar baz")]

    assert res is None
    assert reply.mock_calls == [call("greeting successfully added")]


def test_update_herald(mock_db: MockDB) -> None:
    mock_db.create_table(herald.Herald)
    mock_db.add_row(herald.Herald, name="nick", chan="#chan", quote="foo baz")
    herald.load_cache(mock_db.session())
    reply = MagicMock()
    res = herald.herald("foobar baz", "nick", "#chan", mock_db.session(), reply)
    assert mock_db.get_data(herald.Herald) == [("nick", "#chan", "foobar baz")]

    assert res is None
    assert reply.mock_calls == [call("greeting successfully added")]


def test_delete_herald(mock_db: MockDB) -> None:
    mock_db.create_table(herald.Herald)
    mock_db.add_row(herald.Herald, name="nick", chan="#chan", quote="foo baz")
    herald.load_cache(mock_db.session())
    reply = MagicMock()
    res = herald.herald("delete", "nick", "#chan", mock_db.session(), reply)
    assert mock_db.get_data(herald.Herald) == []

    assert res is None
    assert reply.mock_calls == [
        call("greeting 'foo baz' for nick has been removed")
    ]


def test_op_delete_herald(mock_db: MockDB) -> None:
    mock_db.create_table(herald.Herald)
    mock_db.add_row(herald.Herald, name="nick", chan="#chan", quote="foo baz")
    herald.load_cache(mock_db.session())
    reply = MagicMock()
    res = herald.deleteherald("nick", "#chan", mock_db.session(), reply)
    assert mock_db.get_data(herald.Herald) == []

    assert res is None
    assert reply.mock_calls == [call("greeting for nick has been removed")]
