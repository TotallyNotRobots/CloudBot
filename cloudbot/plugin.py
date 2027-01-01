from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import sys
from asyncio import Task
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum, auto
from operator import attrgetter
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from weakref import WeakValueDictionary

import anyio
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
    )
    from re import Pattern
    from types import ModuleType

    from cloudbot.bot import AbstractBot
    from cloudbot.typedefs import AsyncCallable, ExcInfo, OptExcInfo, StrPath

logger = logging.getLogger("cloudbot")

_HookT = TypeVar("_HookT", bound=Hook[Any, Any])

_T = TypeVar("_T")
_P = ParamSpec("_P")


class LoadStatus(Enum):
    LOADED = auto()
    DISABLED = auto()
    FAILED = auto()


def _unregister_tables_and_mappers(
    tables: Iterable[Table], mappers: Iterable[Any]
) -> None:
    """Remove tables from global metadata and dispose their ORM mappers."""
    registry = getattr(database.Base, "registry", None)
    for mapper in mappers:
        if registry is not None and hasattr(registry, "_managers"):
            manager = mapper.class_manager
            registry._managers.pop(manager, None)
            registry._dispose_manager_and_mapper(manager)

    for table in tables:
        if (
            table.key in database.metadata.tables
            and database.metadata.tables[table.key] is table
        ):
            database.metadata.remove(table)


def _get_registered_mappers() -> set[Any]:
    registry = getattr(database.Base, "registry", None)
    if registry is None:
        return set()

    return set(registry.mappers)


def _get_exc_info() -> ExcInfo | None:
    exc_info = sys.exc_info()
    if exc_info[0] is None:
        return None

    return exc_info


@dataclass(frozen=True, kw_only=True)
class LoadResult:
    status: LoadStatus
    # The error from importing the plugin. Errors from on_start hooks are only
    # logged, so this isn't set for those
    exc_info: ExcInfo | None = None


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
        func_hooks = Hooks.pop_from_func(func)  # pyrefly: ignore[explicit-any-use]
        if func_hooks is None:
            continue

        for _, func_hook in func_hooks.items():  # noqa: PERF102 # This isn't a dict, it doesn't have .values()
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
            tables.append(cast("Table", obj.__table__))

    return tables


def safe_resolve(path: StrPath) -> Path:
    """Resolve the parts of a path that exist, allowing a non-existent path
    to be resolved to allow resolution of its parents

    :param path_obj: The `Path` object to resolve
    :return: The safely resolved `Path`
    """
    path_obj = Path(path)
    unresolved: list[str] = []
    while not path_obj.exists():
        unresolved.append(path_obj.name)
        path_obj = path_obj.parent

    path_obj = path_obj.resolve()

    for part in reversed(unresolved):
        path_obj /= part

    return path_obj


async def async_safe_resolve(path: StrPath) -> anyio.Path:
    """Resolve the parts of a path that exist, allowing a non-existent path
    to be resolved to allow resolution of its parents

    :param path_obj: The `Path` object to resolve
    :return: The safely resolved `Path`
    """
    path_obj = anyio.Path(path)
    unresolved: list[str] = []
    while not await path_obj.exists():
        unresolved.append(path_obj.name)
        path_obj = path_obj.parent

    path_obj = await path_obj.resolve()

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

    def __init__(self, bot: AbstractBot) -> None:
        """
        Creates a new PluginManager. You generally only need to do this from inside cloudbot.bot.CloudBot
        """
        self._create_tables_lock: anyio.Lock = anyio.Lock()
        self.bot: AbstractBot = bot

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
        self.hook_hooks: HookHookDict = HookHookDict({"post": []})
        self.perm_hooks: dict[str, list[PermHook]] = defaultdict(list)
        self.config_hooks: list[ConfigHook] = []

    def _add_plugin(self, plugin: Plugin) -> None:
        self.plugins[plugin.file_path] = plugin
        self._plugin_name_map[plugin.title] = plugin

    def _rem_plugin(self, plugin: Plugin) -> None:
        del self.plugins[plugin.file_path]
        del self._plugin_name_map[plugin.title]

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
        file_path = safe_resolve(file_path)
        # Resolve the path relative to the current directory
        plugin_path = file_path.relative_to(self.bot.base_dir)
        return ".".join(plugin_path.parts).rsplit(".", 1)[0]

    def get_plugin(self, path: StrPath) -> Plugin | None:
        """
        Find a loaded plugin from its filename

        :param path: The plugin's filepath
        :return: A Plugin object or None
        """
        return self.plugins.get(str(safe_resolve(path)))

    async def async_get_plugin(self, path: StrPath) -> Plugin | None:
        """
        Find a loaded plugin from its filename

        :param path: The plugin's filepath
        :return: A Plugin object or None
        """
        return self.plugins.get(str(await async_safe_resolve(path)))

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

    def get_plugin_tables(
        self, plugin_dir: Path, *, reload: bool = False
    ) -> None:
        """Load all plugins but don't execute any hooks

        Used by alembic/env.py
        """
        for path in plugin_dir.rglob("[!_]*.py"):
            self._load_mod(
                self.file_path_to_import(path.resolve()),
                reload=reload,
                # Don't set the loaded attribute since we are only partially loading
                mark_loaded=False,
            )

    async def load_all(
        self, plugin_dir: StrPath
    ) -> list[tuple[StrPath, LoadResult]]:
        """
        Load a plugin from each *.py file in the given directory.

        Won't load any plugins listed in "disabled_plugins".
        """
        plugin_dir = anyio.Path(plugin_dir)
        # Load all .py files in the plugins directory and any subdirectory
        # But ignore files starting with _
        path_list = plugin_dir.rglob("[!_]*.py")

        # Load plugins asynchronously :O
        paths = [path async for path in path_list]
        plugins = await asyncio.gather(
            *[self._prepare_plugin(path) for path in paths]
        )

        async def _start(
            path: StrPath, plugin: Plugin | LoadResult
        ) -> tuple[StrPath, LoadResult]:
            if isinstance(plugin, LoadResult):
                return path, plugin

            return path, await self._start_plugin(plugin)

        # All of the tables have to be created first, otherwise hooks which use
        # the database could time out waiting for it
        return await asyncio.gather(
            *[
                _start(path, plugin)
                for path, plugin in zip(paths, plugins, strict=True)
            ]
        )

    async def unload_all(self) -> None:
        await asyncio.gather(
            *[self.unload_plugin(path) for path in self.plugins]
        )

    def _load_mod(
        self, name: str, *, reload: bool = True, mark_loaded: bool = True
    ) -> ModuleType:
        plugin_module = importlib.import_module(name)
        # if this plugin was loaded before, reload it
        if hasattr(plugin_module, LOADED_ATTR) and reload:
            plugin_module = importlib.reload(plugin_module)

        if mark_loaded:
            setattr(plugin_module, LOADED_ATTR, True)

        return plugin_module

    async def load_plugin(self, path: StrPath) -> LoadResult:
        """
        Loads a plugin from the given path and plugin object,
        then registers all hooks from that plugin.
        """
        plugin = await self._prepare_plugin(path)
        if isinstance(plugin, LoadResult):
            return plugin

        return await self._start_plugin(plugin)

    async def _prepare_plugin(self, path: StrPath) -> Plugin | LoadResult:
        """
        Import a plugin and create its tables, without running any of its hooks

        Returns a LoadResult if the plugin wasn't loaded
        """

        file_path = await async_safe_resolve(path)
        file_name = file_path.name
        # Resolve the path relative to the current directory
        plugin_path = file_path.relative_to(self.bot.base_dir)
        title = ".".join(plugin_path.parts[1:]).rsplit(".", 1)[0]

        if not self.can_load(title):
            return LoadResult(status=LoadStatus.DISABLED)

        # make sure to unload the previously loaded plugin from this path, if it was loaded.
        if await self.async_get_plugin(file_path):
            await self.unload_plugin(file_path)

        module_name = f"plugins.{title}"
        existing_tables = set(database.metadata.tables.values())
        existing_mappers = _get_registered_mappers()
        try:
            plugin_module = self._load_mod(module_name)
        except Exception:
            new_tables = [
                table
                for table in list(database.metadata.tables.values())
                if table not in existing_tables
            ]
            new_mappers = [
                mapper
                for mapper in _get_registered_mappers()
                if mapper not in existing_mappers
            ]
            _unregister_tables_and_mappers(new_tables, new_mappers)
            logger.exception("Error loading %s:", title)
            return LoadResult(
                status=LoadStatus.FAILED, exc_info=_get_exc_info()
            )

        try:
            # create the plugin
            plugin = Plugin(str(file_path), file_name, title, plugin_module)

            # create database tables, one plugin at a time. SQLite only allows one
            # writer, and the others would time out if they have to wait too long
            async with self._create_tables_lock:
                await plugin.create_tables(self.bot)
        except BaseException:
            new_tables = [
                table
                for table in list(database.metadata.tables.values())
                if table not in existing_tables
            ]
            new_mappers = [
                mapper
                for mapper in _get_registered_mappers()
                if mapper not in existing_mappers
            ]
            _unregister_tables_and_mappers(new_tables, new_mappers)
            raise

        return plugin

    async def _start_plugin(self, plugin: Plugin) -> LoadResult:
        """
        Run the on_start hooks of a plugin, then register the rest of its hooks
        """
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
                return LoadResult(status=LoadStatus.FAILED)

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

        return LoadResult(status=LoadStatus.LOADED)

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

    async def unload_plugin(self, path: StrPath) -> bool:
        """
        Unloads the plugin from the given path, unregistering all hooks from the plugin.

        Returns True if the plugin was unloaded, False if the plugin wasn't loaded in the first place.
        """
        file_path = await async_safe_resolve(path)

        # make sure this plugin is actually loaded
        plugin = await self.async_get_plugin(file_path)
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
        with event.threaded_session():
            return call_with_args(func, event)

    async def _execute_hook_sync(
        self, func: AsyncCallable[_P, _T], event: Event
    ) -> _T:
        """ """
        async with event.async_session():
            return await call_with_args(func, event)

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

    async def _run_post_hooks(
        self,
        hook: Hook[Any, Any],
        event: Event,
        *,
        result: Any,
        error: OptExcInfo | None,
    ) -> None:
        """
        Runs the post hooks for a hook which has finished, until one of them returns False
        """
        # Plugins can be unloaded while this is running, which changes the list
        for post_hook in self.hook_hooks["post"].copy():
            if post_hook not in self.hook_hooks["post"]:
                continue

            try:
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
            except asyncio.CancelledError:
                current_task = asyncio.current_task()
                if current_task is not None and current_task.cancelling():
                    raise

                # Only the post hook was cancelled, as its plugin was unloaded.
                # That shouldn't stop the hook it was launched for.
                logger.debug(
                    "Post hook %s was cancelled", post_hook.description
                )
                continue

            if success and res is False:
                break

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

        await self._run_post_hooks(hook, event, result=result, error=error)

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

        await self._run_post_hooks(sieve, event, result=result, error=error)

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


class Plugin:
    """
    Each Plugin represents a plugin file, and contains loaded hooks.
    """

    def __init__(
        self, filepath: str, filename: str, title: str, code: ModuleType
    ) -> None:
        """ """
        self.tasks: list[Task[Any]] = []
        self.file_path: str = filepath
        self.file_name: str = filename
        self.title: str = title
        self.hooks: PluginHooks = find_hooks(self, code)
        # we need to find tables for each plugin so that they can be unloaded from the global metadata when the
        # plugin is reloaded
        self.tables: list[Table] = find_tables(code)
        # Keep a reference to this in case another plugin needs to access it
        self.code: ModuleType = code

    async def create_tables(self, bot: AbstractBot) -> None:
        """
        Creates all sqlalchemy Tables that are registered in this plugin
        """
        if self.tables:
            # if there are any tables

            logger.info("Registering tables for %s", self.title)

            for table in self.tables:
                await bot.loop.run_in_executor(None, _create_table, table, bot)

    def unregister_tables(self, bot: AbstractBot) -> None:  # pyrefly: ignore[unused-parameter]  # noqa: ARG002
        """
        Unregisters all sqlalchemy Tables registered to the global metadata by this plugin
        """
        if self.tables:
            # if there are any tables
            logger.info("Unregistering tables for %s", self.title)

            table_set = set(self.tables)
            mappers = [
                mapper
                for mapper in _get_registered_mappers()
                if mapper.local_table in table_set
            ]
            _unregister_tables_and_mappers(self.tables, mappers)
