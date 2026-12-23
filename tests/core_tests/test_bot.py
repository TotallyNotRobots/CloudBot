from __future__ import annotations

import asyncio
from contextlib import contextmanager
from itertools import product
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from irclib.parser import ParamList
from sqlalchemy import Column, String, Table

import cloudbot.bot
from cloudbot import hook
from cloudbot.bot import (
    CloudBot,
    GlobalBotAlreadySet,
    GlobalBotNotSet,
    clean_name,
    get_cmd_regex,
)
from cloudbot.client import Client
from cloudbot.config import ConnConfig
from cloudbot.event import EventType, IncomingEvent
from cloudbot.hook import (
    Action,
    CommandFuncHook,
    ConfigFuncHook,
    EventFuncHook,
    Priority,
    RawFuncHook,
)
from cloudbot.plugin_hooks import (
    CommandHook,
    ConfigHook,
    EventHook,
    Hook,
    RawHook,
)
from cloudbot.util import database
from cloudbot.util.database import create_table
from tests.util.mock_bot import MockBot, MockBotFactory
from tests.util.mock_config import MockConfig
from tests.util.mock_conn import MockClient
from tests.util.mock_db import MockDB

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


@pytest.mark.asyncio
async def test_loop_not_set_in_loop(tmp_path: Path, mock_db: MockDB) -> None:
    bot = MockBot(base_dir=tmp_path, db=mock_db)
    assert bot.loop is not None


def test_loop_not_set_out_of_loop(tmp_path: Path, mock_db: MockDB) -> None:
    bot = MockBot(base_dir=tmp_path, db=mock_db)
    with pytest.raises(RuntimeError, match="no current event loop"):
        assert bot.loop is not None


@pytest.mark.asyncio
async def test_get_connection_configs(mock_bot_factory: MockBotFactory) -> None:
    mock_bot = mock_bot_factory(
        config={"connections": [{"name": "foo", "nick": "bar"}]}
    )
    assert mock_bot.get_connection_configs() == {
        "foo": ConnConfig(name="foo", nick="bar")
    }


@pytest.mark.asyncio
async def test_get_connection_configs_with_dupes(
    mock_bot_factory: MockBotFactory,
) -> None:
    mock_bot = mock_bot_factory(
        config={
            "connections": [
                {"name": "foo", "nick": "foo"},
                {"name": "FOO", "nick": "foo"},
            ]
        }
    )
    with pytest.raises(
        ValueError,
        match="Duplicate connection names found after sanitize: 'FOO' and 'foo'",
    ):
        assert mock_bot.get_connection_configs() == {"foo": {"name": "FOO"}}


def test_no_instance_config() -> None:
    cloudbot.bot.bot_instance.set(None)
    with pytest.raises(GlobalBotNotSet):
        _ = cloudbot.bot.bot_instance.config_manager


def test_deprecated_bot_var() -> None:
    with pytest.deprecated_call():
        _ = cloudbot.bot.bot.get()


@pytest.mark.asyncio
async def test_migrate_db(
    mock_db: MockDB, mock_bot_factory: MockBotFactory, tmp_path: Path
) -> None:
    old_db_url = f"sqlite:///{tmp_path / 'database1.db'!s}"
    with MockDB(old_db_url, True) as old_db:
        table = Table(
            "foobar",
            database.metadata,
            Column("a", String, primary_key=True),
            Column("b", String, default="bar"),
        )

        other_table = Table(
            "foobar1",
            database.metadata,
            Column("a", String, primary_key=True),
            Column("b", String, default="bar"),
        )

        _ = Table(
            "foobar2",
            database.metadata,
            Column("a", String, primary_key=True),
            Column("b", String, default="bar"),
        )

        create_table(table, old_db.engine)
        create_table(other_table, old_db.engine)
        mock_bot = mock_bot_factory(
            db=mock_db, config={"old_database": old_db_url, "migrate_db": True}
        )

        mock_bot.do_db_migrate = True
        mock_bot.old_db = old_db_url

        old_db.add_row(table, a="blah")

        old_db.add_row(table, a="blah1", b="thing")

        old_db.add_row(table, a="blah2", b="thing2")

        assert old_db.get_data(table) == [
            ("blah", "bar"),
            ("blah1", "thing"),
            ("blah2", "thing2"),
        ]
        await CloudBot._init_routine(mock_bot)
        assert mock_db.get_data(table) == [
            ("blah", "bar"),
            ("blah1", "thing"),
            ("blah2", "thing2"),
        ]
        assert old_db.get_data(table) == []


@pytest.mark.asyncio
async def test_connect_clients(mock_bot_factory: MockBotFactory) -> None:
    bot = mock_bot_factory()
    conn = MockClient(bot=bot)
    bot.add_connection("foo", conn)
    future = bot.loop.create_future()
    future.set_result(True)
    bot.plugin_manager.load_all = load_mock = MagicMock()
    load_mock.return_value = future
    await CloudBot._init_routine(bot)
    assert load_mock.mock_calls == [call(bot.base_dir / "plugins")]
    assert conn.mock_calls == [("try_connect", (), {})]


@pytest.mark.asyncio
async def test_start_plugin_reload(tmp_path: Path) -> None:
    bot = MagicMock(old_db=None, do_migrate_db=False)

    bot.plugin_manager.load_all = AsyncMock()
    bot.running = True
    bot.plugin_reloading_enabled = True
    bot.config_reloading_enabled = True
    bot._connections = dict[str, Client]()
    bot.plugin_dir = plugin_dir = tmp_path / "plugins"
    await CloudBot._init_routine(bot)
    assert bot.mock_calls == [
        call.plugin_manager.load_all(plugin_dir),
        call.plugin_reloader.start(str(plugin_dir)),
        call.config_reloader.start(),
        call.observer.start(),
    ]


class TestProcessing:
    @pytest.mark.asyncio
    async def test_irc_catch_all(
        self, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory()
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=".foo bar",
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.irc_raw("*")
        async def coro(hook: Hook[Any, Any]) -> None:
            run_hooks.append(hook)

        full_hook = RawHook(
            plugin, RawFuncHook.get_hook(coro, raise_on_missing=True)
        )
        bot.plugin_manager.catch_all_triggers.append(full_hook)

        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    @pytest.mark.asyncio
    async def test_irc_catch_all_block(
        self, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory()
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=None,
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.irc_raw("*", action=Action.HALTTYPE, priority=Priority.HIGH)
        async def coro(hook: Hook[Any, Any]) -> None:
            run_hooks.append(hook)

        @hook.irc_raw("*")
        async def coro1(hook: Hook[Any, Any]) -> None:  # pragma: no cover
            run_hooks.append(hook)

        full_hook = RawHook(
            plugin, RawFuncHook.get_hook(coro, raise_on_missing=True)
        )
        full_hook1 = RawHook(
            plugin, RawFuncHook.get_hook(coro1, raise_on_missing=True)
        )
        bot.plugin_manager.catch_all_triggers.append(full_hook)
        bot.plugin_manager.catch_all_triggers.append(full_hook1)

        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    @pytest.mark.asyncio
    async def test_command(self, mock_bot_factory: MockBotFactory) -> None:
        bot = mock_bot_factory()
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=None,
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.command("foo")
        async def coro(hook: Hook[Any, Any]) -> None:
            run_hooks.append(hook)

        full_hook = CommandHook(
            plugin, CommandFuncHook.get_hook(coro, raise_on_missing=True)
        )

        for cmd in full_hook.aliases:
            bot.plugin_manager.commands[cmd] = full_hook

        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    @pytest.mark.asyncio
    async def test_command_partial(
        self, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory()
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=None,
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.command("foob", "fooc")
        async def coro(hook: Hook[Any, Any]) -> None:  # pragma: no cover
            run_hooks.append(hook)

        full_hook = CommandHook(
            plugin, CommandFuncHook.get_hook(coro, raise_on_missing=True)
        )

        for cmd in full_hook.aliases:
            bot.plugin_manager.commands[cmd] = full_hook

        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([], key=id)

        assert conn.mock_calls == [
            call.notice("bar", "Possible matches: foob or fooc")
        ]

    @pytest.mark.asyncio
    async def test_event(self, mock_bot_factory: MockBotFactory) -> None:
        bot = mock_bot_factory()
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=None,
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.event(EventType.message)
        async def coro(hook: Hook[Any, Any]) -> None:
            run_hooks.append(hook)

        full_event_hook = EventHook(
            plugin, EventFuncHook.get_hook(coro, raise_on_missing=True)
        )
        for event_type in full_event_hook.types:
            bot.plugin_manager.event_type_hooks[event_type].append(
                full_event_hook
            )

        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_event_hook], key=id)

    @pytest.mark.asyncio
    async def test_event_block(
        self, mock_bot_factory: MockBotFactory, mock_db: MockDB
    ) -> None:
        bot = mock_bot_factory(db=mock_db)
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=None,
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.event(
            EventType.message, action=Action.HALTTYPE, priority=Priority.HIGH
        )
        async def coro(hook: Hook[Any, Any]) -> None:
            run_hooks.append(hook)

        @hook.event(EventType.message)
        async def coro1(hook: Hook[Any, Any]) -> None:  # pragma: no cover
            run_hooks.append(hook)

        full_event_hook = EventHook(
            plugin, EventFuncHook.get_hook(coro, raise_on_missing=True)
        )
        full_event_hook1 = EventHook(
            plugin, EventFuncHook.get_hook(coro1, raise_on_missing=True)
        )
        for event_type in full_event_hook.types:
            bot.plugin_manager.event_type_hooks[event_type].append(
                full_event_hook
            )

        for event_type in full_event_hook1.types:
            bot.plugin_manager.event_type_hooks[event_type].append(
                full_event_hook1
            )

        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_event_hook], key=id)

    @pytest.mark.asyncio
    async def test_irc_raw(self, mock_bot_factory: MockBotFactory) -> None:
        bot = mock_bot_factory()
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=".foo bar",
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.irc_raw("PRIVMSG")
        async def coro(hook: Hook[Any, Any]) -> None:
            run_hooks.append(hook)

        full_hook = RawHook(
            plugin, RawFuncHook.get_hook(coro, raise_on_missing=True)
        )
        bot.plugin_manager.raw_triggers["PRIVMSG"].append(full_hook)
        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    @pytest.mark.asyncio
    async def test_irc_raw_block(
        self, mock_bot_factory: MockBotFactory
    ) -> None:
        bot = mock_bot_factory()
        conn = MockClient(bot=bot, nick="bot")
        event = IncomingEvent(
            bot=bot,
            irc_command="PRIVMSG",
            type=EventType.message,
            chan="#foo",
            nick="bar",
            conn=conn,
            content=".foo bar",
            content_raw=None,
            user=None,
            host=None,
            mask=None,
            irc_raw="PRIVMSG",
            irc_prefix=None,
            irc_paramlist=ParamList(),
            irc_ctcp_text=None,
            irc_tags=None,
            target=None,
        )

        plugin = MagicMock()

        run_hooks: list[Hook[Any, Any]] = []

        @hook.irc_raw("PRIVMSG", priority=Priority.HIGH, action=Action.HALTTYPE)
        async def coro(hook: Hook[Any, Any]) -> None:
            run_hooks.append(hook)

        @hook.irc_raw("PRIVMSG", priority=Priority.NORMAL)
        async def coro1(hook: Hook[Any, Any]) -> None:  # pragma: no cover
            run_hooks.append(hook)

        full_hook = RawHook(
            plugin, RawFuncHook.get_hook(coro, raise_on_missing=True)
        )
        full_hook1 = RawHook(
            plugin, RawFuncHook.get_hook(coro1, raise_on_missing=True)
        )
        bot.plugin_manager.raw_triggers["PRIVMSG"].append(full_hook)
        bot.plugin_manager.raw_triggers["PRIVMSG"].append(full_hook1)

        await CloudBot.process(bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)


@pytest.mark.asyncio
async def test_reload_config(mock_bot_factory: MockBotFactory) -> None:
    bot = mock_bot_factory()
    conn = MockClient(bot=bot)
    bot.add_connection("foo", conn)
    bot.config_manager.load_config = MagicMock()
    runs: list[Hook[Any, Any]] = []

    @hook.config()
    @hook.config()
    async def coro(hook: Hook[Any, Any]) -> None:
        runs.append(hook)

    plugin = MagicMock()
    config_hook = ConfigHook(
        plugin, ConfigFuncHook.get_hook(coro, raise_on_missing=True)
    )

    bot.plugin_manager.config_hooks.append(config_hook)

    bot.config_manager.load_config.assert_not_called()
    await CloudBot.reload_config(bot)
    assert conn.mock_calls == [("reload", (), {})]
    bot.config_manager.load_config.assert_called()
    assert runs == [config_hook]


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("connection", "connection"),
        ("c onn ection", "c_onn_ection"),
        ("c+onn ection", "conn_ection"),
    ],
)
def test_clean_name(text: str, result: str) -> None:
    assert clean_name(text) == result


def test_get_cmd_regex(mock_bot: MockBot) -> None:
    event = IncomingEvent(
        bot=mock_bot,
        chan="TestUser",
        nick="TestUser",
        conn=MockClient(bot=mock_bot, nick="Bot"),
        type=EventType.message,
        target="foo",
        user="user",
        host="host",
        mask="mask",
        irc_raw="raw",
        irc_prefix="pfx",
        irc_command="cmd",
        irc_paramlist=ParamList(),
        irc_tags=None,
        irc_ctcp_text=None,
        content="foobar",
        content_raw="foobar",
    )
    regex = get_cmd_regex(event)
    expected = r"""
        ^
        # Prefix or nick
        (?:
            (?P<prefix>[\.])?
            |
            Bot[,;:]+\s+
        )
        (?P<command>\w+)  # Command
        (?:$|\s+)
        (?P<text>.*)     # Text
        """

    assert regex.pattern == expected


@contextmanager
def patch_config(config: dict[str, Any]) -> Generator[None]:
    cfg = MockConfig(config)
    with patch("cloudbot.bot.Config") as mocked:
        mocked.return_value = cfg
        yield


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("config_enabled", "plugin_enabled"),
    list(product([True, False], [True, False])),
)
async def test_reloaders(
    tmp_path: Path, config_enabled: bool, plugin_enabled: bool
) -> None:
    with patch_config(
        {
            "connections": [],
            "reloading": {
                "plugin_reloading": plugin_enabled,
                "config_reloading": config_enabled,
            },
        }
    ):
        bot = CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)
        assert bot.config_reloading_enabled is config_enabled
        assert bot.plugin_reloading_enabled is plugin_enabled
        bot.observer.stop()


@pytest.mark.asyncio
async def test_set_error(tmp_path: Path) -> None:
    with patch_config({"connections": []}):
        bot = CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)
        with pytest.raises(GlobalBotAlreadySet):
            CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)

        bot.observer.stop()


@pytest.mark.asyncio
async def test_load_clients(tmp_path: Path, mock_db: MockDB) -> None:
    with (
        patch_config(
            {
                "connections": [
                    {
                        "type": "irc",
                        "name": "foobar",
                        "nick": "TestBot",
                        "channels": [],
                        "connection": {"server": "irc.example.com"},
                    }
                ]
            }
        ),
        patch("cloudbot.bot.create_engine") as mock_create_engine,
    ):
        mock_create_engine.return_value = mock_db.engine
        (tmp_path / "data").mkdir(exist_ok=True, parents=True)
        bot = CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)
        conn = bot.connections["foobar"]
        assert conn.nick == "TestBot"
        assert conn.type == "irc"
        with pytest.deprecated_call():
            assert bot.data_dir == str(tmp_path / "data")

        bot.observer.stop()


@pytest.mark.asyncio
async def test_admin_log(mock_bot: MockBot) -> None:
    conns = [
        MockClient(bot=mock_bot, name=f"conn{i}", connected=i % 2 == 0)
        for i in range(5)
    ]
    for conn in conns:
        mock_bot.add_connection(conn.name, conn)

    mock_bot.admin_log("foobar")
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
