from __future__ import annotations

import asyncio
import threading
import time
from contextlib import contextmanager
from copy import deepcopy
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, Mock, call, patch

import alembic.config
import anyio.to_thread
import pytest
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from irclib.parser import ParamList
from sqlalchemy import Column, Engine, String, Table, event, inspect, text
from sqlalchemy.exc import IntegrityError

import cloudbot.bot
from cloudbot import hook
from cloudbot.bot import (
    CloudBot,
    GlobalBotAlreadySet,
    GlobalBotNotSet,
    get_cmd_regex,
)
from cloudbot.client import Client, ClientConnectError
from cloudbot.clients.irc import IrcClient
from cloudbot.config import ConnConfig, ConnectionConfig, clean_conn_name
from cloudbot.db import db_init
from cloudbot.event import EventType, IncomingEvent
from cloudbot.hook import (
    Action,
    CommandFuncHook,
    ConfigFuncHook,
    EventFuncHook,
    Priority,
    RawFuncHook,
)
from cloudbot.permissions import Group, GroupMember, GroupPermission
from cloudbot.plugin_hooks import (
    CommandHook,
    ConfigHook,
    EventHook,
    Hook,
    RawHook,
)
from cloudbot.reloader import ConfigReloader, PluginReloader
from cloudbot.util import database
from plugins import karma
from tests.util.mock_bot import (
    CloudBotLogCaptureFixture,
    MockBot,
    MockBotFactory,
)
from tests.util.mock_config import MockConfig
from tests.util.mock_conn import MockClient
from tests.util.mock_db import MockDB
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable, Generator

    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

    from cloudbot.typedefs import AsyncCallable


async def test_loop_not_set_in_loop(tmp_path: Path, mock_db: MockDB) -> None:
    mock_bot = MockBot(base_dir=tmp_path, db=mock_db)
    assert mock_bot.loop is not None


def test_loop_not_set_out_of_loop(tmp_path: Path, mock_db: MockDB) -> None:
    # Before Python 3.14, this creates a loop if one was never set, which depends
    # on which tests have already run
    # https://docs.python.org/3.13/library/asyncio-policy.html#asyncio.DefaultEventLoopPolicy
    asyncio.set_event_loop(None)
    mock_bot = MockBot(base_dir=tmp_path, db=mock_db)
    with pytest.raises(RuntimeError, match="no current event loop"):
        assert mock_bot.loop is not None


async def test_get_connection_configs(mock_bot_factory: MockBotFactory) -> None:
    mock_bot = mock_bot_factory(
        config={"connections": [{"name": "foo", "nick": "bar"}]}
    )
    with pytest.deprecated_call(match="Use settings.connection_map instead"):
        configs = mock_bot.get_connection_configs()  # pyrefly: ignore[deprecated]

    assert configs == {"foo": ConnConfig(name="foo", nick="bar")}


class TestConnectionNameWarning:
    @staticmethod
    async def get_warnings(
        mock_bot: MockBot, caplog: CloudBotLogCaptureFixture, name: str
    ) -> list[str]:
        mock_bot.config_manager.update(
            {"connections": [{"name": name, "nick": "bar"}]}
        )
        await mock_bot.create_connections()
        return [
            record.getMessage()
            for record in caplog.records
            if record.levelname == "WARNING"
        ]

    async def test_cleaned(
        self, mock_bot: MockBot, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        assert await self.get_warnings(mock_bot, caplog_bot, "My Net!") == [
            "[my_net] Connection name 'My Net!' contains unsupported characters, using 'my_net' instead"
        ]
        assert list(mock_bot.connections) == ["my_net"]

    async def test_unchanged(
        self, mock_bot: MockBot, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        assert await self.get_warnings(mock_bot, caplog_bot, "My_Net") == []


def test_no_instance_config() -> None:
    cloudbot.bot.bot_instance.set(None)
    with pytest.raises(GlobalBotNotSet):
        _ = cloudbot.bot.bot_instance.config_manager


def test_deprecated_bot_var() -> None:
    with pytest.deprecated_call():
        _ = cloudbot.bot.bot.get()


class TestMigrateDB:
    """Test moving data between databases"""

    @pytest.fixture
    def old_db(self, tmp_path: Path) -> Generator[MockDB]:
        with MockDB(f"sqlite:///{tmp_path / 'old.db'!s}") as db:
            yield db

    @pytest.fixture(autouse=True)
    async def import_plugins(self, mock_bot_factory: MockBotFactory) -> None:
        """Plugins can't be imported for the first time with `temp_metadata`"""
        bot = mock_bot_factory(base_dir=Path.cwd())
        bot.plugin_manager.get_plugin_tables(bot.plugin_dir)

    @pytest.fixture
    def make_bot(
        self, mock_db: MockDB, old_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> Callable[..., MockBot]:
        def _make_bot(**config: Any) -> MockBot:
            old_db_url = str(old_db.engine.url)
            bot = mock_bot_factory(
                db=mock_db,
                base_dir=Path.cwd(),
                config={
                    "old_database": old_db_url,
                    "migrate_db": True,
                    **config,
                },
            )
            bot.do_db_migrate = True
            bot.old_db = old_db_url
            return bot

        return _make_bot

    @staticmethod
    def add_permissions(db: MockDB) -> None:
        for table in (Group, GroupMember, GroupPermission):
            db.create_table(table)

        db.add_row(Group, connection="net", name="admins", config=True)
        db.add_row(
            GroupMember,
            connection="net",
            group_id="admins",
            mask="user!name@host",
            config=True,
        )
        db.add_row(
            GroupPermission,
            connection="net",
            group_id="admins",
            name="botcontrol",
            config=True,
        )

    @pytest.mark.usefixtures("temp_metadata")
    async def test_move(
        self, mock_db: MockDB, old_db: MockDB, make_bot: Callable[..., MockBot]
    ) -> None:
        def make_table(name: str) -> Table:
            return Table(
                name,
                database.metadata,
                Column("a", String, primary_key=True),
                Column("b", String, default="bar"),
            )

        table = make_table("foobar")
        empty_table = make_table("foobar1")
        missing_table = make_table("foobar2")
        old_db.create_table(table)
        old_db.create_table(empty_table)
        old_db.add_row(table, a="blah")
        old_db.add_row(table, a="blah1", b="thing")
        old_db.add_row(table, a="blah2", b=None)
        data = [("blah", "bar"), ("blah1", "thing"), ("blah2", None)]
        assert old_db.get_data(table) == data
        old_db.session.remove()

        await CloudBot._init_routine(make_bot().as_cloudbot())

        assert mock_db.get_data(table) == data
        assert old_db.get_data(table) == []
        tables = inspect(mock_db.engine).get_table_names()
        assert empty_table.name not in tables
        assert missing_table.name not in tables

    async def test_matching_config_permissions(
        self, mock_db: MockDB, old_db: MockDB, make_bot: Callable[..., MockBot]
    ) -> None:
        """Groups from the config will already exist in the old database"""
        self.add_permissions(old_db)
        old_db.session.remove()
        bot = make_bot(
            connections=[
                {
                    "type": "irc",
                    "name": "net",
                    "nick": "TestBot",
                    "connection": {"server": "irc.example.com"},
                    "permissions": {
                        "admins": {
                            "users": ["user!name@host"],
                            "perms": ["botcontrol"],
                        }
                    },
                }
            ]
        )

        await CloudBot._init_routine(bot.as_cloudbot())

        assert mock_db.get_data(Group) == [("net", "admins", True)]
        assert mock_db.get_data(GroupMember) == [
            ("net", "admins", "user!name@host", True)
        ]
        assert mock_db.get_data(GroupPermission) == [
            ("net", "admins", "botcontrol", True)
        ]
        assert old_db.get_data(Group) == []

    async def test_foreign_keys(
        self, mock_db: MockDB, old_db: MockDB, make_bot: Callable[..., MockBot]
    ) -> None:
        """Foreign keys are only enforced by default outside of SQLite"""

        def enable_foreign_keys(
            connection: DBAPIConnection, _record: ConnectionPoolEntry
        ) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        event.listen(Engine, "connect", enable_foreign_keys)
        try:
            self.add_permissions(old_db)
            old_db.session.remove()
            await CloudBot._init_routine(make_bot().as_cloudbot())
        finally:
            event.remove(Engine, "connect", enable_foreign_keys)

        for table in (Group, GroupMember, GroupPermission):
            assert len(mock_db.get_data(table)) == 1
            assert old_db.get_data(table) == []

    @pytest.mark.usefixtures("temp_metadata")
    async def test_failure_keeps_old_data(
        self, mock_db: MockDB, old_db: MockDB, make_bot: Callable[..., MockBot]
    ) -> None:
        tables = [
            Table(
                name, database.metadata, Column("a", String, primary_key=True)
            )
            for name in ("first", "second")
        ]
        for table in tables:
            old_db.create_table(table)
            old_db.add_row(table, a="foo")

        old_db.session.remove()
        # Conflict with the last table, after the first has been copied
        mock_db.create_table(tables[1])
        mock_db.add_row(tables[1], a="foo")

        with pytest.raises(IntegrityError):
            await CloudBot._init_routine(make_bot().as_cloudbot())

        for table in tables:
            assert old_db.get_data(table) == [("foo",)]

    async def test_disabled_plugin(
        self, mock_db: MockDB, old_db: MockDB, make_bot: Callable[..., MockBot]
    ) -> None:
        old_db.create_table(karma.Karma)
        old_db.add_row(
            karma.Karma, name="nick", chan="#chan", thing="foo", score=1
        )
        old_db.session.remove()
        bot = make_bot(
            plugin_loading={"use_whitelist": False, "blacklist": ["karma"]}
        )

        await CloudBot._init_routine(bot.as_cloudbot())

        assert mock_db.get_data(karma.Karma) == [("nick", "#chan", "foo", 1)]

    async def test_bot_not_started(
        self, mock_db: MockDB, old_db: MockDB, make_bot: Callable[..., MockBot]
    ) -> None:
        """Only the move should be done, without running any plugin hooks"""
        old_db.create_table(karma.Karma)
        # This row is removed by an on_start hook
        old_db.add_row(
            karma.Karma, name="nick", chan="nick", thing="foo", score=1
        )
        old_db.session.remove()
        bot = make_bot(
            connections=[
                {
                    "type": "irc",
                    "name": "net",
                    "nick": "TestBot",
                    "connection": {"server": "irc.example.com"},
                }
            ]
        )
        bot.stopped_future = stopped = asyncio.Future[bool]()

        with patch.object(
            bot.plugin_manager,
            "get_plugin_tables",
            wraps=bot.plugin_manager.get_plugin_tables,
        ) as get_tables:
            await CloudBot._init_routine(bot.as_cloudbot())

        assert get_tables.mock_calls == [call(bot.plugin_dir)]
        assert stopped.result() is False
        assert mock_db.get_data(karma.Karma) == [("nick", "nick", "foo", 1)]
        assert dict(bot.connections) == {}
        assert dict(bot.plugin_manager.plugins) == {}

    async def test_startup_checks(
        self, mock_db: MockDB, old_db: MockDB, make_bot: Callable[..., MockBot]
    ) -> None:
        """Test the whole process, then starting again with the same config"""
        old_db.create_table(karma.Karma)
        old_db.add_row(
            karma.Karma, name="nick", chan="#chan", thing="foo", score=1
        )
        old_db.session.remove()
        cfg = alembic.config.Config("alembic.ini", "pyproject.toml")
        with old_db.engine.begin() as conn:
            MigrationContext.configure(conn).stamp(
                ScriptDirectory.from_config(cfg), "heads"
            )

        bot = make_bot(upgrade_schema=True)
        assert db_init(bot)
        await CloudBot._init_routine(bot.as_cloudbot())
        assert mock_db.get_data(karma.Karma) == [("nick", "#chan", "foo", 1)]

        # The target is no longer empty
        assert not db_init(bot)


async def test_connect_clients(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    mock_bot.add_connection("foo", conn)
    with patch.object(
        mock_bot.plugin_manager, "load_all", new_callable=AsyncMock
    ) as load_mock:
        await CloudBot._init_routine(mock_bot.as_cloudbot())

    assert load_mock.mock_calls == [call(mock_bot.base_dir / "plugins")]
    assert conn.mock_calls == [("try_connect", (), {})]


async def test_start_plugin_reload(tmp_path: Path) -> None:
    mock_bot = MagicMock(old_db=None, do_migrate_db=False, spec=CloudBot)

    mock_bot.plugin_manager.load_all = AsyncMock()
    mock_bot.running = True
    mock_bot.plugin_reloading_enabled = True
    mock_bot.config_reloading_enabled = True
    mock_bot._connections = dict[str, Client]()
    mock_bot.plugin_dir = plugin_dir = tmp_path / "plugins"
    mock_bot.config_reloader = Mock(spec=ConfigReloader)
    mock_bot.plugin_reloader = Mock(spec=PluginReloader)
    await CloudBot._init_routine(mock_bot)
    assert mock_bot.mock_calls == [
        call.create_core_tables(),
        call.create_connections(),
        call.plugin_manager.load_all(plugin_dir),
        call.plugin_reloader.start(str(plugin_dir)),
        call.config_reloader.start(),
        call.observer.start(),
        call._start_connections([]),
    ]


class TestProcessing:
    async def test_irc_catch_all(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
        mock_bot.plugin_manager.catch_all_triggers.append(full_hook)

        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    async def test_irc_catch_all_block(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
        mock_bot.plugin_manager.catch_all_triggers.append(full_hook)
        mock_bot.plugin_manager.catch_all_triggers.append(full_hook1)

        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    async def test_command(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
            mock_bot.plugin_manager.commands[cmd] = full_hook

        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    async def test_command_partial(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
            mock_bot.plugin_manager.commands[cmd] = full_hook

        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([], key=id)

        assert conn.mock_calls == [
            call.notice("bar", "Possible matches: foob or fooc")
        ]

    async def test_event(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
            mock_bot.plugin_manager.event_type_hooks[event_type].append(
                full_event_hook
            )

        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_event_hook], key=id)

    async def test_event_block(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
            mock_bot.plugin_manager.event_type_hooks[event_type].append(
                full_event_hook
            )

        for event_type in full_event_hook1.types:
            mock_bot.plugin_manager.event_type_hooks[event_type].append(
                full_event_hook1
            )

        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_event_hook], key=id)

    async def test_irc_raw(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
        mock_bot.plugin_manager.raw_triggers["PRIVMSG"].append(full_hook)
        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)

    async def test_irc_raw_block(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, nick="bot")
        event = IncomingEvent(
            bot=mock_bot,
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
        mock_bot.plugin_manager.raw_triggers["PRIVMSG"].append(full_hook)
        mock_bot.plugin_manager.raw_triggers["PRIVMSG"].append(full_hook1)

        await CloudBot.process(mock_bot, event)
        assert sorted(run_hooks, key=id) == sorted([full_hook], key=id)


class TestReloadConfig:
    async def test_reload_config(self, mock_bot: MockBot) -> None:
        existing_config = deepcopy(mock_bot.settings)
        existing_config.connections.append(ConnConfig(name="foo", nick="nick"))
        existing_config.repo_link = "foo"

        mock_bot.config_manager.update(
            existing_config.model_dump(mode="json", by_alias=True)
        )
        conn = await mock_bot.build_client(MockClient, name="foo")
        mock_bot.add_connection("foo", conn)
        runs: list[Hook[Any, Any]] = []

        @hook.config()
        @hook.config()
        async def coro(hook: Hook[Any, Any]) -> None:
            runs.append(hook)

        plugin = MagicMock()
        config_hook = ConfigHook(
            plugin, ConfigFuncHook.get_hook(coro, raise_on_missing=True)
        )

        mock_bot.plugin_manager.config_hooks.append(config_hook)

        new_config = deepcopy(mock_bot.settings)
        new_config.repo_link = "foobar"
        assert mock_bot.settings.repo_link == "foo"
        mock_bot.config_manager.update(
            new_config.model_dump(mode="json", by_alias=True)
        )
        await CloudBot.reload_config(mock_bot.as_cloudbot())
        assert mock_bot.settings.repo_link == "foobar"
        assert mock_bot.connections["foo"] is conn
        assert conn.mock_calls == [("reload", (), {})]
        assert runs == [config_hook]

    async def test_create_new_connections(self, mock_bot: MockBot) -> None:
        new_config = deepcopy(mock_bot.settings)
        new_config.connections.append(ConnConfig(name="foo", nick="nick"))
        mock_bot.config_manager.update(
            new_config.model_dump(mode="json", by_alias=True)
        )
        assert len(mock_bot.connections) == 0
        await CloudBot.reload_config(mock_bot.as_cloudbot())
        assert "foo" in mock_bot.connections
        conn = mock_bot.connections["foo"]
        assert isinstance(conn, MockIrcClient)
        await asyncio.gather(*mock_bot._connect_tasks)
        assert conn.mock_calls == [("try_connect", (), {})]

    async def test_remove_existing_conns(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient)
        mock_bot.add_connection(conn.name, conn)
        assert len(mock_bot.connections) == 1
        await CloudBot.reload_config(mock_bot.as_cloudbot())
        assert len(mock_bot.connections) == 0
        assert conn.closed
        assert conn.mock_calls == [
            ("quit", ("Connection removed", True), {}),
            ("close", (), {}),
        ]

    @staticmethod
    def set_connections(mock_bot: MockBot, *conns: ConnConfig) -> None:
        new_config = deepcopy(mock_bot.settings)
        new_config.connections = list(conns)
        mock_bot.config_manager.update(
            new_config.model_dump(mode="json", by_alias=True)
        )

    async def test_remove_missing_conn(self, mock_bot: MockBot) -> None:
        assert not await mock_bot.remove_connection("foo")

    async def test_unreachable_server_doesnt_block_reload(
        self, mock_bot: MockBot
    ) -> None:
        """A new connection which never connects can be fixed by another reload"""
        await mock_bot.create_core_tables()
        self.set_connections(
            mock_bot,
            ConnConfig(
                name="foo",
                nick="nick",
                connection=ConnectionConfig(server="foo.invalid"),
            ),
        )
        attempted = anyio.Event()

        async def fail(*_args: object, **_kwargs: object) -> None:
            attempted.set()
            raise OSError("unreachable")

        with (
            patch.object(mock_bot, "get_client", return_value=IrcClient),
            patch.object(mock_bot.loop, "create_connection", fail),
            patch("random.randrange", return_value=60),
        ):
            with anyio.fail_after(5):
                await CloudBot.reload_config(mock_bot.as_cloudbot())
                await attempted.wait()
                (task,) = mock_bot._connect_tasks
                assert not task.done()

                # Removing it wakes the retry loop, rather than waiting it out
                self.set_connections(mock_bot)
                await CloudBot.reload_config(mock_bot.as_cloudbot())
                await task

        assert len(mock_bot.connections) == 0
        assert mock_bot._connect_tasks == set()

    async def test_bad_connection_doesnt_affect_others(
        self, mock_bot: MockBot, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        good = ConnConfig(name="good", nick="nick")
        bad = ConnConfig(name="bad", nick="nick", type="unknown")
        last = ConnConfig(name="last", nick="nick")
        self.set_connections(mock_bot, good, bad, last)

        def get_client(name: str) -> type[Client]:
            return {"irc": MockIrcClient}[name]

        with patch.object(mock_bot, "get_client", get_client):
            await CloudBot.reload_config(mock_bot.as_cloudbot())
            await asyncio.gather(*mock_bot._connect_tasks)
            assert set(mock_bot.connections) == {"good", "last"}
            for conn in mock_bot.connections.values():
                assert isinstance(conn, MockIrcClient)
                assert conn.mock_calls == [("try_connect", (), {})]

            assert "[bad] Unable to create connection." in caplog_bot.messages

            # Fixing the entry creates it on the next reload
            bad.type = "irc"
            self.set_connections(mock_bot, good, bad, last)
            await CloudBot.reload_config(mock_bot.as_cloudbot())
            await asyncio.gather(*mock_bot._connect_tasks)
            assert set(mock_bot.connections) == {"good", "bad", "last"}

    async def test_create_connections_raises_by_default(
        self, mock_bot: MockBot
    ) -> None:
        self.set_connections(mock_bot, ConnConfig(name="bad", nick="nick"))
        with (
            patch.object(mock_bot, "get_client", side_effect=KeyError("irc")),
            pytest.raises(KeyError),
        ):
            await mock_bot.create_connections()

    async def test_connect_error_doesnt_abort_reload(
        self, mock_bot: MockBot, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        self.set_connections(mock_bot, ConnConfig(name="foo", nick="nick"))
        config_hook = MagicMock()
        mock_bot.plugin_manager.config_hooks.append(config_hook)
        with (
            patch.object(
                MockIrcClient,
                "try_connect",
                side_effect=ClientConnectError("foo", "server"),
            ),
            patch.object(
                mock_bot.plugin_manager, "launch", new_callable=AsyncMock
            ) as launch,
        ):
            await CloudBot.reload_config(mock_bot.as_cloudbot())
            await asyncio.gather(*mock_bot._connect_tasks)

        assert [c.args[0] for c in launch.mock_calls] == [config_hook]
        assert "[foo] Unable to connect." in caplog_bot.messages
        assert "foo" in mock_bot.connections

    async def test_change_connections_while_iterating(
        self, mock_bot: MockBot
    ) -> None:
        for name in ("a", "b"):
            mock_bot.add_connection(
                name, await mock_bot.build_client(MockClient, name=name)
            )

        new_conn = await mock_bot.build_client(MockClient, name="c")
        seen: list[str] = []
        for conn in mock_bot.connections.values():
            seen.append(conn.name)
            if conn.name == "a":
                await mock_bot.remove_connection("b")
                mock_bot.add_connection("c", new_conn)

        assert seen == ["a", "b"]
        assert set(mock_bot.connections) == {"a", "c"}


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("connection", "connection"),
        ("c onn ection", "c_onn_ection"),
        ("c+onn ection", "conn_ection"),
    ],
)
def test_clean_conn_name(text: str, result: str) -> None:
    assert clean_conn_name(text) == result


async def test_get_cmd_regex(mock_bot: MockBot) -> None:
    event = IncomingEvent(
        bot=mock_bot,
        chan="TestUser",
        nick="TestUser",
        conn=await mock_bot.build_client(MockClient, nick="Bot"),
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


async def test_set_error(tmp_path: Path) -> None:
    with patch_config({"connections": []}):
        bot = CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)
        with pytest.raises(GlobalBotAlreadySet):
            CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)

        bot.observer.stop()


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
        patch("cloudbot.bot.create_async_engine") as mock_create_engine,
    ):
        mock_create_engine.return_value = mock_db.async_engine
        (tmp_path / "data").mkdir(exist_ok=True, parents=True)
        bot = CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)
        await bot.create_core_tables()
        await bot.create_connections()
        conn = bot.connections["foobar"]
        assert conn.nick == "TestBot"
        assert conn.type == "irc"
        with pytest.deprecated_call():
            assert bot.data_dir == str(tmp_path / "data")

        bot.observer.stop()


class TestRun:
    """Connections can't be closed after the event loop stops, so `run` has to do it"""

    @pytest.fixture
    async def bot(self, tmp_path: Path) -> AsyncGenerator[CloudBot]:
        with patch_config({"connections": []}):
            (tmp_path / "data").mkdir(exist_ok=True)
            bot = CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)
            yield bot
            bot.observer.stop()

    async def test_closes_database(self, bot: CloudBot) -> None:
        async def init() -> None:
            async with bot.async_db_engine.connect() as conn:
                await conn.execute(text("SELECT 1"))

            assert bot.stopped_future is not None
            bot.stopped_future.set_result(False)

        pool = bot.async_db_engine.pool
        with patch.object(bot, "_init_routine", init):
            assert await bot.run() is False

        assert bot.async_db_engine.pool is not pool

    async def test_closes_database_on_error(self, bot: CloudBot) -> None:
        pool = bot.async_db_engine.pool
        with (
            patch.object(bot, "_init_routine", side_effect=ValueError("foo")),
            pytest.raises(ValueError, match="foo"),
        ):
            await bot.run()

        assert bot.async_db_engine.pool is not pool


class TestWorkerThreads:
    @staticmethod
    async def count_threads(
        run: AsyncCallable[[Callable[[], None]], None], tasks: int
    ) -> int:
        """Run multiple functions at once, returning the most that were running together"""
        lock = threading.Lock()
        running = 0
        most = 0

        def func() -> None:
            nonlocal running, most
            with lock:
                running += 1
                most = max(most, running)

            time.sleep(0.05)
            with lock:
                running -= 1

        with anyio.fail_after(10):
            async with anyio.create_task_group() as tg:
                for _ in range(tasks):
                    tg.start_soon(run, func)

        return most

    @staticmethod
    async def run_bot(
        tmp_path: Path,
        config: dict[str, Any],
        init: Callable[[CloudBot], Awaitable[None]],
    ) -> None:
        (tmp_path / "data").mkdir(exist_ok=True)
        with patch_config({"connections": [], **config}):
            bot = CloudBot(loop=asyncio.get_running_loop(), base_dir=tmp_path)

        async def init_routine() -> None:
            await init(bot)
            assert bot.stopped_future is not None
            bot.stopped_future.set_result(False)

        with patch.object(bot, "_init_routine", init_routine):
            await bot.run()

        bot.observer.stop()

    async def test_thread_count(self, tmp_path: Path) -> None:
        """The limit also applies to threads which aren't started by the bot"""
        results: list[int] = []

        async def init(bot: CloudBot) -> None:
            results.append(
                await self.count_threads(bot.run_in_worker_thread, 6)
            )
            results.append(
                await self.count_threads(anyio.to_thread.run_sync, 6)
            )

        await self.run_bot(tmp_path, {"thread_count": 2}, init)
        assert results == [2, 2]

    async def test_host_lookup_with_all_threads_busy(
        self, tmp_path: Path
    ) -> None:
        """Hooks in every worker thread should be able to connect to PostgreSQL

        psycopg uses `loop.getaddrinfo` to find the server, which runs in the
        event loop's executor. If hooks used that too, they would all be waiting
        for a lookup which can't start until one of them finishes.
        https://docs.python.org/3/library/asyncio-eventloop.html#asyncio.loop.getaddrinfo
        """
        threads = 2
        all_running = threading.Barrier(threads)
        results: list[bool] = []

        async def init(bot: CloudBot) -> None:
            async def lookup() -> bool:
                with anyio.fail_after(5):
                    return bool(await bot.loop.getaddrinfo("localhost", 5432))

            def hook_func() -> None:
                all_running.wait(5)
                results.append(bot.run_coro_from_thread(lookup))

            async with anyio.create_task_group() as tg:
                for _ in range(threads):
                    tg.start_soon(bot.run_in_worker_thread, hook_func)

        await self.run_bot(tmp_path, {"thread_count": threads}, init)
        assert results == [True] * threads

    async def test_thread_count_not_set(self, tmp_path: Path) -> None:
        limiter = anyio.to_thread.current_default_thread_limiter()
        default = limiter.total_tokens
        results: list[float] = []

        async def init(_bot: CloudBot) -> None:
            results.append(limiter.total_tokens)

        await self.run_bot(tmp_path, {}, init)
        assert results == [default]

    async def test_db_thread_count(self, tmp_path: Path) -> None:
        results: list[int] = []

        async def init(bot: CloudBot) -> None:
            results.append(
                await self.count_threads(bot.run_in_db_worker_thread, 6)
            )

        await self.run_bot(
            tmp_path, {"thread_count": 1, "db_thread_count": 3}, init
        )
        assert results == [3]

    async def test_result(self, mock_bot: MockBot) -> None:
        def func(a: int, *, b: str) -> tuple[int, str, int]:
            return a, b, threading.get_ident()

        a, b, ident = await mock_bot.run_in_worker_thread(func, 1, b="foo")
        assert (a, b) == (1, "foo")
        assert ident != threading.get_ident()

    async def test_error(self, mock_bot: MockBot) -> None:
        def func() -> None:
            raise ValueError("foo")

        with pytest.raises(ValueError, match="foo"):
            await mock_bot.run_in_worker_thread(func)

    async def test_cancel_waits(self, mock_bot: MockBot) -> None:
        """The bot cancels all tasks when it stops, which shouldn't kill any running hooks"""
        started = anyio.Event()
        finished = False

        def func() -> None:
            nonlocal finished
            mock_bot.loop.call_soon_threadsafe(started.set)
            time.sleep(0.1)
            finished = True

        task = asyncio.create_task(mock_bot.run_in_worker_thread(func))
        with anyio.fail_after(10):
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        assert finished


async def test_admin_log(mock_bot: MockBot) -> None:
    conns = [
        await mock_bot.build_client(
            MockClient, name=f"conn{i}", connected=i % 2 == 0
        )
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
