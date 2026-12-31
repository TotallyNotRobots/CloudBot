from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from unittest.mock import patch

from cloudbot.client import ClientClosedError
from plugins.core import check_conn
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


async def test_reconnect_removed_connection(mock_bot: MockBot) -> None:
    """The connection is removed from the config while waiting to reconnect"""
    conn = await mock_bot.build_client(MockClient, name="foo")
    mock_bot.add_connection("foo", conn)

    async def remove(_delay: float) -> None:
        await mock_bot.remove_connection("foo")

    with (
        patch.object(asyncio, "sleep", remove),
        patch.object(conn, "connect", side_effect=ClientClosedError("foo")),
    ):
        res = await check_conn.do_reconnect(conn)

    assert res == "Connection 'foo' has been closed"
