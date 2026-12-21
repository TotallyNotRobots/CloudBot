from __future__ import annotations

import asyncio
import builtins
import importlib
import inspect
import logging
import sys
import threading
from asyncio import Task
from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum, auto
from operator import attrgetter
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Protocol,
    Self,
    assert_never,
    cast,
)
from weakref import WeakValueDictionary

from sqlalchemy import Table
from typing_extensions import ParamSpec, TypedDict, TypeVar

from cloudbot.event import Event, EventType, PostHookEvent
from cloudbot.hook import Hooks, HookType
from cloudbot.plugin_hooks import (
    CommandHook,
    ConfigHook,
    EventHook,
    Hook,
    IrcOutHook,
    OnCapAckHook,
    OnCapAvailableHook,
    OnConnectHook,
    OnStartHook,
    OnStopHook,
    PeriodicHook,
    PermHook,
    PostHookHook,
    RawHook,
    RegexHook,
    SieveHook,
    hook_name_to_plugin,
)
from cloudbot.util import LOADED_ATTR, database
from cloudbot.util.database import create_table
from cloudbot.util.func_utils import call_with_args

if TYPE_CHECKING:
    from collections.abc import (
        Awaitable,
        Callable,
        Generator,
        Iterable,
        Mapping,
        MutableMapping,
        Sequence,
    )
    from re import Pattern
    from types import ModuleType, TracebackType

    from cloudbot.bot import AbstractBot, CloudBot
    from cloudbot.typedefs import AsyncCallable, OptExcInfo, StrPath

logger = logging.getLogger("cloudbot")

_HookT = TypeVar("_HookT", bound=Hook[Any, Any])

_T = TypeVar("_T")
_P = ParamSpec("_P")


@dataclass
class PluginHooks:
    _hooks: dict[HookType, list[Hook[Any, Any]]] = field(default_factory=dict)

    def get_all(self) -> Iterable[Hook[Any, Any]]:
        for hooks in self._hooks.values():
            yield from hooks

    def get(self, hook_cls: type[_HookT]) -> list[_HookT]:
        return cast("list[_HookT]", self._hooks.get(hook_cls.get_type(), []))

    def add(self, hook: Hook[Any, Any]) -> None:
        self._hooks.setdefault(hook.type, []).append(hook)


def find_hooks(parent: Plugin, module: ModuleType) -> PluginHooks:
    hooks = PluginHooks()
    for func in module.__dict__.values():  # pyrefly: ignore[explicit-any-use]
        func_mod = getattr(func, "__module__", None)
        if func_mod != module.__name__:
            continue

        func_hooks = Hooks.pop_from_func(func)  # pyrefly: ignore[explicit-any-use]
        if func_hooks is None:
            continue

        for _, func_hook in func_hooks.items():
            hooks.add(
                hook_name_to_plugin(func_hook.type)(parent, func_hook)  # pyrefly: ignore[bad-argument-type] # Map is indexed by `type`, the constructors match
            )

    return hooks


def find_tables(code: ModuleType) -> list[Table]:
    tables: list[Table] = []
    for obj in code.__dict__.values():
        if isinstance(obj, Table) and obj.metadata == database.metadata:
            # if it's a Table, and it's using our metadata, append it to the list
            tables.append(obj)
        elif isinstance(obj, type) and issubclass(obj, database.Base):
            obj_mod = getattr(obj, "__module__", None)
            if obj_mod != code.__name__:
                continue

            tables.append(cast("Table", obj.__table__))

    return tables


def safe_resolve(path_obj: Path) -> Path:
    """Resolve the parts of a path that exist, allowing a non-existent path
    to be resolved to allow resolution of its parents

    :param path_obj: The `Path` object to resolve
    :return: The safely resolved `Path`
    """
    unresolved: list[str] = []
    while not path_obj.exists():
        unresolved.append(path_obj.name)
        path_obj = path_obj.parent

    path_obj = path_obj.resolve()

    for part in reversed(unresolved):
        path_obj /= part

    return path_obj


class HookHookDict(TypedDict):
    post: list[PostHookHook]


class CapHookDict(TypedDict):
    on_ack: MutableMapping[str, list[OnCapAckHook]]
    on_available: MutableMapping[str, list[OnCapAvailableHook]]


def _validate_hook_return(val: _T | Awaitable[_T]) -> _T:
    if inspect.isawaitable(val):
        raise TypeError("Hook returned awaitable")

    return val


class Import(Protocol):
    def __call__(
        self,
        name: str,
        globals: Mapping[str, object] | None = None,  # noqa: A002
        locals: Mapping[str, object] | None = None,  # noqa: A002
        fromlist: Sequence[str] | None = None,
        level: int = 0,
    ) -> ModuleType: ...


_import_lock = threading.RLock()


class ImportTracker:
    def __init__(
        self,
        *,
        name: str,
        reload: bool,
        mark_loaded: bool,
        plugin_manager: PluginManager,
    ) -> None:
        super().__init__()
        self._lookups: list[str] = []
        self._old_import: Import = builtins.__import__
        self._wrapped_import: Import = self._old_import
        self._name = name
        self._reload = reload
        self._mark_loaded = mark_loaded
        self._plugin_manager = plugin_manager

    def __enter__(self) -> Self:
        self._old_import = builtins.__import__
        self._wrapped_import = self._old_import
        if isinstance(self._wrapped_import, type(self)):
            self._wrapped_import = self._wrapped_import._wrapped_import

        builtins.__import__ = self
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        builtins.__import__ = self._old_import

    def get_imported_modules(self) -> list[str]:
        return self._lookups

    def __call__(
        self,
        name: str,
        globals: Mapping[str, object] | None = None,  # noqa: A002
        locals: Mapping[str, object] | None = None,  # noqa: A002
        fromlist: Sequence[str] | None = None,
        level: int = 0,
    ) -> ModuleType:
        if globals:
            # pyrefly: ignore[bad-assignment]
            pkg: str = globals["__package__"]
        else:
            pkg = ""

        names: list[str] = []
        if level:
            names = pkg.split(".")
            if level > 1:
                names = names[: -(level - 1)]

        if name:
            names.append(name)

        full_name = ".".join(names)

        if "." in full_name:
            parent = full_name.rsplit(".", maxsplit=1)[0]
        else:
            parent = None

        required_plugins: list[str] = []
        plugin_packages = self._plugin_manager.get_plugin_packages()
        if full_name in plugin_packages:
            if not fromlist:
                raise ImportError(
                    "Importing plugin package directly, that's weird!"
                )

            # importing from a package, so check the fromlist
            required_plugins = [f"{full_name}.{item}" for item in fromlist]
        elif parent in plugin_packages:
            # importing from a plugin directly
            required_plugins = [full_name]

        required_plugins = [
            req for req in required_plugins if req != self._name
        ]

        for plugin_name in required_plugins:
            self._plugin_manager._load_mod(
                name=plugin_name, reload=False, mark_loaded=False
            )

        self._lookups.extend(required_plugins)
        return self._wrapped_import(name, globals, locals, fromlist, level)


def _get_packages(path: Path, *, root: Path | None = None) -> Generator[str]:
    if root is None:
        root = path
        if path.is_dir() and (path / "__init__.py").exists():
            yield ".".join(path.relative_to(root.parent).parts)
        else:
            return

    for p in path.iterdir():
        if p.is_dir() and (p / "__init__.py").exists():
            yield ".".join(p.relative_to(root.parent).parts)
            yield from _get_packages(p, root=root)


class CircularDependencyError(Exception):
    def __init__(self, deps: list[str]) -> None:
        super().__init__(f"Circular dependency: {deps}")


@dataclass
class DependencyMap:
    _plugin_to_dependencies: defaultdict[str, list[str]] = field(
        default_factory=lambda: defaultdict(list)
    )
    _dependency_to_plugins: defaultdict[str, list[str]] = field(
        default_factory=lambda: defaultdict(list)
    )

    def update(self, other: Self) -> None:
        self._dependency_to_plugins.update(other._dependency_to_plugins)
        self._plugin_to_dependencies.update(other._plugin_to_dependencies)

    def clear(self) -> None:
        self._dependency_to_plugins.clear()
        self._plugin_to_dependencies.clear()

    def copy(self) -> Self:
        return deepcopy(self)

    def get_plugins(self, name: str) -> list[str]:
        stack: list[str] = [name]
        out: list[str] = []
        while stack:
            item = stack.pop(0)
            for plugin in self._dependency_to_plugins[item]:
                if plugin in out:
                    continue

                stack.append(plugin)
                out.append(plugin)

        return out

    def get_dependencies(self, name: str) -> list[str]:
        stack: list[str] = [name]
        out: list[str] = []
        while stack:
            item = stack.pop(0)
            for plugin in self._plugin_to_dependencies[item]:
                if plugin in out:
                    continue

                stack.append(plugin)
                out.append(plugin)

        return out

    def add_dep(self, plugin: str, dependency: str) -> None:
        self._plugin_to_dependencies[plugin].append(dependency)
        self._dependency_to_plugins[dependency].append(plugin)

    def rem_dep(self, name: str) -> None:
        dependencies = self._plugin_to_dependencies.pop(name, [])
        for dependency in dependencies:
            self._dependency_to_plugins[dependency].remove(name)

    def validate_no_circular_deps(self, name: str) -> None:
        if name in (deps := self.get_dependencies(name)):
            raise CircularDependencyError(deps)

        if name in (deps := self.get_plugins(name)):
            raise CircularDependencyError(deps)


class PluginLoadReturn(Enum):
    OK = auto()
    NOT_LOADED = auto()  # No error, not loaded (disabled by config, or not loaded so can't unload)
    ERROR = auto()


class PluginManager:
    """
    PluginManager is the core of CloudBot plugin loading.

    PluginManager loads Plugins, and adds their Hooks to easy-access dicts/lists.

    Each Plugin represents a file, and loads hooks onto itself using find_hooks.

    Plugins are the lowest level of abstraction in this class. There are four different plugin types:
    - CommandPlugin is for bot commands
    - RawPlugin hooks onto irc_raw irc lines
    - RegexPlugin loads a regex parameter, and executes on irc lines which match the regex
    - SievePlugin is a catch-all sieve, which all other plugins go through before being executed.
    """

    def __init__(self, bot: CloudBot) -> None:
        """
        Creates a new PluginManager. You generally only need to do this from inside cloudbot.bot.CloudBot
        """
        self.bot = bot

        self.plugins: dict[str, Plugin] = {}
        self._plugin_name_map: MutableMapping[str, Plugin] = (
            WeakValueDictionary()
        )
        self.commands: dict[str, CommandHook] = {}
        self.raw_triggers: dict[str, list[RawHook]] = defaultdict(list)
        self.catch_all_triggers: list[RawHook] = []
        self.event_type_hooks: dict[EventType, list[EventHook]] = defaultdict(
            list
        )
        self.regex_hooks: list[tuple[Pattern[str], RegexHook]] = []
        self.sieves: list[SieveHook] = []
        self.cap_hooks: CapHookDict = {
            "on_available": defaultdict(list),
            "on_ack": defaultdict(list),
        }
        self.connect_hooks: list[OnConnectHook] = []
        self.out_sieves: list[IrcOutHook] = []
        self.hook_hooks = HookHookDict({"post": []})
        self.perm_hooks: dict[str, list[PermHook]] = defaultdict(list)
        self.config_hooks: list[ConfigHook] = []
        self._plugin_dir = bot.plugin_dir
        self._plugin_packages = list(_get_packages(bot.plugin_dir))
        self._dependency_map: DependencyMap = DependencyMap()
        self.seen_tables: list[Table] = []

    def _add_plugin(self, plugin: Plugin) -> None:
        self.plugins[plugin.file_path] = plugin
        self._plugin_name_map[plugin.title] = plugin

        dep_map = self._dependency_map.copy()
        for name in plugin.deps:
            dep_map.add_dep(plugin.title, name)

        dep_map.validate_no_circular_deps(plugin.title)
        self._dependency_map.update(dep_map)

    def _rem_plugin(self, plugin: Plugin) -> None:
        del self.plugins[plugin.file_path]
        del self._plugin_name_map[plugin.title]
        self._dependency_map.rem_dep(plugin.title)

    def find_plugin(self, title: str) -> Plugin | None:
        """
        Finds a loaded plugin and returns its Plugin object
        :param title: the title of the plugin to find
        :return: The Plugin object if it exists, otherwise None
        """
        return self._plugin_name_map.get(title)

    def file_path_to_import(self, file_path: StrPath) -> str:
        """
        Convert a path to a python file to the import path

        :param file_path: Path to the file
        :return: The import path for the module
        """
        path = Path(file_path)
        file_path = safe_resolve(path)
        # Resolve the path relative to the current directory
        plugin_path = file_path.relative_to(self.bot.base_dir)
        return ".".join(plugin_path.parts).rsplit(".", 1)[0]

    def get_plugin(self, path: StrPath) -> Plugin | None:
        """
        Find a loaded plugin from its filename

        :param path: The plugin's filepath
        :return: A Plugin object or None
        """
        path_obj = Path(path)

        return self.plugins.get(str(safe_resolve(path_obj)))

    def can_load(self, plugin_title: str, noisy: bool = True) -> bool:
        pl = self.bot.settings.plugin_loading
        if not pl:
            return True

        if pl.use_whitelist:
            if plugin_title not in pl.whitelist:
                if noisy:
                    logger.info(
                        'Not loading plugin module "%s": '
                        "plugin not whitelisted",
                        plugin_title,
                    )

                return False

            return True

        if plugin_title in pl.blacklist:
            if noisy:
                logger.info(
                    'Not loading plugin module "%s": plugin blacklisted',
                    plugin_title,
                )

            return False

        return True

    def _set_plugin_dir(self, plugin_dir: Path) -> None:
        self._plugin_dir = plugin_dir
        self._plugin_packages = list(_get_packages(plugin_dir))

    def get_plugin_tables(
        self, plugin_dir: Path, *, reload: bool = False
    ) -> None:
        """Load all plugins but don't execute any hooks

        Used by alembic/env.py
        """
        self._set_plugin_dir(plugin_dir)

        for path in plugin_dir.rglob("[!_]*.py"):
            self._load_mod(
                self.file_path_to_import(path.resolve()),
                reload=reload,
                # Don't set the loaded attribute since we are only partially loading
                mark_loaded=False,
            )

    async def load_all(self, plugin_dir: StrPath) -> None:
        """
        Load a plugin from each *.py file in the given directory.

        Won't load any plugins listed in "disabled_plugins".
        """
        plugin_dir = Path(plugin_dir)
        self._set_plugin_dir(plugin_dir)
        # Load all .py files in the plugins directory and any subdirectory
        # But ignore files starting with _
        path_list = plugin_dir.rglob("[!_]*.py")
        # Load plugins asynchronously :O
        await asyncio.gather(*[self.load_plugin(path) for path in path_list])

    def get_plugin_packages(self) -> list[str]:
        return self._plugin_packages

    async def unload_all(self) -> None:
        await asyncio.gather(
            *[self.unload_plugin(path) for path in self.plugins]
        )

    def _load_mod(
        self, name: str, *, reload: bool = True, mark_loaded: bool = True
    ) -> tuple[ModuleType, list[str]]:
        with (
            _import_lock,
            ImportTracker(
                name=name,
                reload=reload,
                mark_loaded=mark_loaded,
                plugin_manager=self,
            ) as import_tracker,
        ):
            plugin_module = importlib.import_module(name)
            # if this plugin was loaded before, reload it
            if hasattr(plugin_module, LOADED_ATTR) and reload:
                plugin_module = importlib.reload(plugin_module)
                # pyrefly: ignore[missing-attribute]
                plugin_module.__deps__ = []

        try:
            deps: list[str] = plugin_module.__deps__
        except AttributeError:
            deps = []
            # pyrefly: ignore[missing-attribute]
            plugin_module.__deps__ = deps

        for dep in import_tracker.get_imported_modules():
            if dep not in deps:
                deps.append(dep)

        if mark_loaded:
            setattr(plugin_module, LOADED_ATTR, True)

        return plugin_module, deps

    async def load_plugin(self, path: StrPath) -> PluginLoadReturn:
        """
        Loads a plugin from the given path and plugin object,
        then registers all hooks from that plugin.
        """

        path = Path(path)
        file_path = safe_resolve(path)
        file_name = file_path.name
        # Resolve the path relative to the current directory
        plugin_path = file_path.relative_to(self.bot.base_dir)
        title = ".".join(plugin_path.parts[1:]).rsplit(".", 1)[0]

        if not self.can_load(title):
            return PluginLoadReturn.NOT_LOADED

        # make sure to unload the previously loaded plugin from this path, if it was loaded.
        if self.get_plugin(file_path):
            return await self.reload_plugin(file_path)

        plugin_pkg = next(iter(self.get_plugin_packages()), "plugins")
        module_name = f"{plugin_pkg}.{title}"
        try:
            plugin_module, plugin_deps = await self.bot.loop.run_in_executor(
                None, self._load_mod, module_name
            )
        except Exception:
            logger.exception("Error loading %s:", title)
            return PluginLoadReturn.ERROR

        # create the plugin
        plugin = Plugin(
            str(file_path),
            file_name,
            title,
            plugin_module,
            [dep.removeprefix(f"{plugin_pkg}.") for dep in plugin_deps],
        )

        # proceed to register hooks

        # create database tables
        try:
            await plugin.create_tables(self.bot)
        except Exception:
            plugin.unregister_tables(self.bot)
            logger.exception("Error loading %s:", title)
            return PluginLoadReturn.ERROR

        # run on_start hooks
        for on_start_hook in plugin.hooks.get(OnStartHook):
            success = await self.launch(
                on_start_hook, Event(bot=self.bot, hook=on_start_hook)
            )
            if not success:
                logger.warning(
                    "Not registering hooks from plugin %s: on_start hook errored",
                    plugin.title,
                )

                # unregister databases
                plugin.unregister_tables(self.bot)
                return PluginLoadReturn.ERROR

        self._add_plugin(plugin)

        for on_cap_available_hook in plugin.hooks.get(OnCapAvailableHook):
            for cap in on_cap_available_hook.caps:
                self.cap_hooks["on_available"][cap.casefold()].append(
                    on_cap_available_hook
                )

            self._log_hook(on_cap_available_hook)

        for on_cap_ack_hook in plugin.hooks.get(OnCapAckHook):
            for cap in on_cap_ack_hook.caps:
                self.cap_hooks["on_ack"][cap.casefold()].append(on_cap_ack_hook)

            self._log_hook(on_cap_ack_hook)

        for periodic_hook in plugin.hooks.get(PeriodicHook):
            task = asyncio.ensure_future(self._start_periodic(periodic_hook))
            plugin.tasks.append(task)
            self._log_hook(periodic_hook)

        # register commands
        for command_hook in plugin.hooks.get(CommandHook):
            for alias in command_hook.aliases:
                if alias in self.commands:
                    logger.warning(
                        "Plugin %s attempted to register command %s which was "
                        "already registered by %s. Ignoring new assignment.",
                        plugin.title,
                        alias,
                        self.commands[alias].plugin.title,
                    )
                else:
                    self.commands[alias] = command_hook

            self._log_hook(command_hook)

        # register raw hooks
        for raw_hook in plugin.hooks.get(RawHook):
            if raw_hook.is_catch_all():
                self.catch_all_triggers.append(raw_hook)
            else:
                for trigger in raw_hook.triggers:
                    if trigger in self.raw_triggers:
                        self.raw_triggers[trigger].append(raw_hook)
                    else:
                        self.raw_triggers[trigger] = [raw_hook]

            self._log_hook(raw_hook)

        # register events
        for event_hook in plugin.hooks.get(EventHook):
            for event_type in event_hook.types:
                if event_type in self.event_type_hooks:
                    self.event_type_hooks[event_type].append(event_hook)
                else:
                    self.event_type_hooks[event_type] = [event_hook]

            self._log_hook(event_hook)

        # register regexps
        for regex_hook in plugin.hooks.get(RegexHook):
            for regex_match in regex_hook.regexes:
                self.regex_hooks.append((regex_match, regex_hook))

            self._log_hook(regex_hook)

        # register sieves
        for sieve_hook in plugin.hooks.get(SieveHook):
            self.sieves.append(sieve_hook)
            self._log_hook(sieve_hook)

        # register connect hooks
        for connect_hook in plugin.hooks.get(OnConnectHook):
            self.connect_hooks.append(connect_hook)
            self._log_hook(connect_hook)

        for out_hook in plugin.hooks.get(IrcOutHook):
            self.out_sieves.append(out_hook)
            self._log_hook(out_hook)

        for post_hook in plugin.hooks.get(PostHookHook):
            self.hook_hooks["post"].append(post_hook)
            self._log_hook(post_hook)

        for config_hook in plugin.hooks.get(ConfigHook):
            self.config_hooks.append(config_hook)
            self._log_hook(config_hook)

        for perm_hook in plugin.hooks.get(PermHook):
            for perm in perm_hook.perms:
                self.perm_hooks[perm].append(perm_hook)

            self._log_hook(perm_hook)

        # Sort hooks
        self._sort_hooks()

        # we don't need this anymore
        plugin.hooks.get(OnStartHook).clear()
        return PluginLoadReturn.OK

    def _sort_hooks(self) -> None:
        def _sort_list(hooks: list[_HookT]) -> None:
            hooks.sort(key=attrgetter("priority"))

        def _sort_dict(hooks: Mapping[Any, list[_HookT]]) -> None:
            for items in hooks.values():
                _sort_list(items)

        _sort_dict(self.raw_triggers)
        _sort_list(self.catch_all_triggers)
        _sort_dict(self.event_type_hooks)
        self.regex_hooks.sort(key=lambda x: x[1].priority)
        _sort_list(self.sieves)
        _sort_dict(self.cap_hooks["on_available"])
        _sort_dict(self.cap_hooks["on_ack"])
        _sort_list(self.connect_hooks)
        _sort_list(self.out_sieves)
        _sort_list(self.hook_hooks["post"])
        _sort_dict(self.perm_hooks)
        _sort_list(self.config_hooks)

    async def reload_plugin(self, path: StrPath) -> PluginLoadReturn:
        plugin = self.get_plugin(path)
        if plugin is None:
            return PluginLoadReturn.NOT_LOADED

        deps: list[tuple[str, str]] = []
        for dep in self._dependency_map.get_plugins(plugin.title):
            dep_plugin = self.find_plugin(dep)
            if dep_plugin is None:
                raise ValueError(f"Can't unload dependent plugins: {dep}")

            deps.append((dep, dep_plugin.file_path))

        deps.append((plugin.title, plugin.file_path))

        del plugin
        stack: list[tuple[str, str]] = []
        errored = False
        try:
            for name, plugin_path in deps:
                if await self.unload_plugin(plugin_path):
                    stack.append((name, plugin_path))
        finally:
            for name, plugin_path in reversed(stack):
                res = await self.load_plugin(plugin_path)
                if res is PluginLoadReturn.ERROR:
                    errored = True
                elif res not in (
                    PluginLoadReturn.OK,
                    PluginLoadReturn.NOT_LOADED,
                ):
                    assert_never(res)

        if errored:
            return PluginLoadReturn.ERROR

        return PluginLoadReturn.OK

    async def unload_plugin(self, path: StrPath) -> bool:
        """
        Unloads the plugin from the given path, unregistering all hooks from the plugin.

        Returns True if the plugin was unloaded, False if the plugin wasn't loaded in the first place.
        """
        path = Path(path)
        file_path = safe_resolve(path)

        # make sure this plugin is actually loaded
        plugin = self.get_plugin(file_path)
        if not plugin:
            return False

        for on_cap_available_hook in plugin.hooks.get(OnCapAvailableHook):
            available_hooks = self.cap_hooks["on_available"]
            for cap in on_cap_available_hook.caps:
                cap_cf = cap.casefold()
                available_hooks[cap_cf].remove(on_cap_available_hook)
                if not available_hooks[cap_cf]:
                    del available_hooks[cap_cf]

        for on_cap_ack in plugin.hooks.get(OnCapAckHook):
            ack_hooks = self.cap_hooks["on_ack"]
            for cap in on_cap_ack.caps:
                cap_cf = cap.casefold()
                ack_hooks[cap_cf].remove(on_cap_ack)
                if not ack_hooks[cap_cf]:
                    del ack_hooks[cap_cf]

        # unregister commands
        for command_hook in plugin.hooks.get(CommandHook):
            for alias in command_hook.aliases:
                if (
                    alias in self.commands
                    and self.commands[alias] == command_hook
                ):
                    # we need to make sure that there wasn't a conflict, so we don't delete another plugin's command
                    del self.commands[alias]

        # unregister raw hooks
        for raw_hook in plugin.hooks.get(RawHook):
            if raw_hook.is_catch_all():
                self.catch_all_triggers.remove(raw_hook)
            else:
                for trigger in raw_hook.triggers:
                    # this can't be not true
                    assert trigger in self.raw_triggers
                    self.raw_triggers[trigger].remove(raw_hook)
                    # if that was the last hook for this trigger
                    if not self.raw_triggers[trigger]:
                        del self.raw_triggers[trigger]

        # unregister events
        for event_hook in plugin.hooks.get(EventHook):
            for event_type in event_hook.types:
                # this can't be not true
                assert event_type in self.event_type_hooks
                self.event_type_hooks[event_type].remove(event_hook)
                # if that was the last hook for this event type
                if not self.event_type_hooks[event_type]:
                    del self.event_type_hooks[event_type]

        # unregister regexps
        for regex_hook in plugin.hooks.get(RegexHook):
            for regex_match in regex_hook.regexes:
                self.regex_hooks.remove((regex_match, regex_hook))

        # unregister sieves
        for sieve_hook in plugin.hooks.get(SieveHook):
            self.sieves.remove(sieve_hook)

        # unregister connect hooks
        for connect_hook in plugin.hooks.get(OnConnectHook):
            self.connect_hooks.remove(connect_hook)

        for out_hook in plugin.hooks.get(IrcOutHook):
            self.out_sieves.remove(out_hook)

        for post_hook in plugin.hooks.get(PostHookHook):
            self.hook_hooks["post"].remove(post_hook)

        for config_hook in plugin.hooks.get(ConfigHook):
            self.config_hooks.remove(config_hook)

        for perm_hook in plugin.hooks.get(PermHook):
            for perm in perm_hook.perms:
                self.perm_hooks[perm].remove(perm_hook)

        # Run on_stop hooks
        for on_stop_hook in plugin.hooks.get(OnStopHook):
            event = Event(bot=self.bot, hook=on_stop_hook)
            await self.launch(on_stop_hook, event)

        # unregister databases
        plugin.unregister_tables(self.bot)

        task_count = len(plugin.tasks)
        if task_count > 0:
            logger.debug("Cancelling running tasks in %s", plugin.title)
            for task in plugin.tasks:
                task.cancel()

            logger.info("Cancelled %d tasks from %s", task_count, plugin.title)

        # remove last reference to plugin
        self._rem_plugin(plugin)

        if self.bot.settings.logging.show_plugin_loading:
            logger.info("Unloaded all plugins from %s", plugin.title)

        return True

    def _log_hook(self, hook: Hook[Any, Any]) -> None:
        """
        Logs registering a given hook
        """
        if self.bot.settings.logging.show_plugin_loading:
            logger.info("Loaded %s", hook)
            logger.debug("Loaded %r", hook)

    def _execute_hook_threaded(
        self, func: Callable[_P, _T], event: Event
    ) -> _T:
        """ """
        event.prepare_threaded()

        try:
            return call_with_args(func, event)
        finally:
            event.close_threaded()

    async def _execute_hook_sync(
        self, func: AsyncCallable[_P, _T], event: Event
    ) -> _T:
        """ """
        await event.prepare()

        try:
            return await call_with_args(func, event)
        finally:
            await event.close()

    async def internal_launch(
        self, hook: Hook[Any, _T], event: Event
    ) -> tuple[Literal[False], OptExcInfo] | tuple[Literal[True], _T]:
        """
        Launches a hook with the data from [event]
        :param hook: The hook to launch
        :param event: The event providing data for the hook
        :return: a tuple of (ok, result) where ok is a boolean that determines if the hook ran without error and result
            is the result from the hook
        """
        func = hook.function
        if inspect.iscoroutinefunction(func):
            coro = self._execute_hook_sync(func, event)
        else:
            coro = self.bot.loop.run_in_executor(
                None, self._execute_hook_threaded, func, event
            )

        task = asyncio.ensure_future(coro)
        with with_task(hook.plugin, task):
            try:
                return True, _validate_hook_return(await task)
            except Exception:
                logger.exception("Error in hook %s", hook.description)
                return False, sys.exc_info()

    async def _execute_hook(self, hook: Hook[Any, Any], event: Event) -> bool:
        """
        Runs the specific hook with the given bot and event.

        Returns False if the hook errored, True otherwise.
        """
        ok, out = await self.internal_launch(hook, event)
        result, error = None, None
        if ok is True:
            result = out
        else:
            error = out

        for post_hook in self.hook_hooks["post"]:
            success, res = await self.internal_launch(
                post_hook,
                PostHookEvent(
                    hook=post_hook,
                    launched_hook=hook,
                    launched_event=event,
                    base_event=Event(
                        bot=event.bot, conn=event.conn, hook=post_hook
                    ),
                    result=result,
                    error=error,
                ),
            )
            if success and res is False:
                break

        return ok

    async def _sieve(
        self, sieve: SieveHook, event: Event, hook: Hook[Any, Any]
    ) -> Event | None:
        func = sieve.function
        if inspect.iscoroutinefunction(func):
            coro = func(self.bot, event, hook)
        else:
            coro = self.bot.loop.run_in_executor(
                None, func, self.bot, event, hook
            )

        result, error = None, None
        task = asyncio.ensure_future(coro)
        with with_task(sieve.plugin, task):
            try:
                result = _validate_hook_return(await task)
            except Exception:
                logger.exception(
                    "Error running sieve %s on %s:",
                    sieve.description,
                    hook.description,
                )
                error = sys.exc_info()

        for post_hook in self.hook_hooks["post"]:
            success, res = await self.internal_launch(
                post_hook,
                PostHookEvent(
                    hook=post_hook,
                    launched_hook=sieve,
                    launched_event=event,
                    base_event=Event(
                        bot=event.bot, conn=event.conn, hook=post_hook
                    ),
                    result=result,
                    error=error,
                ),
            )
            if success and res is False:
                break

        return result

    async def _start_periodic(self, hook: PeriodicHook) -> None:
        interval = hook.interval
        initial_interval = hook.initial_interval
        await asyncio.sleep(initial_interval)

        while True:
            event = Event(bot=self.bot, hook=hook)
            await self.launch(hook, event)
            await asyncio.sleep(interval)

    async def _launch(self, hook: Hook[Any, Any], event: Event) -> bool:
        # we don't need sieves on on_start hooks.
        if hook.do_sieve and hook.type not in (
            HookType.ON_START,
            HookType.ON_STOP,
            HookType.PERIODIC,
        ):
            for sieve in self.bot.plugin_manager.sieves:
                new_event = await self._sieve(sieve, event, hook)
                if new_event is None:
                    return False

                event = new_event

        return await self._execute_hook(hook, event)

    async def launch(self, hook: Hook[Any, Any], event: Event) -> bool:
        """
        Dispatch a given event to a given hook using a given bot object.

        Returns False if the hook didn't run successfully, and True if it ran successfully.
        """

        if hook.lock:
            async with hook.lock:
                return await self._launch(hook, event)

        return await self._launch(hook, event)


def _create_table(table: Table, bot: AbstractBot) -> None:
    create_table(table, bot.db_engine, checkfirst=True)


@contextmanager
def with_task(plugin: Plugin, task: Task[Any]) -> Generator[None]:
    plugin.tasks.append(task)
    try:
        yield
    finally:
        plugin.tasks.remove(task)


class DuplicatePluginTableError(Exception):
    pass


class Plugin:
    """
    Each Plugin represents a plugin file, and contains loaded hooks.
    """

    def __init__(
        self,
        filepath: str,
        filename: str,
        title: str,
        code: ModuleType,
        deps: list[str] | None = None,
    ) -> None:
        """ """
        self.tasks: list[Task[Any]] = []
        self.file_path = filepath
        self.file_name = filename
        self.title = title
        # Keep a reference to this in case another plugin needs to access it
        self.code = code

        self.deps: list[str] = deps or []
        self.hooks: PluginHooks = find_hooks(self, code)
        self._tables: list[Table] = []
        self._tables_loaded: bool = False

    @property
    def tables(self) -> list[Table]:
        if not self._tables_loaded:
            raise ValueError("Plugin tables not loaded")

        return self._tables

    async def create_tables(self, bot: AbstractBot) -> None:
        """
        Creates all sqlalchemy Tables that are registered in this plugin
        """
        tables = find_tables(self.code)
        duplicates: list[Table] = []
        if tables:
            # if there are any tables

            logger.info("Registering tables for %s", self.title)
            seen_tables = bot.plugin_manager.seen_tables
            for table in tables:
                if table in seen_tables:
                    duplicates.append(table)
                    continue

                self._tables.append(table)
                seen_tables.append(table)
                await bot.loop.run_in_executor(None, _create_table, table, bot)

        self._tables_loaded = True

        if duplicates:
            raise DuplicatePluginTableError(
                f"Duplicate Table object(s): {[table.name for table in duplicates]}"
            )

    def unregister_tables(self, bot: AbstractBot) -> None:
        """
        Unregisters all sqlalchemy Tables registered to the global metadata by this plugin
        """
        if self._tables:
            # if there are any tables
            logger.info("Unregistering tables for %s", self.title)

            for table in self._tables:
                database.metadata.remove(table)
                bot.plugin_manager.seen_tables.remove(table)
