from __future__ import annotations

import threading
from contextlib import suppress
from functools import partial
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, call, patch

import anyio
import anyio.from_thread
import anyio.to_thread
import pytest
from irclib.parser import Message
from sqlalchemy import event as sa_event
from sqlalchemy import text
from typing_extensions import override

from cloudbot import hook
from cloudbot.event import CommandEvent, Event, EventType, IrcOutEvent
from cloudbot.permissions import PermissionManager
from tests.util.mock_conn import MockClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from tests.util import PatchImportModule
    from tests.util.mock_bot import MockBot


def test_event_copy() -> None:
    event = Event(
        bot=MagicMock(),
        conn=MagicMock(),
        hook=MagicMock(),
        event_type=EventType.join,
        channel="#foo",
        nick="foobar",
        user="user",
        host="host",
    )

    new_event = Event(base_event=event)

    assert event.bot is new_event.bot
    assert event.conn is new_event.conn
    assert event.hook is new_event.hook
    assert event.nick == new_event.nick
    assert len(event) == 18
    assert len(new_event) == len(event)


async def test_event_message_no_rarget(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, bot=mock_bot, hook=MagicMock())
    with pytest.raises(ValueError, match="Target must be specified"):
        event.message("foobar")

    assert conn.mock_calls == []


async def test_event_reply_no_rarget(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, bot=mock_bot, hook=MagicMock())
    with pytest.raises(ValueError, match="Target must be specified"):
        event.reply("foobar")

    assert conn.mock_calls == []


async def test_event_action_no_rarget(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, bot=mock_bot, hook=MagicMock())
    with pytest.raises(ValueError, match="Target must be specified"):
        event.action("foobar")

    assert conn.mock_calls == []


async def test_event_ctcp_no_rarget(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, bot=mock_bot, hook=MagicMock())
    with pytest.raises(ValueError, match="Target must be specified"):
        event.ctcp("foobar", "PING")

    assert conn.mock_calls == []


@pytest.mark.usefixtures("caplog_bot")
async def test_check_permission(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, mask="n!u@h", bot=mock_bot, hook=MagicMock())
    has_perm_mask = AsyncMock()
    has_perm_mask.return_value = True
    conn.permissions = MagicMock(
        has_perm_mask=has_perm_mask, spec=PermissionManager
    )
    res = await event.check_permission("foo")
    assert res is True
    assert has_perm_mask.mock_calls == [call("n!u@h", "foo", notice=True)]


@pytest.mark.usefixtures("caplog_bot")
async def test_check_permission_no_hooks(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, mask="n!u@h", bot=mock_bot, hook=MagicMock())
    res = await event.check_permission("foo")
    assert res is False
    assert conn.mock_calls == []


@pytest.mark.usefixtures("caplog_bot")
async def test_check_permission_hooks(
    mock_bot: MockBot, patch_import_module: PatchImportModule
) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, mask="n!u@h", bot=mock_bot, hook=MagicMock())

    @hook.permission("foo")
    def foo_perm() -> bool:
        return True

    mod = MockModule()

    mod.foo_perm = foo_perm
    patch_import_module.return_value = mod

    await mock_bot.plugin_manager.load_plugin(
        mock_bot.base_dir / "plugins" / "test.py"
    )

    res = await event.check_permission("foo")
    assert res is True
    assert conn.mock_calls == []


async def test_event_notice_with_rarget(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, bot=mock_bot, hook=MagicMock())
    event.notice("foobar", target="foo")

    assert conn.mock_calls == [("notice", ("foo", "foobar"), {})]


async def test_event_notice_with_target_avoid_notices(
    mock_bot: MockBot,
) -> None:
    conn = await mock_bot.build_client(MockClient)
    conn.config.avoid_notices = True
    event = Event(conn=conn, bot=mock_bot, hook=MagicMock())
    event.notice("foobar", target="foo")

    assert conn.mock_calls == [("message", ("foo", "foobar"), {})]


async def test_event_notice_no_rarget(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(conn=conn, bot=mock_bot, hook=MagicMock())
    with pytest.raises(ValueError, match="Target must be specified"):
        event.notice("foobar")

    assert conn.mock_calls == []


@pytest.mark.parametrize(
    ("reply_ping", "messages", "chan", "nick", "target", "calls"),
    [
        (True, [], "#foo", "bar", None, []),
        (
            True,
            ["test"],
            "#foo",
            "bar",
            None,
            [("message", ("#foo", "(bar) test"), {})],
        ),
        (
            False,
            ["test"],
            "#foo",
            "bar",
            None,
            [("message", ("#foo", "test"), {})],
        ),
        (
            True,
            ["test"],
            "bar",
            "bar",
            None,
            [("message", ("bar", "test"), {})],
        ),
        (
            True,
            ["test"],
            "bar",
            "bar",
            "baz",
            [("message", ("baz", "(bar) test"), {})],
        ),
    ],
)
async def test_reply(
    reply_ping: bool,
    messages: list[str],
    chan: str,
    nick: str,
    target: str | None,
    calls: tuple[str, tuple[Any, ...], dict[str, Any]],
    mock_bot: MockBot,
) -> None:
    conn = await mock_bot.build_client(MockClient)
    conn.config.reply_ping = reply_ping
    event = Event(
        channel=chan, conn=conn, nick=nick, bot=mock_bot, hook=MagicMock()
    )
    event.reply(*messages, target=target)
    assert conn.mock_calls == calls


async def test_event_message(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = Event(channel="#foo", conn=conn, bot=mock_bot, hook=MagicMock())
    event.message("foobar")
    assert conn.mock_calls == [("message", ("#foo", "foobar"), {})]


def test_irc_out_prepare_threaded(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(
        hook=_hook,
        line="PING foo",
        base_event=Event(bot=mock_bot, hook=MagicMock()),
    )
    event.prepare_threaded()
    assert event.parsed_line == Message(None, None, "PING", "foo")


def test_irc_out_prepare_error_threaded(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(
        hook=_hook, line="@", base_event=Event(bot=mock_bot, hook=MagicMock())
    )
    with patch("cloudbot.event.Message.parse") as mocked:
        mocked.side_effect = ValueError()
        event.prepare_threaded()

    assert event.parsed_line is None


async def test_irc_out_prepare(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(
        hook=_hook,
        line="PING foo",
        base_event=Event(bot=mock_bot, hook=MagicMock()),
    )
    await event.prepare()
    assert event.parsed_line == Message(None, None, "PING", "foo")


def test_get_irc_raw(mock_bot: MockBot) -> None:
    event = Event(irc_raw="foo", bot=mock_bot, hook=MagicMock())
    assert event.irc_raw == "foo"
    assert event["irc_raw"] == "foo"
    assert dict(event)["irc_raw"] == "foo"


async def test_irc_out_prepare_error(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(
        hook=_hook, line="@", base_event=Event(bot=mock_bot, hook=MagicMock())
    )
    with patch("cloudbot.event.Message.parse") as mocked:
        mocked.side_effect = ValueError()
        await event.prepare()

    assert event.parsed_line is None


async def test_notice_doc(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = CommandEvent(
        hook=MagicMock(doc=None),
        text="",
        triggered_command="foo",
        cmd_prefix=".",
        base_event=Event(
            conn=conn,
            bot=conn.bot,
            nick="bar",
            channel="#foo",
            hook=MagicMock(),
        ),
    )

    event.notice_doc()
    assert conn.mock_calls == [
        call.notice("bar", ".foo requires additional arguments.")
    ]


async def test_admin_log_single_conn(mock_bot: MockBot) -> None:
    conns = [
        await mock_bot.build_client(
            MockClient, name=f"conn{i}", connected=i % 2 == 0
        )
        for i in range(5)
    ]
    for conn in conns:
        mock_bot.add_connection(conn.name, conn)

    event = Event(bot=mock_bot, conn=conns[2], hook=MagicMock())
    event.admin_log("foobar", broadcast=False)
    assert conns[0].mock_calls == []
    assert conns[1].mock_calls == []
    assert conns[2].mock_calls == [
        ("admin_log", ("foobar",), {"console": True})
    ]
    assert conns[3].mock_calls == []
    assert conns[4].mock_calls == []


async def test_admin_log_single_conn_not_connected(mock_bot: MockBot) -> None:
    conns = [
        await mock_bot.build_client(
            MockClient, name=f"conn{i}", connected=i % 2 == 0
        )
        for i in range(5)
    ]
    for conn in conns:
        mock_bot.add_connection(conn.name, conn)

    event = Event(bot=mock_bot, conn=conns[1], hook=MagicMock())
    event.admin_log("foobar", broadcast=False)
    assert conns[0].mock_calls == []
    assert conns[1].mock_calls == []
    assert conns[2].mock_calls == []
    assert conns[3].mock_calls == []
    assert conns[4].mock_calls == []


async def test_admin_log_broadcast(mock_bot: MockBot) -> None:
    conns = [
        await mock_bot.build_client(
            MockClient, name=f"conn{i}", connected=i % 2 == 0
        )
        for i in range(5)
    ]
    for conn in conns:
        mock_bot.add_connection(conn.name, conn)

    event = Event(bot=mock_bot, conn=conns[2], hook=MagicMock())
    event.admin_log("foobar", broadcast=True)
    assert conns[0].mock_calls == [
        ("admin_log", ("foobar",), {"console": False})
    ]
    assert conns[1].mock_calls == []
    assert conns[2].mock_calls == [
        ("admin_log", ("foobar",), {"console": False})
    ]
    assert conns[3].mock_calls == []
    assert conns[4].mock_calls == [
        ("admin_log", ("foobar",), {"console": False})
    ]


def test_no_bot_no_base_event_not_allowed() -> None:
    with pytest.raises(
        TypeError,
        match="Bot can't be None, either pass it directly or via base_event",
    ):
        # pyrefly: ignore[no-matching-overload]
        Event(base_event=None, hook=MagicMock(), conn=MagicMock())


def test_no_hook_no_base_event_not_allowed() -> None:
    with pytest.raises(
        TypeError,
        match="Hook can't be None, either pass it directly or via base_event",
    ):
        # pyrefly: ignore[no-matching-overload]
        Event(base_event=None, bot=MagicMock(), conn=MagicMock())


def test_bot_none_no_base_event_not_allowed() -> None:
    with pytest.raises(
        TypeError,
        match="Bot can't be None, either pass it directly or via base_event",
    ):
        # pyrefly: ignore[no-matching-overload]
        Event(base_event=None, bot=None, hook=MagicMock(), conn=MagicMock())


def test_hook_none_no_base_event_not_allowed() -> None:
    with pytest.raises(
        TypeError,
        match="Hook can't be None, either pass it directly or via base_event",
    ):
        # pyrefly: ignore[no-matching-overload]
        Event(base_event=None, bot=MagicMock(), hook=None, conn=MagicMock())


class MyEvent(Event):
    def __init__(self, base_event: Event) -> None:
        super().__init__(base_event=base_event)
        self.calls: list[str] = []

    @override
    async def prepare(self) -> None:
        self.calls.append("prepare")

    @override
    async def close(self) -> None:
        self.calls.append("close")

    @override
    def prepare_threaded(self) -> None:
        self.calls.append("prepare_threaded")

    @override
    def close_threaded(self) -> None:
        self.calls.append("close_threaded")


class TestSession:
    """Test async_session/threaded_session context managers."""

    async def test_async_prepares_and_closes(self) -> None:
        event = MyEvent(base_event=Event(bot=MagicMock(), hook=MagicMock()))

        async with event.async_session():
            assert event.calls == ["prepare"]

        assert event.calls == ["prepare", "close"]

    async def test_async_prepares_and_closes_on_error(self):
        event = MyEvent(base_event=Event(bot=MagicMock(), hook=MagicMock()))

        with suppress(ValueError):
            async with event.async_session():
                assert event.calls == ["prepare"]
                raise ValueError

        assert event.calls == ["prepare", "close"]

    async def test_sync_prepares_and_closes(self) -> None:
        event = MyEvent(base_event=Event(bot=MagicMock(), hook=MagicMock()))

        with event.threaded_session():
            assert event.calls == ["prepare_threaded"]

        assert event.calls == ["prepare_threaded", "close_threaded"]

    def test_sync_prepares_and_closes_on_error(self):
        event = MyEvent(base_event=Event(bot=MagicMock(), hook=MagicMock()))

        with suppress(ValueError), event.threaded_session():
            assert event.calls == ["prepare_threaded"]
            raise ValueError

        assert event.calls == ["prepare_threaded", "close_threaded"]


@pytest.mark.usefixtures("mock_db")
class TestDatabaseSession:
    """Test the sessions opened for hooks which require them"""

    @staticmethod
    def make_event(bot: MockBot, *args: str) -> Event:
        return Event(bot=bot, hook=MagicMock(required_args=args))

    async def test_not_required(self, mock_bot: MockBot) -> None:
        event = self.make_event(mock_bot)
        async with event.async_session():
            with pytest.raises(ValueError, match="DB not initialized"):
                _ = event.async_db

            with pytest.raises(ValueError, match="DB not initialized"):
                _ = event["db"]

    async def test_async_db_only(self, mock_bot: MockBot) -> None:
        event = self.make_event(mock_bot, "async_db")
        async with event.async_session():
            assert await event.async_db.scalar(text("SELECT 1")) == 1
            with pytest.raises(ValueError, match="DB not initialized"):
                _ = event["db"]

    async def test_shared_session(self, mock_bot: MockBot) -> None:
        event = self.make_event(mock_bot, "db", "async_db")
        async with event.async_session():
            await mock_bot.run_in_worker_thread(
                event["db"].execute, text("SELECT 1")
            )
            assert event.async_db.in_transaction()

    async def test_db_deprecated(self, mock_bot: MockBot) -> None:
        event = self.make_event(mock_bot, "db")
        async with event.async_session():
            with pytest.deprecated_call(match="use async_db instead"):
                db = event.db  # pyrefly: ignore[deprecated]

            assert db is event["db"]

    async def test_closed(self, mock_bot: MockBot) -> None:
        event = self.make_event(mock_bot, "db", "async_db")
        async with event.async_session():
            session = event.async_db
            await session.execute(text("SELECT 1"))

        assert not session.in_transaction()
        with pytest.raises(ValueError, match="DB not initialized"):
            _ = event.async_db

        with pytest.raises(ValueError, match="DB not initialized"):
            _ = event["db"]

    async def test_closed_on_cancel(self, mock_bot: MockBot) -> None:
        event = self.make_event(mock_bot, "async_db")
        started = anyio.Event()
        sessions: list[AsyncSession] = []

        async def run() -> None:
            async with event.async_session():
                sessions.append(event.async_db)
                await event.async_db.execute(text("SELECT 1"))
                started.set()
                await anyio.sleep_forever()

        with anyio.fail_after(10):
            async with anyio.create_task_group() as tg:
                tg.start_soon(run)
                await started.wait()
                assert sessions[0].in_transaction()
                tg.cancel_scope.cancel()

        assert not sessions[0].in_transaction()

    async def test_closed_on_unload(
        self, mock_bot: MockBot, patch_import_module: PatchImportModule
    ) -> None:
        """Unloading a plugin cancels the tasks for its hooks"""
        started = anyio.Event()
        closed = anyio.Event()
        sessions: list[AsyncSession] = []

        def on_transaction_end(_session: object, _transaction: object) -> None:
            closed.set()

        @hook.periodic(60, initial_interval=0)
        async def periodic(async_db: AsyncSession) -> None:
            sessions.append(async_db)
            sa_event.listen(
                async_db.sync_session,
                "after_transaction_end",
                on_transaction_end,
            )
            await async_db.execute(text("SELECT 1"))
            started.set()
            await anyio.sleep_forever()

        patch_import_module.return_value = MockModule(periodic=periodic)
        path = mock_bot.plugin_dir / "test.py"
        await mock_bot.plugin_manager.load_plugin(path)
        with anyio.fail_after(10):
            await started.wait()
            assert sessions[0].in_transaction()
            await mock_bot.plugin_manager.unload_plugin(path)
            await closed.wait()

    async def test_threaded_open_until_thread_finishes(
        self, mock_bot: MockBot
    ) -> None:
        """Cancelling a hook doesn't stop its thread, so the session must stay usable"""
        event = self.make_event(mock_bot, "db", "async_db")
        started = anyio.Event()
        finished = threading.Event()
        resume = threading.Event()
        sessions: list[AsyncSession] = []
        results: list[int] = []

        def run() -> None:
            with event.threaded_session():
                sessions.append(event.async_db)
                event["db"].execute(text("SELECT 1"))
                anyio.from_thread.run_sync(started.set)
                resume.wait(10)
                results.append(event["db"].scalar(text("SELECT 2")))

            finished.set()

        with anyio.fail_after(10):
            async with anyio.create_task_group() as tg:
                tg.start_soon(
                    partial(
                        anyio.to_thread.run_sync, run, abandon_on_cancel=True
                    )
                )
                await started.wait()
                tg.cancel_scope.cancel()

        assert sessions[0].in_transaction()
        resume.set()
        assert await mock_bot.run_in_worker_thread(finished.wait, 10)
        assert results == [2]
        assert not sessions[0].in_transaction()
