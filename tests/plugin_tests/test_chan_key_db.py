from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import call

from irclib.parser import Message, ParamList
from sqlalchemy import select

from cloudbot.util import database
from plugins.core import chan_key_db, server_info
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


async def make_conn(mock_bot: MockBot) -> MockIrcClient:
    return await mock_bot.build_client(
        MockIrcClient, name="conn", nick="foobot"
    )


async def test_load_keys(mock_bot: MockBot, mock_db: MockDB) -> None:
    conn = await make_conn(mock_bot)
    db = mock_db.session()
    mock_db.create_table(chan_key_db.ChannelKey)
    mock_db.add_row(
        chan_key_db.ChannelKey,
        conn=conn.name.lower(),
        chan="#foo",
        key="foobar",
    )
    assert chan_key_db.load_keys(conn, db) is None
    assert conn.get_channel_key("#foo") == "foobar"
    assert not conn.clear_channel_key("#bar")
    assert conn.get_channel_key("#foo") == "foobar"
    assert conn.clear_channel_key("#foo")
    assert conn.get_channel_key("#foo") is None


async def test_handle_modes(mock_bot: MockBot, mock_db: MockDB) -> None:
    conn = await make_conn(mock_bot)
    db = mock_db.session()
    mock_db.create_table(chan_key_db.ChannelKey)
    server_info.clear_isupport(conn)
    serv_info = server_info.get_server_info(conn)
    server_info.handle_prefixes("(YohvV)!@%+-", serv_info)
    server_info.handle_chan_modes(
        "IXZbegw,k,FHJLWdfjlx,ABCDKMNOPQRSTcimnprstuz", serv_info
    )
    assert (
        chan_key_db.handle_modes(
            ParamList("#foo", "+o", "foo"), conn, db, "#foo"
        )
        is None
    )
    assert conn.get_channel_key("#foo") is None
    assert mock_db.get_data(chan_key_db.ChannelKey) == []

    assert (
        chan_key_db.handle_modes(
            ParamList("#foo", "+ok", "foo", "beep"), conn, db, "#foo"
        )
        is None
    )
    assert conn.get_channel_key("#foo") == "beep"
    assert mock_db.get_data(chan_key_db.ChannelKey) == [
        ("conn", "#foo", "beep")
    ]

    assert (
        chan_key_db.handle_modes(
            ParamList("#foo", "+ok", "foo", "boop"), conn, db, "#foo"
        )
        is None
    )
    assert conn.get_channel_key("#foo") == "boop"
    assert mock_db.get_data(chan_key_db.ChannelKey) == [
        ("conn", "#foo", "boop")
    ]

    assert (
        chan_key_db.handle_modes(
            ParamList("#foo", "-ok", "foo", "beep"), conn, db, "#foo"
        )
        is None
    )
    assert conn.get_channel_key("#foo") is None
    assert mock_db.get_data(chan_key_db.ChannelKey) == []

    assert (
        chan_key_db.handle_modes(
            ParamList(conn.nick, "-ok"), conn, db, "server.host"
        )
        is None
    )
    assert conn.get_channel_key("#foo") is None
    assert mock_db.get_data(chan_key_db.ChannelKey) == []


class TestClearKey:
    async def test_saved(self, mock_bot: MockBot, mock_db: MockDB) -> None:
        """The key is removed for other connections, so it isn't loaded again"""
        conn = await make_conn(mock_bot)
        mock_db.create_table(chan_key_db.ChannelKey)
        for chan in ("#foo", "#bar"):
            mock_db.add_row(
                chan_key_db.ChannelKey, conn="conn", chan=chan, key="key"
            )

        chan_key_db.clear_key(mock_db.session(), conn, "#Foo")

        with mock_db.engine.connect() as db_conn:
            rows = db_conn.execute(
                select(database.get_table(chan_key_db.ChannelKey))
            ).fetchall()

        assert rows == [("conn", "#bar", "key")]


async def test_check_send_key(mock_bot: MockBot, mock_db: MockDB) -> None:
    conn = await make_conn(mock_bot)
    db = mock_db.session()
    mock_db.create_table(chan_key_db.ChannelKey)
    msg = Message(None, None, "JOIN", ["#foo,#bar", "bing"])
    assert chan_key_db.check_send_key(conn, msg, db) is msg
    assert conn.get_channel_key("#foo") == "bing"
    assert mock_db.get_data(chan_key_db.ChannelKey) == [
        ("conn", "#foo", "bing")
    ]

    msg = Message(None, None, "PRIVMSG", ["#foo,#bar", "bing"])
    assert chan_key_db.check_send_key(conn, msg, db) is msg
    assert mock_db.get_data(chan_key_db.ChannelKey) == [
        ("conn", "#foo", "bing")
    ]

    msg = Message(None, None, "JOIN", ["#foo,#bar"])
    assert chan_key_db.check_send_key(conn, msg, db) is msg
    assert conn.get_channel_key("#foo") == "bing"
    assert mock_db.get_data(chan_key_db.ChannelKey) == [
        ("conn", "#foo", "bing")
    ]


async def test_key_use(mock_bot: MockBot, mock_db: MockDB) -> None:
    conn = await make_conn(mock_bot)
    db = mock_db.session()
    mock_db.create_table(chan_key_db.ChannelKey)
    mock_db.add_row(
        chan_key_db.ChannelKey,
        conn=conn.name.lower(),
        chan="#foo",
        key="foobar",
    )
    chan_key_db.load_keys(conn, db)
    conn.join("#foo")
    conn.join("#bar")
    assert conn.mock_calls == [
        call.send("JOIN #foo foobar", True),
        call.send("JOIN #bar", True),
    ]
