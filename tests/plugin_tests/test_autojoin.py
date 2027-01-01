from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import call

import anyio
import pytest

from cloudbot.client import Readiness
from plugins.core import autojoin
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


async def test_add_chan(mock_db: MockDB, mock_bot: MockBot) -> None:
    autojoin.chan_cache.clear()
    mock_db.create_table(autojoin.Autojoin)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    chan = "#foo"
    nick = conn.nick
    autojoin.add_chan(db, conn, chan, nick)
    assert mock_db.get_data(autojoin.Autojoin) == [("testconn", "#foo")]


async def test_add_chan_again(mock_db: MockDB, mock_bot: MockBot) -> None:
    autojoin.chan_cache.clear()
    mock_db.create_table(autojoin.Autojoin)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    chan = "#foo"
    nick = conn.nick
    autojoin.add_chan(db, conn, chan, nick)
    autojoin.chan_cache.clear()
    autojoin.add_chan(db, conn, chan, nick)
    assert mock_db.get_data(autojoin.Autojoin) == [("testconn", "#foo")]


async def test_add_chan_other_nick(mock_db: MockDB, mock_bot: MockBot) -> None:
    autojoin.chan_cache.clear()
    mock_db.create_table(autojoin.Autojoin)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    chan = "#foo"
    nick = "other"
    autojoin.add_chan(db, conn, chan, nick)
    assert mock_db.get_data(autojoin.Autojoin) == []


async def test_kick(mock_db: MockDB, mock_bot: MockBot) -> None:
    autojoin.chan_cache.clear()
    mock_db.create_table(autojoin.Autojoin)
    conn = await mock_bot.build_client(MockClient)
    chan = "#foo"
    db = mock_db.session()
    mock_db.add_row(
        autojoin.Autojoin, conn=conn.name.lower(), chan=chan.lower()
    )
    autojoin.load_cache(db)
    target = conn.nick
    autojoin.on_kick(db, conn, chan, target)
    assert mock_db.get_data(autojoin.Autojoin) == []


async def test_kick_other(mock_db: MockDB, mock_bot: MockBot) -> None:
    autojoin.chan_cache.clear()
    mock_db.create_table(autojoin.Autojoin)
    conn = await mock_bot.build_client(MockClient)
    chan = "#foo"
    db = mock_db.session()
    mock_db.add_row(
        autojoin.Autojoin, conn=conn.name.lower(), chan=chan.lower()
    )
    autojoin.load_cache(db)
    target = "other"
    autojoin.on_kick(db, conn, chan, target)
    assert mock_db.get_data(autojoin.Autojoin) == [("testconn", "#foo")]


async def test_joins(mock_db: MockDB, mock_bot: MockBot) -> None:
    autojoin.chan_cache.clear()
    mock_db.create_table(autojoin.Autojoin)
    conn = await mock_bot.build_client(MockClient)
    chan = "#foo"
    db = mock_db.session()
    mock_db.add_row(
        autojoin.Autojoin, conn=conn.name.lower(), chan=chan.lower()
    )

    autojoin.load_cache(db)
    await autojoin.do_joins(conn)
    assert conn.mock_calls == [("join", ("#foo", None), {})]


class TestDoJoins:
    @pytest.fixture(autouse=True)
    def channels(self) -> Generator[None]:
        autojoin.chan_cache.clear()
        autojoin.chan_cache["testconn"].add("#foo")
        yield
        autojoin.chan_cache.clear()

    @pytest.mark.parametrize("ready", [True, False])
    async def test_waits(self, mock_bot: MockBot, ready: bool) -> None:
        conn = await mock_bot.build_client(MockClient)
        conn.config.join_throttle = 0
        conn.readiness = Readiness()
        with anyio.fail_after(5):
            async with anyio.create_task_group() as tg:
                tg.start_soon(autojoin.do_joins, conn)
                await anyio.wait_all_tasks_blocked()
                assert conn.mock_calls == []
                if ready:
                    conn.readiness.mark_ready()
                else:
                    conn.readiness.mark_lost()

        assert conn.mock_calls == ([call.join("#foo", None)] if ready else [])
