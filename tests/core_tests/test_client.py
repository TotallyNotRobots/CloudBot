from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from typing_extensions import override

from cloudbot.client import Client
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.config import ConfigChannelList, ConnConfig
    from tests.util.mock_bot import MockBot, MockBotFactory
    from tests.util.mock_db import MockDB


class FailingMockClient(MockClient):
    def __init__(
        self,
        *,
        bot: AbstractBot,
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


@pytest.mark.asyncio
async def test_reload(
    mock_bot_factory: MockBotFactory, mock_db: MockDB
) -> None:
    client = MockClient(
        bot=mock_bot_factory(db=mock_db),
        name="foo",
        nick="foobot",
        channels=["#foo"],
    )
    client.permissions = MagicMock()
    Client.reload(client)
    assert client.permissions.mock_calls == [("reload",)]


@pytest.mark.asyncio
async def test_client_no_config(
    mock_bot_factory: MockBotFactory, mock_db: MockDB
) -> None:
    client = MockClient(
        bot=mock_bot_factory(db=mock_db),
        name="foo",
        nick="foobot",
        channels=["#foo"],
    )
    with pytest.deprecated_call():
        # pyrefly: ignore[deprecated]
        assert client.config.get("a") is None


@pytest.mark.asyncio
async def test_client(
    mock_bot_factory: MockBotFactory, mock_db: MockDB
) -> None:
    client = MockClient(
        bot=mock_bot_factory(db=mock_db),
        name="foo",
        nick="foobot",
        channels=["#foo"],
    )

    assert client.config_channels == ["#foo"]
    assert client.config.name == "foo"
    assert client.type == "mock"

    assert client.active is True
    client.active = False
    assert client.active is False
    client.active = True

    await client.try_connect()


@pytest.mark.asyncio
async def test_client_connect_exc(
    mock_bot_factory: MockBotFactory, mock_db: MockDB
) -> None:
    with patch("random.randrange", return_value=1):
        client = FailingMockClient(
            bot=mock_bot_factory(db=mock_db),
            name="foo",
            nick="foobot",
            channels=["#foo"],
            fail_count=1,
        )
        await client.try_connect()


@pytest.mark.asyncio
async def test_try_connect(
    mock_bot_factory: MockBotFactory, mock_db: MockDB
) -> None:
    client = MockClient(
        bot=mock_bot_factory(db=mock_db),
        name="foo",
        nick="foobot",
        channels=["#foo"],
    )

    client.active = True
    await client.try_connect()


@pytest.mark.asyncio
async def test_auto_reconnect(
    mock_bot_factory: MockBotFactory, mock_db: MockDB
) -> None:
    client = MockClient(
        bot=mock_bot_factory(db=mock_db),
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


def test_notice_or_pm_avoid_notices(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    conn.config.avoid_notices = True
    conn.notice_or_pm("mytarget", "mymessage")
    assert conn.mock_calls == [("message", ("mytarget", "mymessage"), {})]


def test_notice_or_pm_dont_avoid_notices(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    conn.config.avoid_notices = False
    conn.notice_or_pm("mytarget", "mymessage")
    assert conn.mock_calls == [("notice", ("mytarget", "mymessage"), {})]


class TestMatchCommand:
    def test_exact_match(self, mock_bot: MockBot) -> None:
        conn = MockClient(bot=mock_bot)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("mycommand") == [("mycommand", cmd1)]

    def test_no_match(self, mock_bot: MockBot) -> None:
        conn = MockClient(bot=mock_bot)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("differentcommand") == []

    def test_partial_single_match(self, mock_bot: MockBot) -> None:
        conn = MockClient(bot=mock_bot)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("myc") == [("mycommand", cmd1)]

    def test_partial_single_match_no_partials(self, mock_bot: MockBot) -> None:
        conn = MockClient(bot=mock_bot)
        conn.config.allow_partial_commands = False
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["anothercommand"] = cmd2

        assert conn.match_command("myc") == []

    def test_partial_multi_match(self, mock_bot: MockBot) -> None:
        conn = MockClient(bot=mock_bot)
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd2

        assert conn.match_command("my") == [
            ("mycommand", cmd1),
            ("myothercommand", cmd2),
        ]

    def test_partial_multi_match_no_partials(self, mock_bot: MockBot) -> None:
        conn = MockClient(bot=mock_bot)
        conn.config.allow_partial_commands = False
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd2

        assert conn.match_command("my") == []

    def test_partial_multi_match_bot_no_partials(
        self, mock_bot: MockBot
    ) -> None:
        conn = MockClient(bot=mock_bot)
        conn.bot.settings.allow_partial_commands = False
        cmd1 = MagicMock()
        cmd2 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd2

        assert conn.match_command("my") == []

    def test_partial_match_same_cmd_multiple_aliases(
        self, mock_bot: MockBot
    ) -> None:
        conn = MockClient(bot=mock_bot)
        cmd1 = MagicMock()

        mock_bot.plugin_manager.commands["mycommand"] = cmd1
        mock_bot.plugin_manager.commands["myothercommand"] = cmd1

        assert conn.match_command("my") == [
            ("mycommand", cmd1),
            ("myothercommand", cmd1),
        ]
