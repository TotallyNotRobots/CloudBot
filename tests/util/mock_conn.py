from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from unittest.mock import MagicMock

from typing_extensions import override

from cloudbot.client import Client, Readiness
from cloudbot.config import ConfigChannelList, ConnConfig

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot


class MockClient(Client):
    def __init__(
        self,
        bot: AbstractBot,
        *,
        nick: str | None = None,
        name: str | None = None,
        config: ConnConfig | None = None,
        channels: ConfigChannelList | None = None,
        connected: bool = True,
        is_nick_valid_return: bool = True,
    ) -> None:
        _type = "mock"
        name = name or "testconn"
        nick = nick or "TestBot"

        config = config or ConnConfig(type=_type, name=name, nick=nick)
        super().__init__(
            bot=bot,
            _type=_type,
            name=name,
            nick=nick,
            config=config,
            channels=channels or [],
        )
        self.is_nick_valid_return: bool = is_nick_valid_return
        self._mock = MagicMock(spec=Client)
        self._client: Client = cast("Client", self._mock)
        self.active: bool = True
        self.readiness = Readiness()
        if connected:
            self.readiness.mark_ready()

        self._connected: bool = connected

    @override
    async def setup(self) -> None:
        await self.bot.create_core_tables()
        await super().setup()

    @property
    @override
    def connected(self) -> bool:
        return self._connected

    @connected.setter
    def connected(self, value: bool) -> None:
        self._connected = value

    @override
    async def reload(self) -> None:
        await self._client.reload()

    @override
    async def try_connect(self) -> None:
        self._connected = True
        await self._client.try_connect()

    @override
    async def connect(self, timeout: float | None = None) -> None:
        self._connected = True
        await self._client.connect(timeout=timeout)

    @override
    def join(self, channel: str, key: str | None = None) -> None:
        self._client.join(channel, key)

    @override
    def notice(self, target: str, text: str) -> None:
        self._client.notice(target, text)

    @override
    def admin_log(self, text: str, console: bool = True) -> None:
        self._client.admin_log(text, console=console)

    @override
    def is_nick_valid(self, nick: str) -> bool:
        return self.is_nick_valid_return

    @property
    def mock_calls(self) -> list[tuple[str, tuple[Any, ...], dict[str, Any]]]:
        return [tuple(c) for c in self._mock.mock_calls]

    def reset_mock(self) -> None:
        self._mock.reset_mock()

    @override
    def describe_server(self) -> str:
        return "mock-server"

    @override
    def action(self, target: str, text: str) -> None:
        raise NotImplementedError

    @override
    def close(self) -> None:
        super().close()
        self._client.close()

    @override
    def message(self, target: str, *text: str) -> None:
        self._client.message(target, *text)

    @override
    def part(self, channel: str) -> None:
        raise NotImplementedError

    @override
    async def wait_for_disconnect(self) -> None:
        # quit() disconnects immediately
        assert not self.connected

    @override
    def quit(
        self, reason: str | None = None, set_inactive: bool = True
    ) -> None:
        self._client.quit(reason, set_inactive)
        self._connected = False
        self.readiness.mark_lost()

    @override
    def set_nick(self, nick: str) -> None:
        raise NotImplementedError
