from __future__ import annotations

import asyncio
import gc
import importlib
import logging
import re
import signal
import sys
import threading
import time
import warnings
from abc import ABC, abstractmethod
from asyncio import AbstractEventLoop
from collections import defaultdict
from functools import partial
from logging import Logger
from pathlib import Path
from typing import TYPE_CHECKING, Any, Concatenate, Final, Self, final

import anyio
import anyio.to_thread
from anyio import CapacityLimiter, move_on_after
from sqlalchemy import delete, insert, make_url, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import create_async_engine
from typing_extensions import ParamSpec, TypeVar, deprecated, override
from watchdog.observers import Observer

from cloudbot.client import Client
from cloudbot.config import CloudBotConfig, Config, ConnConfig, clean_conn_name
from cloudbot.event import (
    CommandEvent,
    Event,
    EventType,
    IncomingEvent,
    RegexEvent,
)
from cloudbot.hook import Action
from cloudbot.permissions import Group, GroupMember, GroupPermission
from cloudbot.plugin import PluginManager
from cloudbot.reloader import ConfigReloader, PluginReloader
from cloudbot.util import CLIENT_ATTR, database, formatting
from cloudbot.util.database import create_table, get_table
from cloudbot.util.mapping import KeyFoldDict, MapView

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Iterable, Mapping

    from sqlalchemy import Connection, Table
    from sqlalchemy.ext.asyncio import AsyncEngine
    from watchdog.observers.api import BaseObserver

    from cloudbot.plugin_hooks import Hook
    from cloudbot.typedefs import AsyncCallable, StrPath

__all__ = ["AbstractBot", "CloudBot", "bot", "bot_instance"]

logger = logging.getLogger("cloudbot")

# How many seconds to wait for hooks in worker threads when stopping, this is the
# same as asyncio
# https://docs.python.org/3/library/asyncio-runner.html#asyncio.run
THREAD_SHUTDOWN_TIMEOUT: Final = 300

_ClientT = TypeVar("_ClientT", bound=Client)
_P = ParamSpec("_P")
_T = TypeVar("_T")


class AbstractBot(ABC):
    def __init__(
        self, *, config: Config, loop: AbstractEventLoop | None = None
    ) -> None:
        self._config: Config = config
        self._loop: AbstractEventLoop | None = loop
        self._main_thread_ident = threading.get_ident()

    async def create_core_tables(self) -> None:
        await self.create_tables(
            [get_table(cls) for cls in (Group, GroupPermission, GroupMember)]
        )

    async def create_tables(self, tables: Iterable[Table]) -> None:
        """Create any tables which don't exist yet"""
        async with self.async_db_engine.begin() as conn:
            for table in tables:
                await conn.run_sync(
                    partial(create_table, table, checkfirst=True)
                )

    def set_main_thread_ident(self) -> None:
        self._main_thread_ident = threading.get_ident()

    def run_coro_from_thread(
        self,
        func: AsyncCallable[_P, _T],
        /,
        *args: _P.args,
        **kwargs: _P.kwargs,
    ) -> _T:
        """Run a coroutine from a worker thread."""
        if threading.get_ident() == self._main_thread_ident:
            raise RuntimeError(
                "Calling run_coro_from_thread from the event loop will block! await the coroutine directly."
            )

        return asyncio.run_coroutine_threadsafe(
            func(*args, **kwargs), loop=self.loop
        ).result()

    async def run_in_worker_thread(
        self, func: Callable[_P, _T], /, *args: _P.args, **kwargs: _P.kwargs
    ) -> _T:
        """Run a synchronous function in a worker thread, awaiting its result asynchronously.

        If this is cancelled, it still waits for the function to finish. Otherwise,
        anything which is running when the bot stops would be killed part way through.
        """
        return await anyio.to_thread.run_sync(partial(func, *args, **kwargs))

    @abstractmethod
    async def run_in_db_worker_thread(
        self, func: Callable[_P, _T], /, *args: _P.args, **kwargs: _P.kwargs
    ) -> _T:
        """Run a synchronous function in a worker thread, using the separate limit for database threads."""
        raise NotImplementedError

    async def build_client(
        self,
        cls: Callable[Concatenate[AbstractBot, _P], _ClientT],
        /,
        *args: _P.args,
        **kwargs: _P.kwargs,
    ) -> _ClientT:
        out = cls(self, *args, **kwargs)
        await out.setup()
        return out

    @abstractmethod
    def get_client(self, name: str) -> type[Client]:
        raise NotImplementedError

    @property
    @deprecated(
        ".config is deprecated, access settings via .settings or the config manager via .config_manager"
    )
    def config(self) -> Config:
        return self.config_manager

    @property
    def config_manager(self) -> Config:
        return self._config

    @property
    def settings(self) -> CloudBotConfig:
        return self._config.config

    @property
    def loop(self) -> AbstractEventLoop:
        if self._loop is None:
            self._loop = asyncio.get_event_loop()

        return self._loop

    @deprecated(
        "Use settings.connection_map instead", category=DeprecationWarning
    )
    def get_connection_configs(self) -> KeyFoldDict[ConnConfig]:
        return self.settings.connection_map

    @abstractmethod
    def get_plugin_manager(self) -> PluginManager:
        raise NotImplementedError

    @property
    @abstractmethod
    def running(self) -> bool:
        raise NotImplementedError

    @property
    @abstractmethod
    def observer(self) -> BaseObserver:
        raise NotImplementedError

    @property
    @abstractmethod
    def async_db_engine(self) -> AsyncEngine:
        raise NotImplementedError

    @property
    @abstractmethod
    def plugin_dir(self) -> Path:
        raise NotImplementedError

    @property
    def plugin_manager(self) -> PluginManager:
        return self.get_plugin_manager()

    @final
    def admin_log(self, text: str) -> None:
        for conn in self.connections.values():
            if conn.connected:
                conn.admin_log(text, console=False)

    @abstractmethod
    async def process(self, event: IncomingEvent) -> None:
        raise NotImplementedError

    @abstractmethod
    async def stop(
        self, reason: str | None = None, *, restart: bool = False
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    async def restart(self, reason: str | None = None) -> None:
        raise NotImplementedError

    @abstractmethod
    async def reload_config(self) -> None:
        raise NotImplementedError

    @property
    @abstractmethod
    def repo_link(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def user_agent(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def connections(self) -> Mapping[str, Client]:
        raise NotImplementedError

    @abstractmethod
    def add_connection(self, name: str, conn: Client) -> None:
        raise NotImplementedError

    @abstractmethod
    async def remove_connection(self, name: str) -> bool:
        raise NotImplementedError

    @property
    @abstractmethod
    def base_dir(self) -> Path:
        raise NotImplementedError

    @property
    @abstractmethod
    def data_path(self) -> Path:
        raise NotImplementedError

    @property
    @abstractmethod
    def memory(self) -> defaultdict[str, Any]:
        raise NotImplementedError

    async def _create_connection(self, name: str, config: ConnConfig) -> Client:
        _type = config.type
        if clean_conn_name(config.name) != config.name:
            logger.warning(
                "[%s] Connection name %r contains unsupported characters, using %r instead",
                name,
                config.name,
                name,
            )

        conn = await self.build_client(
            self.get_client(_type),
            _type,
            name=name,
            nick=config.nick,
            config=config,
            channels=config.channels,
        )

        self.add_connection(name, conn)
        logger.debug("[%s] Created connection.", name)
        return conn


class GlobalBotNotSet(ValueError):
    def __init__(self) -> None:
        super().__init__("Not bot instance available")


class GlobalBotAlreadySet(ValueError):
    def __init__(self) -> None:
        super().__init__("There seems to already be a bot running!")


class BotInstanceHolder:
    def __init__(self) -> None:
        self._instance: AbstractBot | None = None

    def get_or_raise(self) -> AbstractBot:
        instance = self.get()
        if instance is None:
            raise GlobalBotNotSet

        return instance

    def get(self) -> AbstractBot | None:
        return self._instance

    def set(self, value: AbstractBot | None) -> None:
        self._instance = value

    @property
    @deprecated(
        ".config is deprecated, access settings via .settings or the config manager via .config_manager"
    )
    def config(self) -> Config:
        return self.config_manager

    @property
    def config_manager(self) -> Config:
        return self.get_or_raise().config_manager

    @property
    def settings(self) -> CloudBotConfig:
        return self.get_or_raise().settings


# Store a global instance of the bot to allow easier access to global data
bot_instance = BotInstanceHolder()
bot: BotInstanceHolder


def __getattr__(item: str) -> Any:
    if item == "bot":
        warnings.warn(
            "'bot' module-level value is deprecated, use 'bot_instance' instead.",
            DeprecationWarning,
        )
        return bot_instance

    raise AttributeError(item)


def get_cmd_regex(event: IncomingEvent) -> re.Pattern[str]:
    conn = event.conn
    if event.chan is None:
        raise ValueError("Chan not set on event")

    if event.nick is None:
        raise ValueError("Nick not set on event")

    is_pm = event.chan.lower() == event.nick.lower()
    command_prefix: str = re.escape(conn.config.command_prefix)
    conn_nick = re.escape(conn.nick)
    return re.compile(
        r"""
        ^
        # Prefix or nick
        (?:
            (?P<prefix>["""
        + command_prefix
        + r"""])"""
        + ("?" if is_pm else "")
        + r"""
            |
            """
        + conn_nick
        + r"""[,;:]+\s+
        )
        (?P<command>\w+)  # Command
        (?:$|\s+)
        (?P<text>.*)     # Text
        """,
        re.IGNORECASE | re.VERBOSE,
    )


def get_loop_factory(
    database_url: str,
) -> Callable[[], AbstractEventLoop] | None:
    """Get the event loop needed for the database, or None to use the default"""
    backend = make_url(database_url).get_backend_name()
    if sys.platform == "win32" and backend == "postgresql":
        # psycopg isn't compatible with the default event loop on Windows
        # https://www.psycopg.org/psycopg3/docs/advanced/async.html
        return asyncio.SelectorEventLoop

    return None


async def wait_for_threads(limiter: CapacityLimiter) -> None:
    """Wait until none of the limiter's worker threads are running"""
    borrowers: list[object] = []
    try:
        # Each thread uses a token until it finishes, so nothing is running once
        # this has all of them
        # https://anyio.readthedocs.io/en/stable/threads.html#adjusting-the-default-maximum-worker-thread-count
        for _ in range(int(limiter.total_tokens)):
            borrower = object()
            await limiter.acquire_on_behalf_of(borrower)
            borrowers.append(borrower)
    finally:
        for borrower in borrowers:
            limiter.release_on_behalf_of(borrower)


class CloudBot(AbstractBot):
    def __init__(
        self, *, loop: AbstractEventLoop | None = None, base_dir: StrPath
    ) -> None:
        if bot_instance.get():
            raise GlobalBotAlreadySet

        bot_instance.set(self)
        # basic variables
        self._base_dir: Path = Path(base_dir)
        self._plugin_dir: Path = self.base_dir / "plugins"
        self.start_time: float = time.time()
        self._running: bool = True
        self.clients: dict[str, type[Client]] = {}
        # future which will be called when the bot stopsIf you
        self.stopped_future: asyncio.Future[bool] | None = None
        self._reloading_lock: asyncio.Lock = asyncio.Lock()

        # stores each bot server connection
        # This is replaced, never mutated, so it's safe to iterate across awaits and threads
        self._connections: KeyFoldDict[Client] = KeyFoldDict()

        # connection attempts started at startup, or by a config reload
        self._connect_tasks: set[asyncio.Task[None]] = set()

        # the task which called `run`
        self._run_task: asyncio.Task[Any] | None = None
        # whether everything was cleaned up after the bot stopped
        self._closed: bool = False

        # for plugins
        self.logger: Logger = logger

        # for plugins to abuse
        self._memory: defaultdict[str, Any] = defaultdict()

        # declare and create data folder
        self._data_path: Path = self.base_dir / "data"

        if not self._data_path.exists():
            logger.debug("Data folder not found, creating.")
            self._data_path.mkdir(parents=True)

        # set up config
        super().__init__(config=Config(), loop=loop)
        logger.debug("Config system initialised.")

        self._db_thread_limiter: CapacityLimiter = CapacityLimiter(
            self.settings.db_thread_count
        )

        self.old_db: str | None = self.settings.old_database
        self.do_db_migrate: bool = self.settings.migrate_db

        # set values for reloading
        reloading_conf = self.settings.reloading
        self.plugin_reloading_enabled: bool = reloading_conf.plugin_reloading
        self.config_reloading_enabled: bool = reloading_conf.config_reloading

        # this doesn't REALLY need to be here but it's nice
        self._repo_link: str = self.settings.repo_link
        self._user_agent: str = self.settings.user_agent.format(
            repo_link=self.repo_link
        )

        # setup db
        db_path = self.settings.database
        self._async_db_engine: AsyncEngine = create_async_engine(
            database.get_async_url(db_path)
        )
        database.configure(self.async_db_engine)

        logger.debug("Database system initialised.")

        # Bot initialisation complete
        logger.debug("Bot setup completed.")

        # TODO: Move client load to init routine
        self.load_clients()

        self._observer: BaseObserver = Observer()

        self.plugin_reloader: PluginReloader | None = None
        if self.plugin_reloading_enabled:
            self.plugin_reloader = PluginReloader(self)

        self.config_reloader: ConfigReloader | None = None
        if self.config_reloading_enabled:
            self.config_reloader = ConfigReloader(self)

        self._plugin_manager = PluginManager(self)

    @property
    @override
    def observer(self) -> BaseObserver:
        return self._observer

    @property
    @override
    def running(self) -> bool:
        return self._running

    @override
    def add_connection(self, name: str, conn: Client) -> None:
        connections = KeyFoldDict[Client](self._connections)
        connections[name] = conn
        self._connections = connections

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
    def base_dir(self) -> Path:
        return self._base_dir

    @property
    @override
    def data_path(self) -> Path:
        return self._data_path

    @property
    @override
    def async_db_engine(self) -> AsyncEngine:
        return self._async_db_engine

    @override
    def get_plugin_manager(self) -> PluginManager:
        return self._plugin_manager

    @property
    def data_dir(self) -> str:
        warnings.warn(
            "data_dir has been replaced by data_path", DeprecationWarning
        )
        return str(self.data_path)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        if self._run_task is not None and self._run_task.cancelling() > 1:
            # Ctrl+C was pressed again, so don't wait for anything
            return

        try:
            if self.running:
                # There was an error, or the bot was cancelled
                await self.stop("Shutting down")
        finally:
            await self.close()

        self._closed = True

    def _close_clients(self) -> None:
        """Close all clients, and cancel any which are still connecting"""
        logger.debug("Closing clients")
        for connection in self._connections.values():
            try:
                connection.close()
            except Exception:
                logger.exception(
                    "[%s] Error closing connection.", connection.name
                )

        for task in self._connect_tasks:
            # This is called again by `close`, don't interrupt their cleanup
            if not task.cancelling():
                task.cancel()

        logger.debug("All clients closed")

    async def close(self) -> None:
        """Close all connections and unload all plugins.

        This is also called if there is an error in the bot, which could be
        before it finished starting. An error while closing one thing shouldn't
        stop the rest from being closed.
        """
        self._close_clients()
        await asyncio.gather(*self._connect_tasks, return_exceptions=True)

        logger.debug("Waiting for plugin unload")
        await self.plugin_manager.unload_all()
        logger.debug("Unload complete")

    async def _close_database(self) -> None:
        """Close the database connections.

        Hooks which are still running in worker threads can use the database, so
        this waits for them first. That needs the event loop, and so does closing
        the connections.
        https://docs.sqlalchemy.org/en/21/orm/extensions/asyncio.html#using-multiple-asyncio-event-loops
        """
        try:
            with move_on_after(THREAD_SHUTDOWN_TIMEOUT):
                default_limiter = (
                    anyio.to_thread.current_default_thread_limiter()
                )
                for limiter in (default_limiter, self._db_thread_limiter):
                    await wait_for_threads(limiter)
        finally:
            await self.async_db_engine.dispose()

    def run_forever(self) -> bool:
        """Run the bot in a new event loop, until it is stopped.

        Ctrl+C stops the bot, and it won't restart. It cancels `run()`, which
        cleans up, then `KeyboardInterrupt` is raised once that is done. A second
        Ctrl+C raises it immediately, and skips the rest of the cleanup except
        for closing the database. Only the second one is raised from here.
        https://docs.python.org/3/library/asyncio-runner.html#handling-keyboard-interruption

        :return: True if CloudBot should be restarted, False otherwise
        """
        if signal.getsignal(signal.SIGINT) is signal.SIG_IGN:
            # Shell scripts start background commands with SIGINT ignored, and
            # asyncio only handles it if the default handler is set
            # https://www.gnu.org/software/bash/manual/html_node/Signals.html
            # https://docs.python.org/3/library/asyncio-runner.html#handling-keyboard-interruption
            signal.signal(signal.SIGINT, signal.default_int_handler)

        try:
            return anyio.run(
                self.run,
                backend_options={
                    "loop_factory": get_loop_factory(self.settings.database)
                },
            )
        except KeyboardInterrupt:
            if not self._closed:
                raise

            logger.warning("Bot stopped by Ctrl+C")
            return False

    async def run(self) -> bool:
        """
        Starts CloudBot.
        This will load plugins, connect to IRC, and process input.

        Use `run_forever()` to start the bot outside of an event loop.

        Cancelling this stops the bot, `CancelledError` is raised once that is done.
        Cancelling it again skips the rest of the cleanup.

        :return: True if CloudBot should be restarted, False otherwise
        """
        self._loop = asyncio.get_running_loop()
        self.stopped_future = asyncio.Future[bool]()
        if self.settings.thread_count is not None:
            # This is only for the current event loop, so can't be set earlier
            limiter = anyio.to_thread.current_default_thread_limiter()
            limiter.total_tokens = self.settings.thread_count

        self.set_main_thread_ident()
        self._run_task = asyncio.current_task()
        try:
            return await self._run_until_stopped()
        finally:
            await self._close_database()

    async def _run_until_stopped(self) -> bool:
        """Run the bot, and stop it if this is cancelled"""
        # Cancelling this stops the bot in the same way as any other stop, so
        # plugins which are still loading can finish first. That needs the bot
        # to be in its own task, which isn't cancelled.
        task = asyncio.create_task(self._run())
        stop_task: asyncio.Task[None] | None = None
        cancelled: asyncio.CancelledError | None = None
        while not task.done():
            try:
                # Unlike awaiting the task, this doesn't cancel it
                # https://docs.python.org/3/library/asyncio-task.html#asyncio.wait
                await asyncio.wait([task])
            except asyncio.CancelledError as e:
                if cancelled is None:
                    stop_task = asyncio.create_task(self._stop_task(task))
                else:
                    task.cancel()

                cancelled = e

        if stop_task is not None:
            await stop_task

        restart = task.result()
        if cancelled is not None:
            raise cancelled

        return restart

    async def _run(self) -> bool:
        if self.stopped_future is None:
            raise ValueError("The bot must be started using run()")

        async with self:
            # Initializes the bot, plugins and connections
            await self._init_routine()
            # Wait till the bot stops. The stopped_future will be set to True to restart, False otherwise
            logger.debug("Init done")
            return await self.stopped_future

    async def _stop_task(self, task: asyncio.Task[bool]) -> None:
        """Stop the bot which is running in a task, or cancel it if that fails"""
        try:
            await self.stop("Shutting down")
        except Exception:
            logger.exception("Error stopping bot.")
            # It would never stop otherwise, this still runs the cleanup
            task.cancel()

    @override
    def get_client(self, name: str) -> type[Client]:
        return self.clients[name]

    def register_client(self, name: str, cls: type[Client]) -> None:
        self.clients[name] = cls

    async def create_connections(
        self, *, skip_failed: bool = False
    ) -> list[Client]:
        """Create a BotConnection for all the networks defined in the config

        :param skip_failed: Log and skip connections which can't be created, instead of raising
        """
        new_connections: list[Client] = []
        existing_connections = set(self.connections.keys())
        for name, config in self.settings.connection_map.items():
            if name in existing_connections:
                # Connection already exists, reload_configs() will handle it.
                continue

            try:
                new_conn = await self._create_connection(name, config)
            except Exception:
                if not skip_failed:
                    raise

                logger.exception("[%s] Unable to create connection.", name)
                continue

            new_connections.append(new_conn)

        return new_connections

    @override
    async def stop(
        self, reason: str | None = None, *, restart: bool = False
    ) -> None:
        """quits all networks and shuts the bot down"""
        logger.info("Stopping bot.")

        if self.config_reloader is not None:
            logger.debug("Stopping config reloader.")
            self.config_reloader.stop()

        if self.plugin_reloader is not None:
            logger.debug("Stopping plugin reloader.")
            self.plugin_reloader.stop()

        self.observer.stop()

        logger.debug("Stopping connect loops and shutting down clients")
        for connection in self._connections.values():
            connection.mark_closed()
            if not connection.connected:
                # Don't quit a connection that hasn't connected
                continue

            logger.debug("[%s] Closing connection.", connection.name)

            try:
                connection.quit(reason)
            except Exception:
                logger.exception(
                    "[%s] Error quitting connection.", connection.name
                )

        logger.debug("Done.")

        logger.debug("Sleeping to let clients quit")
        await anyio.sleep(1.0)  # wait for 'QUIT' calls to take affect
        logger.debug("Sleep done.")

        # The bot could still be waiting for other clients to connect, so this
        # can't wait for `run` to close them
        self._close_clients()

        # Make sure cleanup doesn't call stop() again
        self._running = False
        # Give the stopped_future a result, so that run() will exit
        logger.debug("Setting future result for shutdown")
        if self.stopped_future and not self.stopped_future.done():
            self.stopped_future.set_result(restart)

    @override
    async def restart(self, reason: str | None = None) -> None:
        """shuts the bot down and restarts it"""
        await self.stop(reason=reason, restart=True)

    async def _init_routine(self) -> None:
        if self.old_db and self.do_db_migrate:
            # This must happen before creating connections or running any hooks
            # as they add data to the new database. Only the table definitions
            # are needed, so the plugins are imported but not loaded.
            self.plugin_manager.get_plugin_tables(self.plugin_dir)
            await self.migrate_db(old_db_url=self.old_db)
            if self.stopped_future:
                self.stopped_future.set_result(False)

            return

        await self.create_core_tables()
        await self.create_connections()

        # Load plugins
        await self.plugin_manager.load_all(self.plugin_dir)

        # If we we're stopped while loading plugins, cancel that and just stop
        if not self.running:
            logger.info("Killed while loading, exiting")
            return

        if self.plugin_reloader is not None:
            # start plugin reloader
            self.plugin_reloader.start(str(self.plugin_dir))

        if self.config_reloader is not None:
            self.config_reloader.start()

        self.observer.start()

        # Connect to servers
        await self._start_connections(list(self._connections.values()))
        logger.debug("Connections created.")

        # Run a manual garbage collection cycle, to clean up any unused objects created during initialization
        gc.collect()

    async def _start_connections(
        self, connections: Iterable[Client], /
    ) -> None:
        tasks: list[asyncio.Task[None]] = []
        for conn in connections:
            if conn.config.enabled:
                conn.active = True

            task = asyncio.create_task(conn.try_connect())
            self._connect_tasks.add(task)
            task.add_done_callback(self._connect_tasks.discard)
            tasks.append(task)

        # Connect to servers
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            current_task = asyncio.current_task()
            if current_task is not None and current_task.cancelling():
                raise

            # Only the connection attempts were cancelled
            logger.info("Stopped while connecting")

    def _start_connections_in_background(
        self, connections: Iterable[Client], /
    ) -> None:
        """Start connections without waiting for them, as connecting retries until it succeeds"""
        for conn in connections:
            if conn.config.enabled:
                conn.active = True

            task = asyncio.create_task(self._try_connect_logged(conn))
            self._connect_tasks.add(task)
            task.add_done_callback(self._connect_tasks.discard)

    async def _try_connect_logged(self, conn: Client) -> None:
        try:
            await conn.try_connect()
        except Exception:
            logger.exception("[%s] Unable to connect.", conn.name)

    def load_clients(self) -> None:
        """
        Load all clients from the "clients" directory
        """
        for file in (Path(__file__).parent / "clients").rglob("*.py"):
            if file.name.startswith("_"):
                continue

            mod = importlib.import_module("cloudbot.clients." + file.stem)
            for obj in vars(mod).values():
                if not isinstance(obj, type):
                    continue

                try:
                    _type = getattr(obj, CLIENT_ATTR)
                except AttributeError:
                    continue

                self.register_client(_type, obj)

    @override
    async def process(self, event: IncomingEvent) -> None:
        run_before_tasks: list[Coroutine[None, None, bool]] = []
        tasks: list[Coroutine[None, None, bool]] = []
        halted = False

        def add_hook(
            hook: Hook[Any, Any], _event: Event, _run_before: bool = False
        ) -> bool:
            nonlocal halted
            if halted:
                return False

            if hook.clients and (
                _event.conn is None or _event.conn.type not in hook.clients
            ):
                return True

            coro = self.plugin_manager.launch(hook, _event)
            if _run_before:
                run_before_tasks.append(coro)
            else:
                tasks.append(coro)

            if hook.action is Action.HALTALL:
                halted = True
                return False

            return hook.action is not Action.HALTTYPE

        # Raw IRC hook
        for raw_hook in self.plugin_manager.catch_all_triggers:
            # run catch-all coroutine hooks before all others - TODO: Make this a plugin argument
            run_before = not raw_hook.threaded
            if not add_hook(
                raw_hook,
                Event.from_incoming_event(hook=raw_hook, incoming_event=event),
                _run_before=run_before,
            ):
                # The hook has an action of Action.HALT* so stop adding new tasks
                break

        if event.irc_command in self.plugin_manager.raw_triggers:
            for raw_hook in self.plugin_manager.raw_triggers[event.irc_command]:
                if not add_hook(
                    raw_hook,
                    Event.from_incoming_event(
                        hook=raw_hook, incoming_event=event
                    ),
                ):
                    # The hook has an action of Action.HALT* so stop adding new tasks
                    break

        # Event hooks
        if event.type in self.plugin_manager.event_type_hooks:
            for event_hook in self.plugin_manager.event_type_hooks[event.type]:
                if not add_hook(
                    event_hook,
                    Event.from_incoming_event(
                        hook=event_hook, incoming_event=event
                    ),
                ):
                    # The hook has an action of Action.HALT* so stop adding new tasks
                    break

        matched_command = False

        if (
            event.type is EventType.message
            and event.content is not None
            and event.nick is not None
        ):
            # Commands
            cmd_match = get_cmd_regex(event).match(event.content)

            if cmd_match:
                command_prefix = event.conn.config.command_prefix
                prefix: str = cmd_match.group("prefix") or command_prefix[0]
                command: str = cmd_match.group("command").lower()
                text: str = cmd_match.group("text").strip()

                potential_matches = event.conn.match_command(command)

                if potential_matches:
                    matched_command = True
                    if len(potential_matches) == 1:
                        command_hook = potential_matches[0][1]
                        command_event = CommandEvent(
                            hook=command_hook,
                            text=text,
                            triggered_command=command,
                            base_event=Event.from_incoming_event(
                                hook=command_hook, incoming_event=event
                            ),
                            cmd_prefix=prefix,
                        )
                        add_hook(command_hook, command_event)
                    else:
                        commands = sorted(
                            command for command, plugin in potential_matches
                        )
                        txt_list = formatting.get_text_list(commands)
                        event.conn.notice_or_pm(
                            message=f"Possible matches: {txt_list}",
                            target=event.nick,
                        )

        if event.type in (EventType.message, EventType.action):
            # Regex hooks
            regex_matched = False
            for regex, regex_hook in self.plugin_manager.regex_hooks:
                if not regex_hook.run_on_cmd and matched_command:
                    continue

                if regex_hook.only_no_match and regex_matched:
                    continue

                regex_match = regex.search(event.content)
                if regex_match:
                    regex_matched = True
                    regex_event = RegexEvent(
                        hook=regex_hook,
                        match=regex_match,
                        base_event=Event.from_incoming_event(
                            hook=regex_hook, incoming_event=event
                        ),
                    )
                    if not add_hook(regex_hook, regex_event):
                        # The hook has an action of Action.HALT* so stop adding new tasks
                        break

        # Run the tasks
        await asyncio.gather(*run_before_tasks)
        await asyncio.gather(*tasks)

    @override
    async def remove_connection(self, name: str) -> bool:
        if name not in self._connections:
            return False

        conn = self._connections[name]
        # Stop any pending connection attempts before disconnecting
        conn.mark_closed()
        conn.quit("Connection removed", set_inactive=True)
        with move_on_after(1):
            await conn.wait_for_disconnect()

        conn.close()
        connections = KeyFoldDict[Client](self._connections)
        del connections[name]
        self._connections = connections
        return True

    async def reload_config(self) -> None:
        async with self._reloading_lock:
            await self.config_manager.load_config()

            conn_configs = self.settings.connection_map
            # reload connections
            # Copy the connection map in case it's modified
            for connection in list(self.connections.values()):
                if connection.name not in conn_configs:
                    # Connection removed from config, shut it down
                    await self.remove_connection(connection.name)
                else:
                    await connection.reload()

            # Create newly-defined connections
            new_conns = await self.create_connections(skip_failed=True)
            # Don't wait for these to connect, an unreachable server would block all future reloads
            self._start_connections_in_background(new_conns)

            tasks = [
                self.plugin_manager.launch(hook, Event(bot=self, hook=hook))
                for hook in self.plugin_manager.config_hooks
            ]

            await asyncio.gather(*tasks)

    async def migrate_db(self, *, old_db_url: str) -> None:
        """Move all data from the old database to the current one

        Data is only removed from the old database once everything is copied

        This blocks the event loop while reading the old database, so can only
        be used before the bot has started
        """
        logger.info("Migrating database")
        with database.temporary_sync_engine(old_db_url) as engine:
            inspector = sa_inspect(engine)
            # Sorted so that rows are added before anything which references them
            tables = [
                table
                for table in database.metadata.sorted_tables
                if inspector.has_table(table.name)
            ]

            def copy_data(new_conn: Connection) -> None:
                with engine.begin() as old_conn:
                    for table in tables:
                        logger.info("Migrating table %s", table.name)
                        old_data = [
                            row._asdict()
                            for row in old_conn.execute(select(table))
                        ]
                        if not old_data:
                            continue

                        create_table(table, new_conn, checkfirst=True)
                        new_conn.execute(insert(table), old_data)

            async with self.async_db_engine.begin() as conn:
                await conn.run_sync(copy_data)

            with engine.begin() as old_conn:
                for table in reversed(tables):
                    old_conn.execute(delete(table))

    @property
    def plugin_dir(self) -> Path:
        return self._plugin_dir

    @property
    @override
    def memory(self) -> defaultdict[str, Any]:
        return self._memory

    @override
    async def run_in_db_worker_thread(
        self, func: Callable[_P, _T], /, *args: _P.args, **kwargs: _P.kwargs
    ) -> _T:
        """Run a synchronous function in a worker thread, using the separate limit for database threads."""
        return await anyio.to_thread.run_sync(
            partial(func, *args, **kwargs), limiter=self._db_thread_limiter
        )
