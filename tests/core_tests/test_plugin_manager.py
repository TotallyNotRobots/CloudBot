from __future__ import annotations

import asyncio
import importlib
import itertools
import logging
import re
import sys
from asyncio import Task
from pathlib import Path
from typing import TYPE_CHECKING, Any, Generic
from unittest.mock import MagicMock, patch

import anyio
import pytest
from sqlalchemy import Column, String, Table, inspect
from sqlalchemy.orm import Mapped, Session, mapped_column
from typing_extensions import TypeVar

from cloudbot import hook, plugin
from cloudbot.event import CommandEvent, Event, EventType
from cloudbot.hook import Priority
from cloudbot.plugin import LoadResult, LoadStatus, Plugin, PluginManager
from cloudbot.util import database
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.bot import AbstractBot
    from cloudbot.plugin_hooks import Hook
    from tests.util import PatchImportModule, PatchImportReload
    from tests.util.mock_bot import (
        CloudBotLogCaptureFixture,
        MockBot,
        MockBotFactory,
    )


@pytest.fixture
def mock_manager(mock_bot: MockBot) -> PluginManager:
    return mock_bot.plugin_manager


def test_get_plugin(mock_manager: PluginManager) -> None:
    assert mock_manager.get_plugin("plugins/test.py") is None
    assert mock_manager.find_plugin("test") is None

    file_path = mock_manager.bot.plugin_dir / "test.py"
    file_name = file_path.name

    obj = Plugin(str(file_path), file_name, "test", MockModule())

    mock_manager._add_plugin(obj)  # pyrefly: ignore[protected-access] # Testing requires access to internals

    assert (
        mock_manager.get_plugin(mock_manager.bot.plugin_dir / "test.py") is obj
    )
    assert mock_manager.find_plugin("test") is obj

    mock_manager._rem_plugin(obj)  # pyrefly: ignore[protected-access] # Testing requires access to internals

    assert (
        mock_manager.get_plugin(mock_manager.bot.plugin_dir / "test.py") is None
    )
    assert mock_manager.find_plugin("test") is None


def test_find_tables(mock_manager: PluginManager) -> None:
    file_path = mock_manager.bot.plugin_dir / "test.py"
    file_name = file_path.name

    class TestTable(database.Base):
        __tablename__ = "foo"

        test_id: Mapped[int] = mapped_column(primary_key=True)

    mod = MockModule(tbl=TestTable)
    obj = Plugin(str(file_path), file_name, "test", mod)

    table_names = [t.name for t in obj.tables]

    assert table_names == ["foo"]


def test_can_load(mock_manager: PluginManager) -> None:
    assert mock_manager.can_load("plugins.foo")

    mock_manager.bot.config_manager.update(
        {
            "plugin_loading": {
                "use_whitelist": True,
                "whitelist": ["plugins.bar"],
            }
        }
    )
    assert not mock_manager.can_load("plugins.foo")

    mock_manager.bot.config_manager.update(
        {
            "plugin_loading": {
                "use_whitelist": True,
                "whitelist": ["plugins.foo"],
            }
        }
    )
    assert mock_manager.can_load("plugins.foo")

    mock_manager.bot.config_manager.update(
        {
            "plugin_loading": {
                "use_whitelist": False,
                "whitelist": ["plugins.bar"],
                "blacklist": ["plugins.foo"],
            }
        }
    )
    assert not mock_manager.can_load("plugins.foo")

    mock_manager.bot.config_manager.update(
        {
            "plugin_loading": {
                "use_whitelist": False,
                "whitelist": ["plugins.bar"],
                "blacklist": [],
            }
        }
    )
    assert mock_manager.can_load("plugins.foo")


def test_plugin_load(
    mock_manager: PluginManager,
    patch_import_module: MagicMock,
    patch_import_reload: MagicMock,
) -> None:
    patch_import_module.return_value = mod = MockModule()
    mock_manager.bot.loop.run_until_complete(
        mock_manager.load_plugin(mock_manager.bot.plugin_dir / "test.py")
    )
    patch_import_module.assert_called_once_with("plugins.test")
    patch_import_reload.assert_not_called()
    plugin = mock_manager.get_plugin(mock_manager.bot.plugin_dir / "test.py")
    assert plugin is not None
    assert plugin.code is mod

    patch_import_module.reset_mock()

    patch_import_reload.return_value = newmod = MockModule()

    mock_manager.bot.loop.run_until_complete(
        mock_manager.load_plugin(mock_manager.bot.plugin_dir / "test.py")
    )

    patch_import_module.assert_called_once_with("plugins.test")
    patch_import_reload.assert_called_once_with(mod)

    plugin = mock_manager.get_plugin(mock_manager.bot.plugin_dir / "test.py")
    assert plugin is not None
    assert plugin.code is newmod


async def test_get_plugin_tables_reentrant(mock_bot: MockBot) -> None:
    await anyio.Path(mock_bot.plugin_dir).mkdir(parents=True, exist_ok=True)
    mock_manager = mock_bot.plugin_manager
    mock_manager.get_plugin_tables(mock_bot.plugin_dir, reload=True)
    mock_manager.get_plugin_tables(mock_bot.plugin_dir, reload=True)


_T = TypeVar("_T")


class WeirdObject(Generic[_T]):
    """
    This represents an object that returns a value for any attribute you ask for
    """

    def __init__(self, func: Callable[[WeirdObject[_T], str], _T]) -> None:
        self.func: Callable[[WeirdObject[_T], str], _T] = func

    def __getattr__(self, item: str) -> _T:
        return self.func(self, item)


def _test_weird_obj(
    patch_import_module: MagicMock,
    mock_manager: PluginManager,
    weird_obj: WeirdObject[_T],
) -> None:
    patch_import_module.return_value = MockModule(some_import=weird_obj)

    mock_manager.bot.loop.run_until_complete(
        mock_manager.load_plugin(mock_manager.bot.plugin_dir / "test.py")
    )


def test_plugin_with_objs_none_attr(
    mock_manager: PluginManager, patch_import_module: MagicMock
) -> None:
    _test_weird_obj(
        patch_import_module,
        mock_manager,
        WeirdObject(lambda *args: None),  # noqa: ARG005
    )


def test_plugin_with_objs_mock_attr(
    mock_manager: PluginManager, patch_import_module: MagicMock
) -> None:
    _test_weird_obj(
        patch_import_module,
        mock_manager,
        WeirdObject(lambda *args: MagicMock()),  # noqa: ARG005
    )


def test_plugin_with_objs_dict_attr(
    mock_manager: PluginManager, patch_import_module: MagicMock
) -> None:
    _test_weird_obj(
        patch_import_module,
        mock_manager,
        WeirdObject[dict[Any, Any]](lambda *args: {}),  # noqa: ARG005
    )


def test_plugin_with_objs_full_dict_attr(
    mock_manager: PluginManager, patch_import_module: PatchImportModule
) -> None:
    _test_weird_obj(
        patch_import_module,
        mock_manager,
        WeirdObject(lambda *args: {"some_thing": object()}),  # noqa: ARG005
    )


def test_plugin_load_disabled(
    mock_manager: PluginManager,
    patch_import_module: PatchImportModule,
    patch_import_reload: PatchImportReload,
) -> None:
    patch_import_module.reset_mock()
    patch_import_reload.reset_mock()
    patch_import_module.return_value = MockModule()
    mock_manager.bot.config_manager.update(
        {
            "plugin_loading": {
                "use_whitelist": True,
                "whitelist": ["plugins.bar"],
            }
        }
    )
    assert mock_manager.bot.loop.run_until_complete(
        mock_manager.load_plugin(mock_manager.bot.plugin_dir / "test.py")
    ) == LoadResult(status=LoadStatus.DISABLED)

    patch_import_module.assert_not_called()
    patch_import_reload.assert_not_called()
    assert (
        mock_manager.get_plugin(mock_manager.bot.plugin_dir / "test.py") is None
    )


class TestPluginLoad:
    @pytest.mark.usefixtures("patch_import_reload")
    async def test_duplicate_command(
        self,
        mock_manager: PluginManager,
        mock_bot: MockBot,
        patch_import_module: PatchImportModule,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:
        plugin_a = MockModule()
        plugin_b = MockModule()

        @hook.command("foo")
        def cmd_func():
            raise NotImplementedError

        @hook.command("foo")
        def cmd_func_2():
            raise NotImplementedError

        plugin_a.cmd_func = cmd_func
        plugin_b.cmd_func_2 = cmd_func_2

        patch_import_module.return_value = plugin_a
        plugin_dir = mock_bot.base_dir / "plugins"
        plugin_dir.mkdir(exist_ok=True)
        (plugin_dir / "__init__.py").touch()
        plugin_file = plugin_dir / "test.py"
        plugin_file.touch()

        await mock_manager.load_plugin(str(plugin_file))

        assert caplog_bot.record_tuples == [
            ("cloudbot", 20, "Loaded command foo from test.py"),
            (
                "cloudbot",
                10,
                "Loaded Command[name: foo, aliases: [], type: command, plugin: test, "
                "permissions: [], single_thread: False, threaded: True]",
            ),
        ]
        patch_import_module.return_value = plugin_b
        plugin_file_b = plugin_file.with_name("test2.py")
        plugin_file_b.touch()
        caplog_bot.clear()
        await mock_manager.load_plugin(str(plugin_file_b))

        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                30,
                "Plugin test2 attempted to register command foo which was already registered "
                "by test. Ignoring new assignment.",
            ),
            ("cloudbot", 20, "Loaded command foo from test2.py"),
            (
                "cloudbot",
                10,
                "Loaded Command[name: foo, aliases: [], type: command, plugin: test2, "
                "permissions: [], single_thread: False, threaded: True]",
            ),
        ]

        assert mock_manager.commands["foo"].function is cmd_func

        await mock_manager.unload_plugin(str(plugin_file))
        await mock_manager.unload_plugin(str(plugin_file_b))

    @pytest.mark.usefixtures("patch_import_reload")
    async def test_load_regex_hooks(
        self,
        mock_manager: PluginManager,
        mock_bot: MockBot,
        patch_import_module: PatchImportModule,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:
        mod = MockModule()

        @hook.regex(re.compile(r"."))
        def regex():
            raise NotImplementedError

        mod.regex = regex
        patch_import_module.return_value = mod
        plugin_dir = mock_bot.base_dir / "plugins"
        plugin_dir.mkdir(exist_ok=True)
        (plugin_dir / "__init__.py").touch()
        plugin_file = plugin_dir / "test.py"
        plugin_file.touch()

        await mock_manager.load_plugin(str(plugin_file))

        assert caplog_bot.record_tuples == [
            ("cloudbot", 20, "Loaded regex regex from test.py"),
            (
                "cloudbot",
                10,
                "Loaded Regex[regexes: [.], type: regex, plugin: test, permissions: [], "
                "single_thread: False, threaded: True]",
            ),
        ]
        assert len(mock_manager.regex_hooks) == 1
        caplog_bot.clear()

        await mock_manager.unload_plugin(str(plugin_file))
        assert len(mock_manager.regex_hooks) == 0
        assert caplog_bot.record_tuples == [
            ("cloudbot", 20, "Unloaded all plugins from test")
        ]

    @pytest.mark.usefixtures("patch_import_reload")
    async def test_load_periodic_hooks(
        self,
        mock_manager: PluginManager,
        mock_bot: MockBot,
        patch_import_module: PatchImportModule,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:
        mod = MockModule()

        @hook.periodic(60)
        def periodic():
            raise NotImplementedError

        mod.periodic = periodic
        patch_import_module.return_value = mod
        plugin_dir = mock_bot.base_dir / "plugins"
        plugin_dir.mkdir(exist_ok=True)
        (plugin_dir / "__init__.py").touch()
        plugin_file = plugin_dir / "test.py"
        plugin_file.touch()

        await mock_manager.load_plugin(str(plugin_file))

        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                20,
                "Loaded periodic hook (60 seconds) periodic from test.py",
            ),
            (
                "cloudbot",
                10,
                "Loaded Periodic[interval: [60], type: periodic, plugin: test, permissions: [], "
                "single_thread: False, threaded: True]",
            ),
        ]
        plugin: Plugin | None = mock_manager.get_plugin(str(plugin_file))
        assert plugin is not None
        assert len(plugin.tasks) == 1
        task: Task = plugin.tasks[0]
        caplog_bot.clear()

        await mock_manager.unload_plugin(str(plugin_file))
        await asyncio.sleep(0)
        assert caplog_bot.record_tuples == [
            ("cloudbot", 10, "Cancelling running tasks in test"),
            ("cloudbot", 20, "Cancelled 1 tasks from test"),
            ("cloudbot", 20, "Unloaded all plugins from test"),
        ]
        assert task.cancelled()


@pytest.mark.usefixtures("patch_import_reload")
async def test_load_all(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
) -> None:
    mod = MockModule()

    @hook.command("foo")
    def cmd_func():
        raise NotImplementedError

    started = 0
    stopped = 0

    @hook.on_start()
    def start() -> None:
        nonlocal started
        started += 1

    @hook.on_stop()
    def stop() -> None:
        nonlocal stopped
        stopped += 1

    mod.cmd_func = cmd_func
    mod.start = start
    mod.stop = stop

    patch_import_module.return_value = mod
    plugin_dir = mock_bot.base_dir / "plugins"
    plugin_dir.mkdir(exist_ok=True)
    (plugin_dir / "__init__.py").touch()
    plugin_file = plugin_dir / "test.py"
    plugin_file.touch()

    await mock_manager.load_all(str(plugin_dir))
    assert "foo" in mock_manager.commands
    assert mock_manager.commands["foo"].function is cmd_func
    assert started == 1
    assert stopped == 0

    await mock_manager.unload_all()

    assert stopped == 1

    assert "foo" not in mock_manager.commands


@pytest.mark.usefixtures("patch_import_reload")
class TestLoadAllTables:
    """SQLite only allows one writer, so creating tables shouldn't compete with anything else"""

    @staticmethod
    async def load_plugins(
        manager: PluginManager,
        patch_import_module: PatchImportModule,
        calls: list[str],
    ) -> None:
        manager.bot.plugin_dir.mkdir(exist_ok=True)
        modules: dict[str, MockModule] = {}
        for name in ("a", "b", "c"):

            @hook.on_start()
            async def start() -> None:
                calls.append("on_start")

            modules[f"plugins.{name}"] = MockModule(start=start)
            (manager.bot.plugin_dir / f"{name}.py").touch()

        async def create_tables(_bot: AbstractBot) -> None:
            calls.append("create")
            await asyncio.sleep(0.01)
            calls.append("created")

        patch_import_module.side_effect = modules.__getitem__
        with patch.object(Plugin, "create_tables", side_effect=create_tables):
            await manager.load_all(manager.bot.plugin_dir)

    async def test_order(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        calls: list[str] = []
        await self.load_plugins(mock_manager, patch_import_module, calls)
        assert calls == ["create", "created"] * 3 + ["on_start"] * 3
        assert len(mock_manager.plugins) == 3


@pytest.mark.usefixtures("patch_import_reload")
async def test_load_on_start_error(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    caplog_bot.set_level(logging.INFO)
    mod = MockModule()

    @hook.on_start()
    def start():
        raise ValueError

    mod.start = start

    patch_import_module.return_value = mod
    plugin_dir = mock_bot.base_dir / "plugins"
    plugin_dir.mkdir(exist_ok=True)
    (plugin_dir / "__init__.py").touch()
    plugin_file = plugin_dir / "test.py"
    plugin_file.touch()

    await mock_manager.load_plugin(str(plugin_file))

    assert caplog_bot.record_tuples == [
        ("cloudbot", 40, "Error in hook test:start"),
        (
            "cloudbot",
            30,
            "Not registering hooks from plugin test: on_start hook errored",
        ),
    ]
    assert not mock_manager.plugins


@pytest.mark.usefixtures("patch_import_reload")
class TestLoadResult:
    async def test_loaded(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        patch_import_module.return_value = MockModule()
        path = mock_manager.bot.plugin_dir / "test.py"
        assert await mock_manager.load_plugin(path) == LoadResult(
            status=LoadStatus.LOADED
        )

    async def test_import_error(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        error = ImportError("foo")
        patch_import_module.side_effect = error
        path = mock_manager.bot.plugin_dir / "test.py"
        result = await mock_manager.load_plugin(path)
        assert result.status is LoadStatus.FAILED
        assert result.exc_info is not None
        assert result.exc_info[:2] == (ImportError, error)
        assert not mock_manager.plugins

    async def test_on_start_error(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        @hook.on_start()
        def start() -> None:
            raise ValueError

        patch_import_module.return_value = MockModule(start=start)
        path = mock_manager.bot.plugin_dir / "test.py"
        assert await mock_manager.load_plugin(path) == LoadResult(
            status=LoadStatus.FAILED
        )
        assert not mock_manager.plugins

    async def test_load_all(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        """One plugin failing doesn't change the results of the others"""
        plugin_dir = mock_manager.bot.plugin_dir
        plugin_dir.mkdir(exist_ok=True)
        for name in ("good", "broken", "disabled"):
            (plugin_dir / f"{name}.py").touch()

        mock_manager.bot.config_manager.update(
            {"plugin_loading": {"blacklist": ["disabled"]}}
        )

        def import_module(name: str) -> MockModule:
            if name == "plugins.broken":
                raise ImportError(name)

            return MockModule()

        patch_import_module.side_effect = import_module
        results = await mock_manager.load_all(plugin_dir)
        assert {Path(path).name: result.status for path, result in results} == {
            "good.py": LoadStatus.LOADED,
            "broken.py": LoadStatus.FAILED,
            "disabled.py": LoadStatus.DISABLED,
        }
        assert set(mock_manager.plugins) == {str(plugin_dir / "good.py")}


@pytest.mark.usefixtures("patch_import_reload")
async def test_load_config_hooks(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    mod = MockModule()

    @hook.config()
    def config():
        raise NotImplementedError

    mod.config = config
    patch_import_module.return_value = mod
    plugin_dir = mock_bot.base_dir / "plugins"
    plugin_dir.mkdir(exist_ok=True)
    (plugin_dir / "__init__.py").touch()
    plugin_file = plugin_dir / "test.py"
    plugin_file.touch()

    await mock_manager.load_plugin(str(plugin_file))

    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Loaded Config hook config from test.py"),
        (
            "cloudbot",
            10,
            "Loaded ConfigHook[type: config, plugin: test, permissions: [], "
            "single_thread: False, threaded: True]",
        ),
    ]
    assert len(mock_manager.config_hooks) == 1
    caplog_bot.clear()

    await mock_manager.unload_plugin(str(plugin_file))
    assert len(mock_manager.config_hooks) == 0
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Unloaded all plugins from test")
    ]


@pytest.mark.usefixtures("patch_import_reload")
async def test_unload_raw_hooks(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    mod = MockModule()

    @hook.irc_raw("PRIVMSG")
    def irc_raw():
        raise NotImplementedError

    @hook.irc_raw("PRIVMSG")
    def irc_raw2():
        raise NotImplementedError

    mod.irc_raw = irc_raw
    mod.irc_raw2 = irc_raw2
    patch_import_module.return_value = mod
    plugin_dir = mock_bot.base_dir / "plugins"
    plugin_dir.mkdir(exist_ok=True)
    (plugin_dir / "__init__.py").touch()
    plugin_file = plugin_dir / "test.py"
    plugin_file.touch()

    await mock_manager.load_plugin(str(plugin_file))

    caplog_bot.clear()
    assert mock_manager.raw_triggers["PRIVMSG"][0].function is irc_raw

    await mock_manager.unload_plugin(str(plugin_file))

    assert len(mock_manager.raw_triggers["PRIVMSG"]) == 0
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Unloaded all plugins from test")
    ]


@pytest.mark.usefixtures("patch_import_reload")
async def test_unload_event_hooks(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    mod = MockModule()

    @hook.event(EventType.notice)
    def event():
        raise NotImplementedError

    @hook.event(EventType.notice)
    def event2():
        raise NotImplementedError

    mod.event = event
    mod.event2 = event2
    patch_import_module.return_value = mod
    plugin_dir = mock_bot.base_dir / "plugins"
    plugin_dir.mkdir(exist_ok=True)
    (plugin_dir / "__init__.py").touch()
    plugin_file = plugin_dir / "test.py"
    plugin_file.touch()

    await mock_manager.load_plugin(str(plugin_file))

    caplog_bot.clear()
    assert mock_manager.event_type_hooks[EventType.notice][0].function is event

    await mock_manager.unload_plugin(str(plugin_file))

    assert len(mock_manager.event_type_hooks[EventType.notice]) == 0
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Unloaded all plugins from test")
    ]


def test_safe_resolve() -> None:
    base_path = Path("/some/path/that/doesn't/exist")
    path = plugin.safe_resolve(base_path)
    assert str(path) == str(base_path.absolute())
    assert path.is_absolute()
    assert not path.exists()


@pytest.mark.parametrize(
    ("base_dir", "path", "expected"),
    [
        ("foo", "foo/plugins/bar.py", "plugins.bar"),
        ("some.base", "some.base/plugins/bar.py", "plugins.bar"),
    ],
)
async def test_file_path_to_import(
    base_dir: str,
    path: str,
    expected: str,
    mock_bot_factory: MockBotFactory,
    tmp_path: Path,
) -> None:
    mock_bot = mock_bot_factory(base_dir=tmp_path / base_dir)
    mock_bot.base_dir.mkdir(parents=True, exist_ok=True)
    assert (
        mock_bot.plugin_manager.file_path_to_import(tmp_path / path) == expected
    )


@pytest.mark.parametrize(
    ("do_sieve", "sieve_allow", "single_thread", "sieve_error"),
    list(
        itertools.product(
            [True, False], [True, False], [True, False], [True, False]
        )
    ),
)
async def test_launch(
    mock_manager: PluginManager,
    patch_import_module: PatchImportModule,
    do_sieve: bool,
    sieve_allow: bool,
    single_thread: bool,
    sieve_error: bool,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    caplog_bot.set_level(logging.INFO)
    called = False
    sieve_called = False
    post_called = 0

    @hook.command("test", do_sieve=do_sieve, singlethread=single_thread)
    def foo_cb() -> None:
        nonlocal called
        called = True

    @hook.sieve()
    @hook.sieve()
    def sieve_cb(_bot: AbstractBot, _event: Event, _hook: Hook[Any, Any]):
        nonlocal sieve_called
        sieve_called = True
        if sieve_error:
            raise Exception

        if sieve_allow:
            return _event

        return None

    @hook.post_hook()
    def post_hook(db: Session) -> None:
        nonlocal post_called
        post_called += 1
        assert db is not None

    mod = MockModule()

    mod.sieve_cb = sieve_cb
    mod.foo_cb = foo_cb
    mod.post_hook = post_hook

    patch_import_module.return_value = mod

    await mock_manager.load_plugin(
        mock_manager.bot.base_dir / "plugins/test.py"
    )

    event = CommandEvent(
        base_event=Event(bot=mock_manager.bot, hook=MagicMock()),
        hook=mock_manager.commands["test"],
        cmd_prefix=".",
        text="",
        triggered_command="test",
    )
    caplog_bot.clear()
    result = await mock_manager.launch(event.hook, event)
    if do_sieve:
        expected_post = 2 if sieve_allow and not sieve_error else 1
    else:
        expected_post = 1

    if sieve_error and sieve_called:
        assert result == called
        assert not called
        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                40,
                "Error running sieve test:sieve_cb on test:foo_cb:",
            )
        ]
    else:
        assert result == called
        assert called == (sieve_allow or not do_sieve)

    assert sieve_called == do_sieve
    assert post_called == expected_post


@pytest.mark.parametrize(
    ("do_sieve", "sieve_allow", "single_thread", "sieve_error"),
    list(
        itertools.product(
            [True, False], [True, False], [True, False], [True, False]
        )
    ),
)
async def test_launch_async(
    mock_manager: PluginManager,
    patch_import_module: PatchImportModule,
    do_sieve: bool,
    sieve_allow: bool,
    single_thread: bool,
    sieve_error: bool,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    caplog_bot.set_level(logging.INFO)
    called = False
    sieve_called = False
    post_called = 0

    @hook.command("test", do_sieve=do_sieve, singlethread=single_thread)
    async def foo_cb() -> None:
        nonlocal called
        called = True

    @hook.sieve()
    async def sieve_cb(
        _bot: AbstractBot, _event: Event, _hook: Hook[Any, Any]
    ) -> Event | None:
        nonlocal sieve_called
        sieve_called = True
        if sieve_error:
            raise Exception

        if sieve_allow:
            return _event

        return None

    @hook.post_hook()
    async def post_hook(db: Session) -> None:
        nonlocal post_called
        post_called += 1
        assert db is not None

    mod = MockModule()

    mod.sieve_cb = sieve_cb
    mod.foo_cb = foo_cb
    mod.post_hook = post_hook

    patch_import_module.return_value = mod

    await mock_manager.load_plugin(
        mock_manager.bot.base_dir / "plugins/test.py"
    )

    event = CommandEvent(
        base_event=Event(bot=mock_manager.bot, hook=MagicMock()),
        hook=mock_manager.commands["test"],
        cmd_prefix=".",
        text="",
        triggered_command="test",
    )
    caplog_bot.clear()
    result = await mock_manager.launch(event.hook, event)
    if do_sieve:
        expected_post = 2 if sieve_allow and not sieve_error else 1
    else:
        expected_post = 1

    if sieve_error and sieve_called:
        assert result == called
        assert not called
        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                40,
                "Error running sieve test:sieve_cb on test:foo_cb:",
            )
        ]
    else:
        assert result == called
        assert called == (sieve_allow or not do_sieve)

    assert sieve_called == do_sieve
    assert post_called == expected_post


async def test_create_tables(
    mock_bot: MockBot, caplog_bot: CloudBotLogCaptureFixture
) -> None:
    table = Table("test", database.metadata, Column("a", String))
    plugin = MagicMock()
    plugin.title = "test.py"
    plugin.tables = [table]
    await Plugin.create_tables(plugin, mock_bot)
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Registering tables for test.py")
    ]
    assert plugin.mock_calls == []
    inspector = inspect(mock_bot.db_engine)
    assert inspector.has_table(table.name)

    caplog_bot.clear()

    Plugin.unregister_tables(plugin, mock_bot)
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Unregistering tables for test.py")
    ]
    assert plugin.mock_calls == []


class TestUnloadDuringPostHook:
    """Unloading a plugin cancels its post hooks, which shouldn't affect the hooks they were launched for"""

    @staticmethod
    async def load_plugins(
        manager: PluginManager,
        patch_import_module: PatchImportModule,
        hooks: MockModule,
        started: asyncio.Event,
    ) -> None:
        @hook.post_hook()
        async def post_hook() -> None:
            started.set()
            await asyncio.Event().wait()

        modules = {
            "plugins.hooks": hooks,
            "plugins.post": MockModule(post_hook=post_hook),
        }
        patch_import_module.side_effect = modules.__getitem__
        for name in ("hooks", "post"):
            await manager.load_plugin(manager.bot.plugin_dir / f"{name}.py")

    async def test_unload_all(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        stopped: list[str] = []

        @hook.on_stop()
        async def first() -> None:
            stopped.append("first")

        @hook.on_stop()
        async def second() -> None:
            stopped.append("second")

        await self.load_plugins(
            mock_manager,
            patch_import_module,
            MockModule(first=first, second=second),
            asyncio.Event(),
        )
        # Unloading this waits on the post hook, until that plugin is unloaded
        async with asyncio.timeout(10):
            await mock_manager.unload_all()

        assert sorted(stopped) == ["first", "second"]
        assert not mock_manager.plugins

    async def test_launched_hook_succeeds(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        @hook.command("foo")
        async def foo() -> None:
            """- foo"""

        started = asyncio.Event()
        await self.load_plugins(
            mock_manager, patch_import_module, MockModule(foo=foo), started
        )
        cmd_hook = mock_manager.commands["foo"]
        event = Event(bot=mock_manager.bot, hook=cmd_hook)
        async with asyncio.timeout(10):
            task = asyncio.create_task(mock_manager.launch(cmd_hook, event))
            await started.wait()
            await mock_manager.unload_plugin(
                mock_manager.bot.plugin_dir / "post.py"
            )
            assert await task is True

    async def test_sieve_result_kept(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        called = False

        @hook.command("foo")
        async def foo() -> None:
            """- foo"""
            nonlocal called
            called = True

        @hook.sieve()
        async def sieve(
            _bot: AbstractBot, event: Event, _hook: Hook[Any, Any]
        ) -> Event:
            return event

        started = asyncio.Event()
        await self.load_plugins(
            mock_manager,
            patch_import_module,
            MockModule(foo=foo, sieve=sieve),
            started,
        )
        cmd_hook = mock_manager.commands["foo"]
        event = Event(bot=mock_manager.bot, hook=cmd_hook)
        async with asyncio.timeout(10):
            task = asyncio.create_task(mock_manager.launch(cmd_hook, event))
            await started.wait()
            assert not called
            await mock_manager.unload_plugin(
                mock_manager.bot.plugin_dir / "post.py"
            )
            assert await task is True

        assert called

    async def test_cancelled_launch_stops(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        """Cancelling the launch itself must still stop it"""

        @hook.command("foo")
        async def foo() -> None:
            """- foo"""

        started = asyncio.Event()
        await self.load_plugins(
            mock_manager, patch_import_module, MockModule(foo=foo), started
        )
        cmd_hook = mock_manager.commands["foo"]
        event = Event(bot=mock_manager.bot, hook=cmd_hook)
        async with asyncio.timeout(10):
            task = asyncio.create_task(mock_manager.launch(cmd_hook, event))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    async def test_other_post_hooks_run(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        """Post hooks after the cancelled one shouldn't be skipped"""
        called: list[str] = []

        @hook.command("foo")
        async def foo() -> None:
            """- foo"""

        @hook.post_hook(priority=Priority.LOWEST)
        async def second() -> None:
            called.append("second")

        @hook.post_hook(priority=Priority.LOWEST)
        async def third() -> None:
            called.append("third")

        started = asyncio.Event()
        await self.load_plugins(
            mock_manager,
            patch_import_module,
            MockModule(foo=foo, second=second, third=third),
            started,
        )
        cmd_hook = mock_manager.commands["foo"]
        event = Event(bot=mock_manager.bot, hook=cmd_hook)
        async with asyncio.timeout(10):
            task = asyncio.create_task(mock_manager.launch(cmd_hook, event))
            await started.wait()
            assert not called
            await mock_manager.unload_plugin(
                mock_manager.bot.plugin_dir / "post.py"
            )
            assert await task is True

        assert sorted(called) == ["second", "third"]

    async def test_unloaded_post_hook_skipped(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        """Post hooks which were unloaded before their turn shouldn't be run"""
        called: list[str] = []

        @hook.command("foo")
        async def foo() -> None:
            """- foo"""

        @hook.post_hook(priority=Priority.HIGHEST)
        async def unload() -> None:
            called.append("unload")
            await mock_manager.unload_plugin(
                mock_manager.bot.plugin_dir / "post.py"
            )

        started = asyncio.Event()
        await self.load_plugins(
            mock_manager,
            patch_import_module,
            MockModule(foo=foo, unload=unload),
            started,
        )
        cmd_hook = mock_manager.commands["foo"]
        event = Event(bot=mock_manager.bot, hook=cmd_hook)
        async with asyncio.timeout(10):
            assert await mock_manager.launch(cmd_hook, event) is True

        assert called == ["unload"]
        assert not started.is_set()


async def test_post_hook_stops_others(
    mock_manager: PluginManager, patch_import_module: PatchImportModule
) -> None:
    """Returning False from a post hook should stop the rest from running"""
    called: list[str] = []

    @hook.command("foo")
    async def foo() -> None:
        """- foo"""

    @hook.post_hook(priority=Priority.HIGHEST)
    async def first() -> bool:
        called.append("first")
        return False

    @hook.post_hook(priority=Priority.LOWEST)
    async def second() -> None:
        called.append("second")

    patch_import_module.return_value = MockModule(
        foo=foo, first=first, second=second
    )
    await mock_manager.load_plugin(mock_manager.bot.plugin_dir / "test.py")
    cmd_hook = mock_manager.commands["foo"]
    event = Event(bot=mock_manager.bot, hook=cmd_hook)
    assert await mock_manager.launch(cmd_hook, event) is True
    assert called == ["first"]


@pytest.mark.usefixtures("temp_metadata")
class TestFailedLoadTableRollback:
    @staticmethod
    def _write_plugin(plugin_dir: Path, name: str, source: str) -> Path:
        plugin_dir.mkdir(parents=True, exist_ok=True)
        init_file = plugin_dir / "__init__.py"
        if not init_file.exists():
            init_file.write_text("", encoding="utf-8")

        path = plugin_dir / f"{name}.py"
        path.write_text(source, encoding="utf-8")
        pycache = plugin_dir / "__pycache__"
        if pycache.exists():
            for pyc in pycache.glob(f"{name}.*.pyc"):
                pyc.unlink()

        return path

    @pytest.mark.usefixtures("patch_import_reload")
    async def test_core_table_unregistered_on_import_error(
        self,
        mock_bot_factory: MockBotFactory,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mock_bot = mock_bot_factory(base_dir=tmp_path)
        plugin_name = "_test_rollback_core"
        mod_name = f"plugins.{plugin_name}"
        monkeypatch.syspath_prepend(str(tmp_path))
        path = self._write_plugin(
            mock_bot.plugin_dir,
            plugin_name,
            """
from sqlalchemy import Column, Integer, Table
from cloudbot.util import database

tbl = Table(
    "rollback_core_tbl",
    database.metadata,
    Column("id", Integer, primary_key=True),
)
raise RuntimeError("boom")
""",
        )
        try:
            importlib.invalidate_caches()
            result = await mock_bot.plugin_manager.load_plugin(path)
            assert result.status is LoadStatus.FAILED
            assert "rollback_core_tbl" not in database.metadata.tables

            self._write_plugin(
                mock_bot.plugin_dir,
                plugin_name,
                """
from sqlalchemy import Column, Integer, Table
from cloudbot.util import database

tbl = Table(
    "rollback_core_tbl",
    database.metadata,
    Column("id", Integer, primary_key=True),
)
""",
            )
            sys.modules.pop(mod_name, None)
            importlib.invalidate_caches()
            result = await mock_bot.plugin_manager.load_plugin(path)
            assert result.status is LoadStatus.LOADED
            assert "rollback_core_tbl" in database.metadata.tables
        finally:
            await mock_bot.plugin_manager.unload_plugin(path)
            sys.modules.pop(mod_name, None)
            sys.modules.pop("plugins", None)

    async def test_orm_table_unregistered_on_import_error(
        self,
        mock_bot_factory: MockBotFactory,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mock_bot = mock_bot_factory(base_dir=tmp_path)
        plugin_name = "_test_rollback_orm"
        mod_name = f"plugins.{plugin_name}"
        monkeypatch.syspath_prepend(str(tmp_path))
        path = self._write_plugin(
            mock_bot.plugin_dir,
            plugin_name,
            """
from sqlalchemy.orm import Mapped, mapped_column
from cloudbot.util import database

class RollbackOrmModel(database.Base):
    __tablename__ = "rollback_orm_tbl"
    id: Mapped[int] = mapped_column(primary_key=True)

raise RuntimeError("boom")
""",
        )
        try:
            importlib.invalidate_caches()
            result = await mock_bot.plugin_manager.load_plugin(path)
            assert result.status is LoadStatus.FAILED
            assert "rollback_orm_tbl" not in database.metadata.tables
            assert not list(database.Base.registry.mappers)

            self._write_plugin(
                mock_bot.plugin_dir,
                plugin_name,
                """
from sqlalchemy.orm import Mapped, mapped_column
from cloudbot.util import database

class RollbackOrmModel(database.Base):
    __tablename__ = "rollback_orm_tbl"
    id: Mapped[int] = mapped_column(primary_key=True)
""",
            )
            sys.modules.pop(mod_name, None)
            importlib.invalidate_caches()
            result = await mock_bot.plugin_manager.load_plugin(path)
            assert result.status is LoadStatus.LOADED
            assert "rollback_orm_tbl" in database.metadata.tables
        finally:
            await mock_bot.plugin_manager.unload_plugin(path)
            sys.modules.pop(mod_name, None)
            sys.modules.pop("plugins", None)

    async def test_reload_failure_unregisters_tables(
        self,
        mock_bot_factory: MockBotFactory,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mock_bot = mock_bot_factory(base_dir=tmp_path)
        plugin_name = "_test_rollback_reload"
        mod_name = f"plugins.{plugin_name}"
        monkeypatch.syspath_prepend(str(tmp_path))
        path = self._write_plugin(
            mock_bot.plugin_dir,
            plugin_name,
            """
from sqlalchemy import Column, Integer, Table
from cloudbot.util import database

tbl = Table(
    "rollback_reload_tbl",
    database.metadata,
    Column("id", Integer, primary_key=True),
)
""",
        )
        try:
            importlib.invalidate_caches()
            result = await mock_bot.plugin_manager.load_plugin(path)
            assert result.status is LoadStatus.LOADED
            assert "rollback_reload_tbl" in database.metadata.tables

            self._write_plugin(
                mock_bot.plugin_dir,
                plugin_name,
                """
from sqlalchemy import Column, Integer, Table
from cloudbot.util import database

tbl = Table(
    "rollback_reload_tbl",
    database.metadata,
    Column("id", Integer, primary_key=True),
)
raise RuntimeError("reload boom")
""",
            )
            importlib.invalidate_caches()
            result = await mock_bot.plugin_manager.load_plugin(path)
            assert result.status is LoadStatus.FAILED
            assert "rollback_reload_tbl" not in database.metadata.tables

            self._write_plugin(
                mock_bot.plugin_dir,
                plugin_name,
                """
from sqlalchemy import Column, Integer, Table
from cloudbot.util import database

tbl = Table(
    "rollback_reload_tbl",
    database.metadata,
    Column("id", Integer, primary_key=True),
)
""",
            )
            importlib.invalidate_caches()
            result = await mock_bot.plugin_manager.load_plugin(path)
            assert result.status is LoadStatus.LOADED
            assert "rollback_reload_tbl" in database.metadata.tables
        finally:
            await mock_bot.plugin_manager.unload_plugin(path)
            sys.modules.pop(mod_name, None)
            sys.modules.pop("plugins", None)

    @pytest.mark.usefixtures("patch_import_reload")
    async def test_create_tables_failure_unregisters_tables(
        self,
        mock_manager: PluginManager,
        patch_import_module: PatchImportModule,
    ) -> None:
        def import_with_table(_name: str) -> MockModule:
            table = Table(
                "rollback_create_tbl", database.metadata, Column("a", String)
            )
            return MockModule(tbl=table)

        patch_import_module.side_effect = import_with_table
        path = mock_manager.bot.plugin_dir / "create_fail.py"
        with (
            patch.object(
                Plugin, "create_tables", side_effect=RuntimeError("db error")
            ),
            pytest.raises(RuntimeError, match="db error"),
        ):
            await mock_manager.load_plugin(path)

        assert "rollback_create_tbl" not in database.metadata.tables
