"""Tests for starting and stopping a real bot"""

from __future__ import annotations

import asyncio
import signal
import sys
import threading
import time
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, call, patch

import anyio.from_thread
import anyio.lowlevel
import pytest

# `Lifecycle.run` patches `anyio.sleep`, which doesn't affect this
from anyio import Event, sleep
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from cloudbot.bot import CloudBot, get_loop_factory
from cloudbot.client import ClientConnectError
from cloudbot.clients.irc import IrcClient
from tests.util.mock_config import MockConfig
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator
    from pathlib import Path

    from tests.util.mock_bot import CloudBotLogCaptureFixture
    from tests.util.mock_db import MockDB


def press_ctrl_c() -> None:
    """Send Ctrl+C once the event loop is idle"""
    asyncio.get_running_loop().call_later(
        0.01, signal.raise_signal, signal.SIGINT
    )


class Lifecycle:
    """A bot without any plugins, which records how it is shut down"""

    def __init__(self, bot: CloudBot) -> None:
        self.bot = bot
        self.clients: list[MockClient] = []
        self.on_load: Callable[[], Awaitable[None]] | None = None
        self.unload_all = AsyncMock()

    async def create_connections(self) -> None:
        for name in ("first", "second"):
            client = await self.bot.build_client(MockClient, name=name)
            self.bot.add_connection(name, client)
            self.clients.append(client)

    async def load_all(self, _plugin_dir: Path) -> None:
        if self.on_load is not None:
            await self.on_load()

    def run(self) -> bool:
        with (
            patch.object(
                self.bot, "create_connections", self.create_connections
            ),
            patch.object(self.bot.plugin_manager, "load_all", self.load_all),
            patch.object(
                self.bot.plugin_manager, "unload_all", self.unload_all
            ),
            # Don't wait for clients to quit
            patch("cloudbot.bot.anyio.sleep", AsyncMock()),
        ):
            return self.bot.run_forever()

    def get_calls(self, client: MockClient) -> list[str]:
        return [name for name, _, _ in client.mock_calls]

    def assert_shut_down(self) -> None:
        assert not self.bot.running
        for client in self.clients:
            assert call.quit("Shutting down", True) in client.mock_calls
            assert self.get_calls(client)[-1] == "close"

        assert self.unload_all.mock_calls == [call()]


async def create_irc_clients(bot: CloudBot, *names: str) -> None:
    """Add IRC clients, which are connected once the plugins are loaded"""
    bot.config_manager.update(
        {
            "connections": [
                {
                    "type": "irc",
                    "name": name,
                    "nick": "TestBot",
                    "connection": {"server": "irc.example.com"},
                }
                for name in names
            ]
        }
    )
    await CloudBot.create_connections(bot)


@pytest.fixture
def lifecycle(tmp_path: Path, mock_db: MockDB) -> Generator[Lifecycle]:  # noqa: ARG001 # resets the global session
    config: dict[str, Any] = {
        "connections": [],
        "database": f"sqlite:///{tmp_path / 'bot.db'}",
        "reloading": {"plugin_reloading": False, "config_reloading": False},
    }
    with patch("cloudbot.bot.Config", return_value=MockConfig(config)):
        yield Lifecycle(CloudBot(base_dir=tmp_path))


class TestStop:
    @pytest.mark.parametrize("restart", [True, False])
    def test_result(self, lifecycle: Lifecycle, restart: bool) -> None:
        async def stop() -> None:
            await lifecycle.bot.stop("Bye", restart=restart)

        lifecycle.on_load = stop
        assert lifecycle.run() is restart
        for client in lifecycle.clients:
            # It was already stopped, so shouldn't quit again
            assert lifecycle.get_calls(client).count("quit") == 1
            assert call.quit("Bye", True) in client.mock_calls
            assert lifecycle.get_calls(client)[-1] == "close"

        assert lifecycle.unload_all.mock_calls == [call()]

    def test_while_connecting(self, lifecycle: Lifecycle) -> None:
        """One slow connection shouldn't stop the others from being closed"""
        cancelled: list[str] = []
        tasks: list[asyncio.Task[None]] = []

        async def connect(
            client: IrcClient,
            timeout: float | None = None,  # noqa: ARG001, ASYNC109
        ) -> None:
            async def stop() -> None:
                await lifecycle.bot.stop("Bye", restart=True)
                # Before `run` does anything
                for other in lifecycle.clients:
                    assert lifecycle.get_calls(other)[-1] == "close"

            tasks.append(asyncio.create_task(stop()))
            try:
                # Only times out if this isn't cancelled
                await sleep(10)
            except asyncio.CancelledError:
                cancelled.append(client.name)
                raise

        async def on_load() -> None:
            await create_irc_clients(lifecycle.bot, "slow")

        lifecycle.on_load = on_load
        with patch.object(IrcClient, "connect", connect):
            assert lifecycle.run() is True

        assert cancelled == ["slow"]
        for task in tasks:
            task.result()

        assert lifecycle.unload_all.mock_calls == [call()]


class TestCtrlC:
    def test_running(self, lifecycle: Lifecycle) -> None:
        async def on_load() -> None:
            press_ctrl_c()

        lifecycle.on_load = on_load
        assert lifecycle.run() is False
        lifecycle.assert_shut_down()

    def test_loading_plugins(self, lifecycle: Lifecycle) -> None:
        """Plugins should finish loading, so that their `on_stop` hooks run"""
        events: list[str] = []

        async def on_load() -> None:
            press_ctrl_c()
            await sleep(0.1)
            events.append("loaded")

        lifecycle.on_load = on_load
        lifecycle.unload_all.side_effect = lambda: events.append("unloaded")
        assert lifecycle.run() is False
        assert events == ["loaded", "unloaded"]
        lifecycle.assert_shut_down()

    def test_twice_loading_plugins(self, lifecycle: Lifecycle) -> None:
        events: list[str] = []

        async def on_load() -> None:
            press_ctrl_c()
            await sleep(0.1)
            press_ctrl_c()
            try:
                # Only times out if this isn't cancelled
                await sleep(10)
            except asyncio.CancelledError:
                events.append("cancelled")
                raise

        lifecycle.on_load = on_load
        with pytest.raises(KeyboardInterrupt):
            lifecycle.run()

        assert events == ["cancelled"]
        assert lifecycle.unload_all.mock_calls == []

    def test_retrying_connection(self, lifecycle: Lifecycle) -> None:
        """The retry loop should end, instead of waiting to try again"""
        attempts = 0

        async def connect(
            client: IrcClient,
            timeout: float | None = None,  # noqa: ARG001, ASYNC109
        ) -> None:
            nonlocal attempts
            attempts += 1
            if attempts > 1:
                # Stop retrying, so that a failure doesn't hang the tests
                client.active = False

            press_ctrl_c()
            raise OSError("Unreachable")

        async def on_load() -> None:
            await create_irc_clients(lifecycle.bot, "net")

        lifecycle.on_load = on_load
        with (
            patch.object(IrcClient, "connect", connect),
            patch("cloudbot.clients.irc.random.randrange", return_value=30),
        ):
            assert lifecycle.run() is False

        assert attempts == 1
        lifecycle.assert_shut_down()

    def test_already_stopping(self, lifecycle: Lifecycle) -> None:
        """The cleanup should still finish, but the bot shouldn't restart"""
        events: list[str] = []

        async def unload_all() -> None:
            press_ctrl_c()
            try:
                await sleep(0.1)
            except asyncio.CancelledError:
                events.append("cancelled")
                raise

            events.append("unloaded")

        async def on_load() -> None:
            await lifecycle.bot.stop("Bye", restart=True)

        lifecycle.on_load = on_load
        lifecycle.unload_all.side_effect = unload_all
        assert lifecycle.run() is False
        assert events == ["unloaded"]

    def test_twice(self, lifecycle: Lifecycle) -> None:
        """The second one should stop the bot without waiting for the cleanup"""
        events: list[str] = []

        async def unload_all() -> None:
            press_ctrl_c()
            try:
                # Only times out if this isn't cancelled
                await sleep(10)
            except asyncio.CancelledError:
                events.append("cancelled")
                raise

            events.append("unloaded")

        async def on_load() -> None:
            press_ctrl_c()

        lifecycle.on_load = on_load
        lifecycle.unload_all.side_effect = unload_all
        with pytest.raises(KeyboardInterrupt):
            lifecycle.run()

        assert events == ["cancelled"]

    def test_closing_database(self, lifecycle: Lifecycle) -> None:
        bot = lifecycle.bot
        close_database = bot._close_database

        async def interrupted() -> None:
            signal.raise_signal(signal.SIGINT)
            await close_database()

        async def on_load() -> None:
            await bot.stop("Bye", restart=True)

        lifecycle.on_load = on_load
        pool = bot.async_db_engine.pool
        with patch.object(bot, "_close_database", interrupted):
            assert lifecycle.run() is False

        # This is replaced when the engine is closed
        assert bot.async_db_engine.pool is not pool

    def test_ignored_by_shell(self, lifecycle: Lifecycle) -> None:
        """Shell scripts start background commands with SIGINT ignored"""
        tasks: list[asyncio.Task[None]] = []

        async def stop() -> None:
            # Only used if SIGINT is ignored
            await sleep(5)
            await lifecycle.bot.stop("Timed out")

        async def on_load() -> None:
            tasks.append(asyncio.create_task(stop()))
            press_ctrl_c()

        lifecycle.on_load = on_load
        original = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            assert lifecycle.run() is False
        finally:
            signal.signal(signal.SIGINT, original)

        lifecycle.assert_shut_down()


class TestErrors:
    def test_startup(self, lifecycle: Lifecycle) -> None:
        async def on_load() -> None:
            raise ValueError("Unable to load")

        lifecycle.on_load = on_load
        with pytest.raises(ValueError, match="Unable to load"):
            lifecycle.run()

        lifecycle.assert_shut_down()

    def test_connecting(self, lifecycle: Lifecycle) -> None:
        """Other clients shouldn't be able to connect during the cleanup"""
        events: list[str] = []

        async def connect(
            client: IrcClient,
            timeout: float | None = None,  # noqa: ARG001, ASYNC109
        ) -> None:
            if client.name == "bad":
                raise ValueError("foo")

            await sleep(0.05)
            events.append("connected")

        async def unload_all() -> None:
            await sleep(0.1)
            events.append("unloaded")

        async def on_load() -> None:
            await create_irc_clients(lifecycle.bot, "bad", "slow")

        lifecycle.on_load = on_load
        lifecycle.unload_all.side_effect = unload_all
        with (
            patch.object(IrcClient, "connect", connect),
            pytest.raises(ClientConnectError),
        ):
            lifecycle.run()

        assert events == ["unloaded"]
        assert all(
            client.closed for client in lifecycle.bot.connections.values()
        )

    @pytest.mark.parametrize(
        ("method", "message"),
        [
            ("quit", "[first] Error quitting connection."),
            ("close", "[first] Error closing connection."),
        ],
    )
    def test_client(
        self,
        lifecycle: Lifecycle,
        caplog_bot: CloudBotLogCaptureFixture,
        method: str,
        message: str,
    ) -> None:
        """An error from one client shouldn't affect the others"""

        async def on_load() -> None:
            getattr(lifecycle.clients[0]._mock, method).side_effect = ValueError
            press_ctrl_c()

        lifecycle.on_load = on_load
        assert lifecycle.run() is False
        lifecycle.assert_shut_down()
        assert message in caplog_bot.messages

    def test_stop(self, lifecycle: Lifecycle) -> None:
        """Everything should still be closed if the bot can't be stopped"""

        async def on_load() -> None:
            press_ctrl_c()

        lifecycle.on_load = on_load
        with (
            patch.object(
                lifecycle.bot.observer, "stop", side_effect=ValueError("foo")
            ),
            pytest.raises(ValueError, match="foo"),
        ):
            lifecycle.run()

        for client in lifecycle.clients:
            assert lifecycle.get_calls(client)[-1] == "close"

        assert lifecycle.unload_all.mock_calls == [call()]


class TestCleanup:
    def test_waits_for_connect_tasks(self, lifecycle: Lifecycle) -> None:
        """Connection attempts from a config reload should end before plugins are unloaded"""
        events: list[str] = []

        async def try_connect() -> None:
            events.append("connecting")
            try:
                await Event().wait()
            finally:
                await anyio.lowlevel.checkpoint()
                events.append("cancelled")

        async def on_load() -> None:
            client = await lifecycle.bot.build_client(MockClient, name="new")
            with patch.object(client, "try_connect", try_connect):
                lifecycle.bot._start_connections_in_background([client])
                await anyio.lowlevel.checkpoint()

            press_ctrl_c()

        lifecycle.on_load = on_load
        lifecycle.unload_all.side_effect = lambda: events.append("unloaded")
        assert lifecycle.run() is False
        assert events == ["connecting", "cancelled", "unloaded"]

    @pytest.mark.parametrize("fail", [True, False])
    def test_closes_database(self, lifecycle: Lifecycle, fail: bool) -> None:
        bot = lifecycle.bot

        async def on_load() -> None:
            if fail:
                raise ValueError("foo")

            await bot.stop()

        lifecycle.on_load = on_load
        pool = bot.async_db_engine.pool
        if fail:
            with pytest.raises(ValueError, match="foo"):
                lifecycle.run()
        else:
            lifecycle.run()

        # This is replaced when the engine is closed
        assert bot.async_db_engine.pool is not pool

    @pytest.mark.parametrize("db_thread", [True, False])
    def test_waits_for_worker_threads(
        self, lifecycle: Lifecycle, db_thread: bool
    ) -> None:
        """Hooks which are still running can use the database"""
        bot = lifecycle.bot
        tasks: list[asyncio.Task[None]] = []
        unloaded = threading.Event()
        results: list[object] = []

        async def query() -> object:
            async with bot.async_db_engine.connect() as conn:
                return await conn.scalar(text("SELECT 5"))

        def hook(started: Event) -> None:
            anyio.from_thread.run_sync(started.set)
            assert unloaded.wait(5)
            # Give the bot time to close the database, if it doesn't wait
            time.sleep(0.05)
            results.append(bot.run_coro_from_thread(query))

        async def on_load() -> None:
            started = Event()
            run = (
                bot.run_in_db_worker_thread
                if db_thread
                else bot.run_in_worker_thread
            )
            tasks.append(asyncio.create_task(run(hook, started)))
            await started.wait()
            await bot.stop()

        def unload_all() -> None:
            # Unloading a plugin cancels its hooks
            tasks[0].cancel()
            unloaded.set()

        pool = bot.async_db_engine.pool
        lifecycle.on_load = on_load
        lifecycle.unload_all.side_effect = unload_all
        assert lifecycle.run() is False
        assert results == [5]
        new_pool = bot.async_db_engine.pool
        assert new_pool is not pool
        # Nothing connected after it was closed
        assert isinstance(new_pool, QueuePool)
        assert new_pool.checkedin() == 0

    @pytest.mark.parametrize("ctrl_c", [True, False])
    def test_stuck_thread(
        self,
        lifecycle: Lifecycle,
        monkeypatch: pytest.MonkeyPatch,
        ctrl_c: bool,
    ) -> None:
        """The database should be closed if a hook doesn't finish in time"""
        bot = lifecycle.bot
        pool = bot.async_db_engine.pool
        unloaded = threading.Event()
        closed: list[bool] = []
        tasks: list[asyncio.Task[None]] = []

        def hook(started: Event) -> None:
            anyio.from_thread.run_sync(started.set)
            assert unloaded.wait(5)
            deadline = time.monotonic() + 2
            while (
                bot.async_db_engine.pool is pool and time.monotonic() < deadline
            ):
                time.sleep(0.01)

            closed.append(bot.async_db_engine.pool is not pool)

        async def on_load() -> None:
            started = Event()
            tasks.append(
                asyncio.create_task(bot.run_in_worker_thread(hook, started))
            )
            await started.wait()
            await bot.stop()

        close_database = bot._close_database

        async def interrupted() -> None:
            # This is only handled once it is waiting for the hook
            press_ctrl_c()
            await close_database()

        if ctrl_c:
            monkeypatch.setattr(bot, "_close_database", interrupted)
        else:
            monkeypatch.setattr("cloudbot.bot.THREAD_SHUTDOWN_TIMEOUT", 0.05)

        lifecycle.on_load = on_load
        lifecycle.unload_all.side_effect = unloaded.set
        assert lifecycle.run() is False
        assert closed == [True]


class TestGetLoopFactory:
    @pytest.mark.parametrize("platform", ["linux", "win32"])
    def test_sqlite(
        self, monkeypatch: pytest.MonkeyPatch, platform: str
    ) -> None:
        monkeypatch.setattr(sys, "platform", platform)
        assert get_loop_factory("sqlite:///cloudbot.db") is None

    def test_postgres(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "platform", "linux")
        assert get_loop_factory("postgresql://localhost/foo") is None

    @pytest.mark.parametrize("scheme", ["postgresql", "postgresql+psycopg"])
    def test_postgres_windows(
        self, monkeypatch: pytest.MonkeyPatch, scheme: str
    ) -> None:
        monkeypatch.setattr(sys, "platform", "win32")
        factory = get_loop_factory(f"{scheme}://localhost/foo")
        assert factory is asyncio.SelectorEventLoop

    def test_used(self, lifecycle: Lifecycle) -> None:
        loops: list[asyncio.AbstractEventLoop] = []

        def loop_factory() -> asyncio.AbstractEventLoop:
            loop = asyncio.SelectorEventLoop()
            loops.append(loop)
            return loop

        async def on_load() -> None:
            assert asyncio.get_running_loop() is loops[0]
            await lifecycle.bot.stop()

        lifecycle.on_load = on_load
        with patch("cloudbot.bot.get_loop_factory", return_value=loop_factory):
            assert lifecycle.run() is False

        assert len(loops) == 1
