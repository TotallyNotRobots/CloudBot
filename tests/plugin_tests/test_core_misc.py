from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, call, patch

import anyio
import pytest
from irclib.parser import ParamList

from cloudbot.client import Readiness
from cloudbot.config import ChannelConfig, ConnConfig
from plugins.core import core_misc
from tests.util.mock_conn import MockClient
from tests.util.mock_db import with_mock_db
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


async def test_do_joins(mock_bot: MockBot) -> None:
    client = await mock_bot.build_client(
        MockClient,
        name="foo",
        nick="foobot",
        channels=[
            "#foo",
            "#bar key",
            ["#baz", "key1"],
            ChannelConfig({"name": "#chan"}),
            ChannelConfig({"name": "#chan1", "key": "key2"}),
        ],
    )

    client.readiness.mark_ready()
    client.config.join_throttle = 0

    await core_misc.do_joins(client)

    assert client.mock_calls == [
        call.join("#foo", None),
        call.join("#bar", "key"),
        call.join("#baz", "key1"),
        call.join("#chan", None),
        call.join("#chan1", "key2"),
    ]


async def test_invite_join(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(
        MockIrcClient, name="fooconn", nick="foo"
    )
    core_misc.invite(ParamList("foo", "#bar"), conn)

    assert conn.mock_calls == [("send", ("JOIN #bar", True), {})]


async def test_invite_join_disabled(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(
        MockIrcClient, name="fooconn", nick="foo"
    )
    conn.config.invite_join = False
    core_misc.invite(ParamList("foo", "#bar"), conn)

    assert conn.mock_calls == []


@pytest.mark.parametrize(
    ("config", "calls"),
    [
        ({}, []),
        ({"log_channel": "#foo"}, [("send", ("JOIN #foo", True), {})]),
        ({"log_channel": "#foo bar"}, [("send", ("JOIN #foo bar", True), {})]),
        (
            {"log_channel": "#foo bar baz"},
            [("send", ("JOIN #foo :bar baz", True), {})],
        ),
        (
            {"nickserv": {"nickserv_password": "foobar"}},
            [("send", ("PRIVMSG nickserv :IDENTIFY foobar", True), {})],
        ),
        (
            {
                "nickserv": {
                    "nickserv_password": "foobar",
                    "nickserv_user": "foo",
                }
            },
            [("send", ("PRIVMSG nickserv :IDENTIFY foo foobar", True), {})],
        ),
        (
            {
                "nickserv": {
                    "enabled": False,
                    "nickserv_password": "foobar",
                    "nickserv_user": "foo",
                }
            },
            [],
        ),
        ({"mode": "+I"}, [("send", ("MODE foobot +I", True), {})]),
    ],
)
@with_mock_db()
async def test_on_connect(
    mock_bot: MockBot,
    config: dict[str, Any],
    calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]],
) -> None:
    config = {
        "name": "fooconn",
        "nick": "foobot",
        "connection": {"server": "host.invalid"},
    } | config.copy()
    conn = await mock_bot.build_client(
        MockIrcClient,
        name="fooconn",
        nick="foobot",
        config=ConnConfig.model_validate(config),
    )

    res = await core_misc.onjoin(conn)

    assert res is None

    assert conn.mock_calls == calls


class TestReadiness:
    async def test_do_joins_disconnected(self, mock_bot: MockBot) -> None:
        """Don't join channels if the connection is lost before it's ready"""
        client = await mock_bot.build_client(MockClient, channels=["#foo"])
        client.readiness = Readiness()
        with anyio.fail_after(5):
            async with anyio.create_task_group() as tg:
                tg.start_soon(core_misc.do_joins, client)
                await anyio.wait_all_tasks_blocked()
                client.readiness.mark_lost()

        assert client.mock_calls == []

    async def test_onjoin_marks_ready(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        conn.readiness = Readiness()
        await core_misc.onjoin(conn)
        assert conn.ready

    async def test_onjoin_reconnected(self, mock_bot: MockBot) -> None:
        """Only the connection that onjoin was started for is marked as ready"""
        conn = await mock_bot.build_client(MockIrcClient)
        conn.config.oper_user = "foo"
        conn.config.oper_pw = "bar"
        old = conn.readiness = Readiness()

        async def reconnect(_delay: float) -> None:
            old.mark_lost()
            conn.readiness = Readiness()

        with patch.object(core_misc, "asyncio", MagicMock(sleep=reconnect)):
            await core_misc.onjoin(conn)

        assert not old.ready
        assert not conn.ready
