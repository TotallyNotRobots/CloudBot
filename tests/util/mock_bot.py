from __future__ import annotations

import asyncio
import logging
from asyncio import AbstractEventLoop
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from logging import Logger
from pathlib import Path
from typing import TYPE_CHECKING, Any, NotRequired, cast

import pytest
from typing_extensions import (
    ParamSpec,
    Protocol,
    TypedDict,
    TypeVar,
    Unpack,
    override,
)
from watchdog.observers import Observer

from cloudbot.bot import AbstractBot, CloudBot
from cloudbot.plugin import PluginManager
from cloudbot.util.mapping import KeyFoldDict, MapView
from tests.util.mock_config import MockConfig
from tests.util.mock_conn import MockClient
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterable, Mapping

    from sqlalchemy.ext.asyncio import AsyncEngine
    from watchdog.observers.api import BaseObserver

    from cloudbot.client import Client
    from cloudbot.event import IncomingEvent
    from cloudbot.reloader import ConfigReloader, PluginReloader
    from cloudbot.typedefs import StrPath
    from tests.util.mock_db import MockDB

_P = ParamSpec("_P")
_T = TypeVar("_T")


class MockBotArgs(TypedDict):
    config: NotRequired[dict[str, Any] | None]
    loop: NotRequired[AbstractEventLoop | None]
    db: NotRequired[MockDB | None]
    base_dir: NotRequired[StrPath | None]


class MockBot(AbstractBot):
    def __init__(
        self,
        *,
        config: dict[str, Any] | None = None,
        loop: AbstractEventLoop | None = None,
        db: MockDB,
        base_dir: StrPath,
    ) -> None:
        self.old_db: str | None = None
        self.do_db_migrate: bool = False
        self._base_dir = Path(base_dir)
        self._data_path: Path = self.base_dir / "data"
        self.data_dir: str = str(self.data_path)
        self._memory: defaultdict[str, Any] = defaultdict()
        self._plugin_dir = self.base_dir / "plugins"
        self._db_executor: ThreadPoolExecutor = ThreadPoolExecutor(
            thread_name_prefix="db-"
        )
        if loop:
            self.stopped_future: Awaitable[bool] | None = loop.create_future()
        else:
            self.stopped_future = None

        self._reloading_lock: asyncio.Lock = asyncio.Lock()

        self._async_db_engine: AsyncEngine = db.async_engine

        self._running = True
        self.logger: Logger = logging.getLogger("cloudbot")
        super().__init__(config=MockConfig(), loop=loop)

        if config is not None:
            self.config_manager.update(config)

        self._plugin_manager = PluginManager(self)
        self.plugin_reloading_enabled: bool = False
        self.config_reloading_enabled: bool = False
        self._observer = Observer()
        self.plugin_reloader: PluginReloader | None = None
        self.config_reloader: ConfigReloader | None = None
        self._repo_link = "https://github.com/foobar/baz"
        self._user_agent = "User agent"
        self._connections: KeyFoldDict[Client] = KeyFoldDict()
        self._connect_tasks: set[asyncio.Task[None]] = set()

    async def create_connections(
        self, *, skip_failed: bool = False
    ) -> list[Client]:
        return await CloudBot.create_connections(
            self.as_cloudbot(), skip_failed=skip_failed
        )

    @property
    @override
    def observer(self) -> BaseObserver:
        return self._observer

    @property
    @override
    def running(self) -> bool:
        return self._running

    @running.setter
    def running(self, value: bool) -> None:
        self._running = value

    @property
    @override
    def memory(self) -> defaultdict[str, Any]:
        return self._memory

    @property
    @override
    def base_dir(self) -> Path:
        return self._base_dir

    async def _start_connections(self, conns: Iterable[Client], /) -> None:
        await CloudBot._start_connections(self.as_cloudbot(), conns)

    def _start_connections_in_background(
        self, conns: Iterable[Client], /
    ) -> None:
        CloudBot._start_connections_in_background(self.as_cloudbot(), conns)

    async def _try_connect_logged(self, conn: Client) -> None:
        await CloudBot._try_connect_logged(self.as_cloudbot(), conn)

    @override
    def add_connection(self, name: str, conn: Client) -> None:
        CloudBot.add_connection(self.as_cloudbot(), name, conn)

    @property
    @override
    def connections(self) -> Mapping[str, Client]:
        return MapView(self._connections)

    @property
    @override
    def repo_link(self) -> str:
        return self._repo_link

    @property
    @override
    def user_agent(self) -> str:
        return self._user_agent

    @property
    @override
    def data_path(self) -> Path:
        return self._data_path

    @property
    @override
    def async_db_engine(self) -> AsyncEngine:
        return self._async_db_engine

    def get_plugin_manager(self) -> PluginManager:
        return self._plugin_manager

    def close(self) -> None:
        self.observer.stop()

    async def migrate_db(self, *, old_db_url: str) -> None:
        await CloudBot.migrate_db(self.as_cloudbot(), old_db_url=old_db_url)

    def as_cloudbot(self) -> CloudBot:
        return cast("CloudBot", cast("AbstractBot", self))

    @override
    async def process(self, event: IncomingEvent) -> None:
        raise NotImplementedError

    @property
    def plugin_dir(self) -> Path:
        return self._plugin_dir

    async def restart(self, reason: str | None = None) -> None:
        raise NotImplementedError

    async def stop(
        self, reason: str | None = None, *, restart: bool = False
    ) -> None:
        raise NotImplementedError

    async def reload_config(self) -> None:
        raise NotImplementedError

    @override
    async def run_in_db_worker_thread(
        self, func: Callable[_P, _T], /, *args: _P.args, **kwargs: _P.kwargs
    ) -> _T:
        """Run a synchronous function in a worker thread from the specified executor, awaiting its result asynchronously."""
        return await self.loop.run_in_executor(
            self._db_executor, partial(func, *args, **kwargs)
        )

    @override
    async def remove_connection(self, name: str) -> bool:
        return await CloudBot.remove_connection(self.as_cloudbot(), name)

    @override
    def get_client(self, name: str) -> type[Client]:
        if name == "irc":
            return MockIrcClient

        return MockClient


class MockBotFactory(Protocol):
    def __call__(self, **kwargs: Unpack[MockBotArgs]) -> MockBot: ...


MockApiKeys = MockBot
CloudBotLogCaptureFixture = pytest.LogCaptureFixture
