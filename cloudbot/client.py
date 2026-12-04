from __future__ import annotations

import asyncio
import logging
import random
import warnings
from collections import defaultdict, deque
from typing import TYPE_CHECKING, Any, TypeVar

from cloudbot.permissions import PermissionManager
from cloudbot.util import CLIENT_ATTR

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.config import ConfigChannelList

logger = logging.getLogger("cloudbot")

_ClientT = TypeVar("_ClientT", bound="Client")


class ClientDecorator:
    def __init__(self, type_: str) -> None:
        self.type_: str = type_

    def __call__(self, cls: type[_ClientT]) -> type[_ClientT]:
        setattr(cls, CLIENT_ATTR, self.type_)
        return cls


def client(_type: str) -> ClientDecorator:
    return ClientDecorator(_type)


class ClientConnectError(Exception):
    def __init__(self, client_name, server) -> None:
        super().__init__(
            f"Unable to connect to client {client_name} with server {server}"
        )
        self.client_name = client_name
        self.server = server


class Client:
    """
    A Client representing each connection the bot makes to a single server
    """

    def __init__(
        self,
        bot: AbstractBot,
        _type: str,
        name: str,
        nick: str,
        *,
        channels: ConfigChannelList | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.bot = bot
        self.loop = bot.loop
        self.name = name
        self.nick = nick
        self._type = _type

        self.channels = list[str]()

        if channels is None:
            warnings.warn(
                "Setting the channels parameter to None is deprecated",
                DeprecationWarning,
            )
            self.config_channels = []
        else:
            self.config_channels = channels

        if config is None:
            warnings.warn(
                "Setting the config parameter to None is deprecated",
                DeprecationWarning,
            )
            self.config = {}
        else:
            self.config = config

        self.vars = dict[str, Any]()
        self.history = defaultdict[str, deque[tuple[str, float, str]]](
            lambda: deque[tuple[str, float, str]](maxlen=100)
        )

        # create permissions manager
        self.permissions = PermissionManager(self)

        # for plugins to abuse
        self.memory = defaultdict[str, Any]()

        # set when on_load in core_misc is done
        self.ready = False

        self._active = False

        self.cancelled_future = self.loop.create_future()

    def describe_server(self) -> str:
        raise NotImplementedError

    async def auto_reconnect(self) -> None:
        if not self._active:
            return

        await self.try_connect()

    async def try_connect(self) -> None:
        timeout = 30
        while self.active and not self.connected:
            try:
                await self.connect(timeout)
            except Exception:
                logger.exception(
                    "[%s] Error occurred while connecting.", self.name
                )
            else:
                break

            await asyncio.sleep(random.randrange(timeout))

    async def connect(self, timeout: float | None = None) -> None:  # noqa: ASYNC109 # TODO: Replace timeout logic with asyncio.timeout
        """
        Connects to the server, or reconnects if already connected.
        """
        raise NotImplementedError

    def quit(self, reason=None, set_inactive=True) -> None:
        """
        Gracefully disconnects from the server with reason <reason>, close() should be called shortly after.
        """
        raise NotImplementedError

    def close(self) -> None:
        """
        Disconnects from the server, only for use when this Client object will *not* ever be connected again
        """
        raise NotImplementedError

    def message(self, target, *text) -> None:
        """
        Sends a message to the given target
        """
        raise NotImplementedError

    def admin_log(self, text: str, console: bool = True) -> None:
        """
        Log a message to the configured admin channel
        """
        raise NotImplementedError

    def action(self, target, text) -> None:
        """
        Sends an action (or /me) to the given target channel
        """
        raise NotImplementedError

    def notice(self, target: str, text: str) -> None:  # pyright: ignore[reportUnusedParameter] # TODO: Mark as abstract
        """
        Sends a notice to the given target
        """
        raise NotImplementedError

    def set_nick(self, nick) -> None:
        """
        Sets the bot's nickname
        """
        raise NotImplementedError

    def join(self, channel: str, key: str | None = None) -> None:  # pyright: ignore[reportUnusedParameter] # TODO: Mark as abstract
        """
        Joins a given channel
        """
        raise NotImplementedError

    def part(self, channel: str) -> None:
        """
        Parts a given channel
        """
        raise NotImplementedError

    def is_nick_valid(self, nick: str) -> bool:
        """
        Determines if a nick is valid for this connection
        :param nick: The nick to check
        :return: True if it is valid, otherwise false
        """
        raise NotImplementedError

    @property
    def connected(self) -> bool:
        raise NotImplementedError

    @property
    def type(self) -> str:
        return self._type

    @property
    def active(self) -> bool:
        return self._active

    @active.setter
    def active(self, value: bool) -> None:
        self._active = value

    def reload(self) -> None:
        self.permissions.reload()
