from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from unittest.mock import MagicMock

from typing_extensions import override

from cloudbot.client import Readiness
from cloudbot.clients.irc import IrcClient
from cloudbot.config import ConfigChannelList, ConnConfig, ConnectionConfig

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot


class MockIrcClient(IrcClient):
    def __init__(
        self,
        bot: AbstractBot,
        _type: str = "irc",
        *,
        nick: str | None = None,
        name: str | None = None,
        config: ConnConfig | None = None,
        channels: ConfigChannelList | None = None,
    ) -> None:
        name = name or "testconn"
        nick = nick or "TestBot"
        config = config or ConnConfig(
            connection=ConnectionConfig(server="foo.invalid"),
            name=name,
            nick=nick,
            channels=channels or [],
        )
        super().__init__(
            bot=bot,
            _type=_type,
            name=name,
            nick=nick,
            config=config,
            channels=channels or config.channels,
        )
        self._mock = MagicMock(spec=IrcClient)
        self.readiness = Readiness()
        self._client: IrcClient = cast("IrcClient", self._mock)
        self.readiness.mark_ready()
        self.active: bool = True

    @override
    async def setup(self) -> None:
        await self.bot.create_core_tables()
        await super().setup()

    @override
    @property
    def connected(self) -> bool:
        return True

    @override
    async def reload(self) -> None:
        await self._client.reload()

    @override
    async def try_connect(self) -> None:
        await self._client.try_connect()

    @override
    def admin_log(self, text: str, console: bool = True) -> None:
        self._client.admin_log(text, console)

    @override
    def is_nick_valid(self, nick: str | None) -> bool:
        return True

    @override
    async def connect(self, timeout: float | None = None) -> None:
        await self._client.connect(timeout=timeout)

    @override
    def send(self, line: str, log: bool = True) -> None:
        self._client.send(line, log)

    @override
    def ctcp(self, target: str, ctcp_type: str, text: str) -> None:
        self._client.ctcp(target, ctcp_type, text)

    @property
    def mock_calls(self) -> list[tuple[str, tuple[Any, ...], dict[str, Any]]]:
        return [tuple(c) for c in self._mock.mock_calls]

    def reset_mock(self) -> None:
        self._mock.reset_mock()
