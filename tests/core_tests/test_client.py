from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import anyio
import pytest
from typing_extensions import override

from cloudbot.client import Client, ClientClosedError, Readiness
from cloudbot.permissions import PermissionManager
from tests.util.mock_conn import MockClient
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.bot import AbstractBot
    from cloudbot.config import ConfigChannelList, ConnConfig
    from tests.util.mock_bot import MockBot


class FailingMockClient(MockClient):
    def __init__(
        self,
        bot: AbstractBot,
        *,
        nick: str | None = None,
        name: str | None = None,
        channels: ConfigChannelList | None = None,
        config: ConnConfig | None = None,
        fail_count: int | None = None,
    ) -> None:
        super().__init__(
            bot=bot, nick=nick, name=name, channels=channels, config=config
        )
        self.fail_count: int | None = fail_count

    @override
    async def connect(self, timeout: float | None = None) -> None:
        if self.fail_count is not None and self.fail_count > 0:
            self.fail_count -= 1
            raise ValueError("This is a test")


async def test_reload(mock_bot: MockBot) -> None:
    client = await mock_bot.build_client(
        MockClient, name="foo", nick="foobot", channels=["#foo"]
    )
    client.permissions = MagicMock(spec=PermissionManager)
    await Client.reload(client)
    assert client.permissions.mock_calls == [("reload",)]


async def test_client_no_config(mock_bot: MockBot) -> None:
    client = await mock_bot.build_client(
        MockClient, name="foo", nick="foobot", channels=["#foo"]
    )
    with pytest.deprecated_call():
        # pyrefly: ignore[deprecated]
        assert client.config.get("a") is None


async def test_client(mock_bot: MockBot) -> None:
    client = await mock_bot.build_client(
        MockClient, name="foo", nick="foobot", channels=["#foo"]
    )

    assert client.config_channels == ["#foo"]
    assert client.config.name == "foo"
    assert client.type == "mock"

    assert client.active is True
    client.active = False
    assert client.active is False
    client.active = True

    await client.try_connect()


async def test_client_connect_exc(mock_bot: MockBot) -> None:
    with patch("random.randrange", return_value=1):
        client = await mock_bot.build_client(
            FailingMockClient,
            name="foo",
            nick="foobot",
            channels=["#foo"],
            fail_count=1,
        )
        await client.try_connect()


async def test_try_connect_closed(mock_bot: MockBot) -> None:
    client = await mock_bot.build_client(MockClient, connected=False)
    with patch.object(
        client, "connect", side_effect=ClientClosedError("testconn")
    ) as mock_connect:
        await Client.try_connect(client)

    assert mock_connect.call_count == 1


@pytest.mark.parametrize("cls", [MockClient, MockIrcClient])
async def test_close(
    mock_bot: MockBot, cls: Callable[[AbstractBot], Client]
) -> None:
    """A client can't be connected again after it is closed"""
    client = await mock_bot.build_client(cls)
    assert not client.closed
    client.close()
    assert client.closed
    assert not client.active
    assert client.cancelled_future.done()


async def test_try_connect(mock_bot: MockBot) -> None:
    client = await mock_bot.build_client(
        MockClient, name="foo", nick="foobot", channels=["#foo"]
    )

    client.active = True
    await client.try_connect()


async def test_auto_reconnect(mock_bot: MockBot) -> None:
    client = await mock_bot.build_client(
        MockClient,
        name="foo",
        nick="foobot",
        channels=["#foo"],
        connected=False,
    )

    client.active = False
    assert client.active is False
    assert client.connected is False
    await client.auto_reconnect()
    assert client.connected is False

    client.active = True
    assert client.active is True
    assert client.connected is False
    await client.auto_reconnect()
    assert client.connected is True


async def test_notice_or_pm_avoid_notices(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    conn.config.avoid_notices = True
    conn.notice_or_pm("mytarget", "mymessage")
    assert conn.mock_calls == [("message", ("mytarget", "mymessage"), {})]


async def test_notice_or_pm_dont_avoid_notices(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    conn.config.avoid_notices = False
    conn.notice_or_pm("mytarget", "mymessage")
    assert conn.mock_calls == [("notice", ("mytarget", "mymessage"), {})]


class TestMatchCommand:
    async def test_exact_match(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("mycommand") == [("mycommand", cmd1)]

    async def test_no_match(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("differentcommand") == []

    async def test_partial_single_match(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("myc") == [("mycommand", cmd1)]

    async def test_partial_single_match_no_partials(
        self, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        conn.config.allow_partial_commands = False
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("myc") == []

    async def test_partial_multi_match(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd2

        assert conn.match_command("my") == [
            ("mycommand", cmd1),
            ("myothercommand", cmd2),
        ]

    async def test_partial_multi_match_no_partials(
        self, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        conn.config.allow_partial_commands = False
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd2

        assert conn.match_command("my") == []

    async def test_partial_multi_match_bot_no_partials(
        self, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        conn.bot.settings.allow_partial_commands = False
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd2

        assert conn.match_command("my") == []

    async def test_partial_match_same_cmd_multiple_aliases(
        self, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient)
        cmd1 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd1

        assert conn.match_command("my") == [
            ("mycommand", cmd1),
            ("myothercommand", cmd1),
        ]


class TestReadiness:
    async def test_ready(self) -> None:
        readiness = Readiness()
        assert not readiness.ready
        readiness.mark_ready()
        assert readiness.ready
        with anyio.fail_after(5):
            assert await readiness.wait() is True

    async def test_lost(self) -> None:
        readiness = Readiness()
        readiness.mark_ready()
        readiness.mark_lost()
        assert not readiness.ready
        with anyio.fail_after(5):
            assert await readiness.wait() is False

        # A lost connection can't come back
        readiness.mark_ready()
        assert not readiness.ready

    @pytest.mark.parametrize("ready", [True, False])
    async def test_wakes_waiters(self, ready: bool) -> None:
        readiness = Readiness()
        results: list[bool] = []

        async def waiter() -> None:
            results.append(await readiness.wait())

        with anyio.fail_after(5):
            async with anyio.create_task_group() as tg:
                tg.start_soon(waiter)
                tg.start_soon(waiter)
                await anyio.wait_all_tasks_blocked()
                assert results == []
                if ready:
                    readiness.mark_ready()
                else:
                    readiness.mark_lost()

        assert results == [ready, ready]

    async def test_lost_before_waiter_resumes(self) -> None:
        readiness = Readiness()
        results: list[bool] = []

        async def waiter() -> None:
            results.append(await readiness.wait())

        with anyio.fail_after(5):
            async with anyio.create_task_group() as tg:
                tg.start_soon(waiter)
                await anyio.wait_all_tasks_blocked()
                readiness.mark_ready()
                readiness.mark_lost()

        assert results == [False]
