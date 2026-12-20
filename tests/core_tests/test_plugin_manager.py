from __future__ import annotations

import asyncio
import itertools
import logging
import re
import shutil
import sys
from asyncio import Task
from pathlib import Path
from typing import TYPE_CHECKING, Any, Generic
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from sqlalchemy import Column, String, Table, inspect
from sqlalchemy.orm import Mapped, Session, mapped_column
from typing_extensions import TypeVar

from cloudbot import hook, plugin
from cloudbot.event import CommandEvent, Event, EventType
from cloudbot.plugin import DuplicatePluginTableError, Plugin, PluginManager
from cloudbot.util import database
from tests.util import get_data_path
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from cloudbot.bot import CloudBot
    from cloudbot.plugin_hooks import Hook
    from tests.util import PatchImportModule, PatchImportReload
    from tests.util.mock_bot import (
        CloudBotLogCaptureFixture,
        MockBot,
        MockBotFactory,
    )
    from tests.util.mock_db import MockDB


@pytest_asyncio.fixture()
async def mock_bot(
    mock_bot_factory: MockBotFactory, tmp_path: Path
) -> AsyncGenerator[MockBot]:
    tmp_base = tmp_path / "tmp"
    tmp_base.mkdir(exist_ok=True)

    yield mock_bot_factory(base_dir=tmp_base)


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


@pytest.mark.usefixtures("temp_metadata")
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


def test_plugin_load_with_deps(
    mock_manager: PluginManager,
    patch_import_module: MagicMock,
    patch_import_reload: MagicMock,
) -> None:
    patch_import_module.return_value = mod = MockModule(
        __deps__=["mod_a", "mod_b"]
    )
    mock_manager.bot.loop.run_until_complete(
        mock_manager.load_plugin(mock_manager.bot.plugin_dir / "test.py")
    )
    patch_import_module.assert_called_once_with("plugins.test")
    patch_import_reload.assert_not_called()
    plugin = mock_manager.get_plugin(mock_manager.bot.plugin_dir / "test.py")
    assert plugin is not None
    assert plugin.code is mod
    assert plugin.deps == ["mod_a", "mod_b"]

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


@pytest.fixture
def reset_sys_modules():
    old_mods = sys.modules.copy()
    yield
    sys.modules.clear()
    sys.modules.update(old_mods)


@pytest.mark.asyncio
@pytest.mark.usefixtures("reset_sys_modules")
async def test_track_plugin_imports(
    monkeypatch: pytest.MonkeyPatch, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(plugin_folder="mock_plugins")
    shutil.copytree(get_data_path() / "mock_plugins", mock_bot.plugin_dir)
    monkeypatch.syspath_prepend(mock_bot.plugin_dir.parent)
    manager = mock_bot.plugin_manager
    manager._set_plugin_dir(mock_bot.plugin_dir)
    _, mod_deps = mock_bot.plugin_manager._load_mod("mock_plugins.plugin1")
    assert mod_deps == ["mock_plugins.plugin2"]
    _, mod_deps = mock_bot.plugin_manager._load_mod("mock_plugins.plugin2")
    assert mod_deps == ["mock_plugins.plugin3"]


@pytest.mark.asyncio
@pytest.mark.usefixtures("reset_sys_modules")
async def test_plugin_deps(
    monkeypatch: pytest.MonkeyPatch, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(plugin_folder="mock_plugins")
    shutil.copytree(get_data_path() / "mock_plugins", mock_bot.plugin_dir)
    monkeypatch.syspath_prepend(mock_bot.plugin_dir.parent)
    manager = mock_bot.plugin_manager
    await manager.load_all(mock_bot.plugin_dir)
    assert {plugin.title for plugin in manager.plugins.values()} == {
        "plugin1",
        "plugin2",
        "plugin3",
    }
    plugin1 = manager.find_plugin("plugin1")
    plugin2 = manager.find_plugin("plugin2")
    plugin3 = manager.find_plugin("plugin3")
    assert plugin1 is not None
    assert plugin2 is not None
    assert plugin3 is not None
    assert plugin1.deps == ["plugin2"]
    assert plugin2.deps == ["plugin3"]
    assert plugin3.deps == []
    assert manager._dependency_map.get_dependencies(plugin1.title) == [
        "plugin2",
        "plugin3",
    ]
    assert manager._dependency_map.get_plugins(plugin1.title) == []
    assert manager._dependency_map.get_dependencies(plugin2.title) == [
        "plugin3"
    ]
    assert manager._dependency_map.get_plugins(plugin2.title) == ["plugin1"]
    assert manager._dependency_map.get_dependencies(plugin3.title) == []
    assert manager._dependency_map.get_plugins(plugin3.title) == [
        "plugin2",
        "plugin1",
    ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("reset_sys_modules")
async def test_plugin_deps_relative(
    monkeypatch: pytest.MonkeyPatch,
    mock_bot_factory: MockBotFactory,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    mock_bot = mock_bot_factory(plugin_folder="mock_plugins_relative")
    shutil.copytree(
        get_data_path() / "mock_plugins_relative", mock_bot.plugin_dir
    )
    monkeypatch.syspath_prepend(mock_bot.plugin_dir.parent)
    manager = mock_bot.plugin_manager
    await manager.load_all(mock_bot.plugin_dir)
    assert caplog_bot.record_tuples == []
    assert {plugin.title for plugin in manager.plugins.values()} == {
        "plugin2",
        "plugin3",
        "plugin4",
        "plugin_pkg.plugin1",
    }
    plugin1 = manager.find_plugin("plugin_pkg.plugin1")
    plugin2 = manager.find_plugin("plugin2")
    plugin3 = manager.find_plugin("plugin3")
    plugin4 = manager.find_plugin("plugin4")
    assert plugin1 is not None
    assert plugin2 is not None
    assert plugin3 is not None
    assert plugin4 is not None
    assert plugin1.deps == ["plugin2", "plugin3"]
    assert plugin2.deps == ["plugin3"]
    assert plugin3.deps == ["plugin4"]
    assert plugin4.deps == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("reset_sys_modules", "temp_metadata")
async def test_plugin_deps_dupe_tables(
    monkeypatch: pytest.MonkeyPatch, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(plugin_folder="mock_plugins_dupe_table")
    shutil.copytree(
        get_data_path() / "mock_plugins_dupe_table", mock_bot.plugin_dir
    )
    monkeypatch.syspath_prepend(mock_bot.plugin_dir.parent)
    manager = mock_bot.plugin_manager
    with pytest.raises(DuplicatePluginTableError):
        await manager.load_all(mock_bot.plugin_dir)


@pytest.mark.asyncio
@pytest.mark.usefixtures("reset_sys_modules")
async def test_plugin_reload(
    monkeypatch: pytest.MonkeyPatch,
    mock_bot_factory: MockBotFactory,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    mock_bot = mock_bot_factory(plugin_folder="mock_plugins")
    shutil.copytree(get_data_path() / "mock_plugins", mock_bot.plugin_dir)
    monkeypatch.syspath_prepend(mock_bot.plugin_dir.parent)
    manager = mock_bot.plugin_manager
    await manager.load_all(mock_bot.plugin_dir)
    plugin1 = manager.find_plugin("plugin1")
    plugin2 = manager.find_plugin("plugin2")
    plugin3 = manager.find_plugin("plugin3")
    assert plugin1 is not None
    assert plugin2 is not None
    assert plugin3 is not None
    with Path(plugin2.file_path).open(mode="a", encoding="utf-8") as f:  # noqa: ASYNC230
        f.write("""
from cloudbot import hook
@hook.command()
def mycmd() -> str:
    return "foo bar"
""")

    with Path(plugin1.file_path).open(mode="a", encoding="utf-8") as f:  # noqa: ASYNC230
        f.write("""
from cloudbot import hook
@hook.command()
def mycmd1() -> str:
    return "foo bar"
""")

    assert set(manager.commands) == set()
    plugin3_file_path = plugin3.file_path
    del plugin1
    del plugin2
    del plugin3

    await manager.reload_plugin(plugin3_file_path)
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Unloaded all plugins from plugin1"),
        ("cloudbot", 20, "Unloaded all plugins from plugin2"),
        ("cloudbot", 20, "Unloaded all plugins from plugin3"),
        ("cloudbot", 20, "Loaded command mycmd from plugin2.py"),
        (
            "cloudbot",
            10,
            "Loaded Command[name: mycmd, aliases: [], type: command, plugin: plugin2, permissions: [], single_thread: False, threaded: True]",
        ),
        ("cloudbot", 20, "Loaded command mycmd1 from plugin1.py"),
        (
            "cloudbot",
            10,
            "Loaded Command[name: mycmd1, aliases: [], type: command, plugin: plugin1, permissions: [], single_thread: False, threaded: True]",
        ),
    ]
    assert set(manager.commands) == {"mycmd", "mycmd1"}


@pytest.mark.asyncio
@pytest.mark.usefixtures("reset_sys_modules")
async def test_plugin_reload_child(
    monkeypatch: pytest.MonkeyPatch,
    mock_bot_factory: MockBotFactory,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    mock_bot = mock_bot_factory(plugin_folder="mock_plugins")
    shutil.copytree(get_data_path() / "mock_plugins", mock_bot.plugin_dir)
    monkeypatch.syspath_prepend(mock_bot.plugin_dir.parent)
    manager = mock_bot.plugin_manager
    await manager.load_all(mock_bot.plugin_dir)
    plugin1 = manager.find_plugin("plugin1")
    plugin2 = manager.find_plugin("plugin2")
    plugin3 = manager.find_plugin("plugin3")
    assert plugin1 is not None
    assert plugin2 is not None
    assert plugin3 is not None
    with Path(plugin2.file_path).open(mode="a", encoding="utf-8") as f:  # noqa: ASYNC230
        f.write("""
from cloudbot import hook
@hook.command()
def mycmd() -> str:
    return "foo bar"
""")

    with Path(plugin1.file_path).open(mode="a", encoding="utf-8") as f:  # noqa: ASYNC230
        f.write("""
from cloudbot import hook
@hook.command()
def mycmd1() -> str:
    return "foo bar"
""")

    assert set(manager.commands) == set()
    plugin1_file_path = plugin1.file_path
    del plugin1
    del plugin2
    del plugin3
    await manager.reload_plugin(plugin1_file_path)
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Unloaded all plugins from plugin1"),
        ("cloudbot", 20, "Loaded command mycmd1 from plugin1.py"),
        (
            "cloudbot",
            10,
            "Loaded Command[name: mycmd1, aliases: [], type: command, plugin: plugin1, permissions: [], single_thread: False, threaded: True]",
        ),
    ]
    assert set(manager.commands) == {"mycmd1"}


@pytest.mark.asyncio
async def test_get_plugin_tables_reentrant(
    mock_bot_factory: MockBotFactory,
) -> None:
    mock_bot = mock_bot_factory(base_dir=Path.cwd().resolve())
    assert mock_bot.plugin_dir.exists()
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
    assert (
        mock_manager.bot.loop.run_until_complete(
            mock_manager.load_plugin(mock_manager.bot.plugin_dir / "test.py")
        )
        is None
    )

    patch_import_module.assert_not_called()
    patch_import_reload.assert_not_called()
    assert (
        mock_manager.get_plugin(mock_manager.bot.plugin_dir / "test.py") is None
    )


class TestPluginLoad:
    @pytest.mark.asyncio
    @pytest.mark.usefixtures("patch_import_reload")
    async def test_duplicate_command(
        self,
        mock_manager: PluginManager,
        mock_bot: MockBot,
        patch_import_module: PatchImportModule,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:
        @hook.command("foo")
        def cmd_func():
            raise NotImplementedError

        @hook.command("foo")
        def cmd_func_2():
            raise NotImplementedError

        plugin_a = MockModule(cmd_func=cmd_func)
        plugin_b = MockModule(cmd_func_2=cmd_func_2)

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

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("patch_import_reload")
    async def test_load_regex_hooks(
        self,
        mock_manager: PluginManager,
        mock_bot: MockBot,
        patch_import_module: PatchImportModule,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:

        @hook.regex(re.compile(r"."))
        def regex():
            raise NotImplementedError

        mod = MockModule(regex=regex)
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

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("patch_import_reload")
    async def test_load_periodic_hooks(
        self,
        mock_manager: PluginManager,
        mock_bot: MockBot,
        patch_import_module: PatchImportModule,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:

        @hook.periodic(60)
        def periodic():
            raise NotImplementedError

        mod = MockModule(periodic=periodic)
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


@pytest.mark.asyncio
@pytest.mark.usefixtures("patch_import_reload")
async def test_load_all(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
) -> None:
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

    mod = MockModule(cmd_func=cmd_func, start=start, stop=stop)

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


@pytest.mark.asyncio
@pytest.mark.usefixtures("patch_import_reload")
async def test_load_on_start_error(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    caplog_bot.set_level(logging.INFO)

    @hook.on_start()
    def start():
        raise ValueError

    mod = MockModule(start=start)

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


@pytest.mark.asyncio
@pytest.mark.usefixtures("patch_import_reload")
async def test_load_config_hooks(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    @hook.config()
    def config():
        raise NotImplementedError

    mod = MockModule(config=config)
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


@pytest.mark.asyncio
@pytest.mark.usefixtures("patch_import_reload")
async def test_unload_raw_hooks(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    @hook.irc_raw("PRIVMSG")
    def irc_raw():
        raise NotImplementedError

    @hook.irc_raw("PRIVMSG")
    def irc_raw2():
        raise NotImplementedError

    mod = MockModule(irc_raw=irc_raw, irc_raw2=irc_raw2)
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


@pytest.mark.asyncio
@pytest.mark.usefixtures("patch_import_reload")
async def test_unload_event_hooks(
    mock_manager: PluginManager,
    mock_bot: MockBot,
    patch_import_module: PatchImportModule,
    caplog_bot: CloudBotLogCaptureFixture,
) -> None:
    @hook.event(EventType.notice)
    def event():
        raise NotImplementedError

    @hook.event(EventType.notice)
    def event2():
        raise NotImplementedError

    mod = MockModule(event=event, event2=event2)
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
def test_file_path_to_import(
    base_dir: str,
    path: str,
    expected: str,
    mock_manager: PluginManager,
    mock_bot: MockBot,
    tmp_path: Path,
) -> None:
    mock_bot.base_dir = tmp_path / base_dir
    assert mock_manager.file_path_to_import(tmp_path / path) == expected


@pytest.mark.asyncio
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
    def sieve_cb(_bot: CloudBot, _event: Event, _hook: Hook[Any, Any]):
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

    mod = MockModule(sieve_cb=sieve_cb, foo_cb=foo_cb, post_hook=post_hook)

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
        if sieve_allow and not sieve_error:
            expected_post = 2
        else:
            expected_post = 1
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


@pytest.mark.asyncio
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
        _bot: CloudBot, _event: Event, _hook: Hook[Any, Any]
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

    mod = MockModule(sieve_cb=sieve_cb, foo_cb=foo_cb, post_hook=post_hook)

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
        if sieve_allow and not sieve_error:
            expected_post = 2
        else:
            expected_post = 1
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


@pytest.mark.asyncio
async def test_create_tables(
    mock_bot_factory: MockBotFactory,
    caplog_bot: CloudBotLogCaptureFixture,
    mock_db: MockDB,
) -> None:
    db = mock_db
    bot = mock_bot_factory(db=db)
    table = Table("test", database.metadata, Column("a", String))
    plugin = MagicMock()
    plugin.title = "test.py"
    plugin.tables = [table]
    await Plugin.create_tables(plugin, bot)
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Registering tables for test.py")
    ]
    assert plugin.mock_calls == []
    inspector = inspect(bot.db_engine)
    assert inspector.has_table(table.name)

    caplog_bot.clear()

    Plugin.unregister_tables(plugin, bot)
    assert caplog_bot.record_tuples == [
        ("cloudbot", 20, "Unregistering tables for test.py")
    ]
    assert plugin.mock_calls == []
