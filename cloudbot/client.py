from __future__ import annotations

import asyncio
import logging
import random
import warnings
from abc import ABC, abstractmethod
from asyncio import AbstractEventLoop, Future
from collections import defaultdict, deque
from typing import TYPE_CHECKING, Any

import anyio
from typing_extensions import TypeVar

from cloudbot.permissions import PermissionManager
from cloudbot.util import CLIENT_ATTR

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.config import ConfigChannelList, ConnConfig
    from cloudbot.plugin_hooks import CommandHook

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
    def __init__(self, client_name: str, server: str) -> None:
        super().__init__(
            f"Unable to connect to client {client_name} with server {server}"
        )
        self.client_name: str = client_name
        self.server: str = server


class ClientClosedError(Exception):
    """Raised when attempting to connect a client that has been permanently closed"""

    def __init__(self, client_name: str) -> None:
        super().__init__(f"Client {client_name} has been closed")
        self.client_name: str = client_name


class Readiness:
    """
    Tracks whether a single connection is ready to be used.

    Each connection gets its own instance, so waiting on a connection that was
    lost never ends up waiting for the next one.

    Apart from reading `ready`, this must only be used from the event loop's thread.
    """

    def __init__(self) -> None:
        self._resolved: anyio.Event = anyio.Event()
        self._ready = False
        self._lost = False

    @property
    def ready(self) -> bool:
        return self._ready

    def mark_ready(self) -> None:
        """Mark the connection as ready, this does nothing if it was already lost"""
        if not self._lost:
            self._ready = True
            self._resolved.set()

    def mark_lost(self) -> None:
        """Mark the connection as lost, it can't become ready after this"""
        self._lost = True
        self._ready = False
        self._resolved.set()

    async def wait(self) -> bool:
        """
        Wait until the connection is either ready or lost.

        :return: Whether the connection is ready
        """
        await self._resolved.wait()
        return self._ready


class Client(ABC):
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
        config: ConnConfig,
    ) -> None:
        self.bot: AbstractBot = bot
        self.loop: AbstractEventLoop = bot.loop
        self.name: str = name
        self.nick: str = nick
        self._type: str = _type

        self.channels: list[str] = []

        if channels is None:
            warnings.warn(
                "Setting the channels parameter to None is deprecated",
                DeprecationWarning,
            )
            self.config_channels: ConfigChannelList = []
        else:
            self.config_channels = channels

        self.config: ConnConfig = config

        self.vars: dict[str, Any] = {}
        self.history: defaultdict[str, deque[tuple[str, float, str]]] = (
            defaultdict(lambda: deque(maxlen=100))
        )

        # create permissions manager
        self.permissions: PermissionManager = PermissionManager(self)

        # for plugins to abuse
        self.memory: defaultdict[str, Any] = defaultdict()

        # replaced for each new connection, marked as ready when onjoin in core_misc is done
        self.readiness: Readiness = Readiness()
        # there is no connection yet
        self.readiness.mark_lost()

        self._active = False
        self._closed = False

        self.cancelled_future: Future[None] = self.loop.create_future()

    async def setup(self) -> None:
        await self.permissions.setup()

    @abstractmethod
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
            except ClientClosedError:
                return
            except Exception:
                logger.exception(
                    "[%s] Error occurred while connecting.", self.name
                )
            else:
                break

            await asyncio.sleep(random.randrange(timeout))

    @abstractmethod
    async def connect(self, timeout: float | None = None) -> None:  # noqa: ASYNC109 # TODO: Replace timeout logic with asyncio.timeout
        """
        Connects to the server, or reconnects if already connected.
        """
        raise NotImplementedError

    @abstractmethod
    async def wait_for_disconnect(self) -> None:
        """Wait until the connection is disconnected.

        Generally, this should be called within move_on_after() or fail_after(), as it may block indefinitely.
        Returns immediately if the client is not connected."""
        raise NotImplementedError

    def mark_closed(self) -> None:
        """
        Permanently prevent this client from connecting, and wake any pending connection retry.

        This does not close an existing connection, use quit() and close() for that. Closing a client
        also calls this.
        """
        self._closed = True
        self._active = False
        if not self.cancelled_future.done():
            self.cancelled_future.set_result(None)

    @abstractmethod
    def quit(
        self, reason: str | None = None, set_inactive: bool = True
    ) -> None:
        """
        Gracefully disconnects from the server with reason <reason>, close() should be called shortly after.
        """
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        """
        Disconnects from the server, only for use when this Client object will *not* ever be connected again

        Subclasses must call this before disconnecting, so that the client can't reconnect.
        """
        self.mark_closed()

    @abstractmethod
    def message(self, target: str, *text: str) -> None:
        """
        Sends a message to the given target
        """
        raise NotImplementedError

    @abstractmethod
    def admin_log(self, text: str, console: bool = True) -> None:
        """
        Log a message to the configured admin channel
        """
        raise NotImplementedError

    @abstractmethod
    def action(self, target: str, text: str) -> None:
        """
        Sends an action (or /me) to the given target channel
        """
        raise NotImplementedError

    def notice_or_pm(self, target: str, message: str) -> None:
        avoid_notices = self.config.avoid_notices
        # we have a config option to avoid noticing user and PM them instead, so we use it here
        if avoid_notices:
            self.message(target, message)
        else:
            self.notice(target, message)

    @abstractmethod
    def notice(self, target: str, text: str) -> None:
        """
        Sends a notice to the given target
        """
        raise NotImplementedError

    @abstractmethod
    def set_nick(self, nick: str) -> None:
        """
        Sets the bot's nickname
        """
        raise NotImplementedError

    @abstractmethod
    def join(self, channel: str, key: str | None = None) -> None:
        """
        Joins a given channel
        """
        raise NotImplementedError

    @abstractmethod
    def part(self, channel: str) -> None:
        """
        Parts a given channel
        """
        raise NotImplementedError

    @abstractmethod
    def is_nick_valid(self, nick: str) -> bool:
        """
        Determines if a nick is valid for this connection
        :param nick: The nick to check
        :return: True if it is valid, otherwise false
        """
        raise NotImplementedError

    @property
    @abstractmethod
    def connected(self) -> bool:
        raise NotImplementedError

    @property
    def ready(self) -> bool:
        """Whether the current connection is ready to be used"""
        return self.readiness.ready

    async def wait_until_ready(self) -> bool:
        """
        Wait until the current connection is ready to be used.

        :return: False if the connection was lost or there isn't one, this doesn't wait for a reconnect
        """
        return await self.readiness.wait()

    @property
    def type(self) -> str:
        return self._type

    @property
    def closed(self) -> bool:
        """
        Whether this client has been permanently closed, see mark_closed().

        Unlike `active`, this is never reset, a closed client can't be connected again.
        """
        return self._closed

    @property
    def active(self) -> bool:
        """
        Whether this client should currently be connected, or retrying its connection.

        Setting this to False stops automatic reconnects, but it isn't permanent: it's also
        False briefly during a normal reconnect, and connecting may set it to True again.
        Use mark_closed() to prevent the client from ever connecting again.
        """
        return self._active

    @active.setter
    def active(self, value: bool) -> None:
        self._active = value

    async def reload(self) -> None:
        await self.permissions.reload()

    def match_command(self, command: str) -> list[tuple[str, CommandHook]]:
        bot = self.bot
        pm = bot.plugin_manager

        command = command.strip().lower()
        if command in pm.commands:
            return [(command, pm.commands[command])]

        bot_allow_partials = bot.settings.allow_partial_commands
        if (
            conn_allow_partials := self.config.allow_partial_commands
        ) is not None:
            allow_partials = conn_allow_partials
        else:
            allow_partials = bot_allow_partials

        if not allow_partials:
            return []

        potential_matches: list[tuple[str, CommandHook]] = []
        for potential_match, plugin in pm.commands.items():
            if potential_match.startswith(command):
                potential_matches.append((potential_match, plugin))

        return potential_matches
