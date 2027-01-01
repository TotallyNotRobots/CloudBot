from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from typing_extensions import override
from watchdog.events import (
    DirCreatedEvent,
    DirDeletedEvent,
    DirModifiedEvent,
    DirMovedEvent,
    FileCreatedEvent,
    FileDeletedEvent,
    FileModifiedEvent,
    FileMovedEvent,
    IgnorePolicy,
    PatternMatchingEventHandler,
)

if TYPE_CHECKING:
    from watchdog.observers.api import BaseObserver, ObservedWatch

    from cloudbot.bot import AbstractBot
    from cloudbot.typedefs import StrPath

logger = logging.getLogger(__name__)


class Reloader:
    def __init__(
        self,
        bot: AbstractBot,
        handler: type[ReloadHandler],
        pattern: str,
        recursive: bool = False,
    ) -> None:
        self.bot: AbstractBot = bot
        self.recursive: bool = recursive
        self.event_handler: ReloadHandler = handler(self, patterns=[pattern])
        self.watch: ObservedWatch | None = None

    def start(self, path: str = ".") -> None:
        self.watch = self.observer.schedule(
            self.event_handler, path=path, recursive=self.recursive
        )

    def stop(self) -> None:
        if self.watch:
            self.observer.unschedule(self.watch)
            self.watch = None

    def reload(self, path: str | bytes) -> None:
        pass

    def unload(self, path: str | bytes) -> None:
        pass

    @property
    def observer(self) -> BaseObserver:
        return self.bot.observer


class PluginReloader(Reloader):
    def __init__(self, bot: AbstractBot) -> None:
        super().__init__(bot, PluginEventHandler, "**/[!_]*.py", recursive=True)
        self.reloading: set[StrPath] = set()

    @override
    def reload(self, path: str | bytes) -> None:
        """
        Loads or reloads a module, given its file path. Thread safe.
        """
        if isinstance(path, bytes):
            path = path.decode()

        path_obj = Path(path).resolve()
        if path_obj.exists():
            asyncio.run_coroutine_threadsafe(
                self._reload(path_obj), self.bot.loop
            ).result()

    @override
    def unload(self, path: str | bytes) -> None:
        """
        Unloads a module, given its file path. Thread safe.
        """
        if isinstance(path, bytes):
            path = path.decode()

        path_obj = Path(path).resolve()
        asyncio.run_coroutine_threadsafe(
            self._unload(path_obj), self.bot.loop
        ).result()

    async def _reload(self, path: StrPath) -> None:
        if path in self.reloading:
            # we already have a coroutine reloading
            return

        self.reloading.add(path)
        # we don't want to reload more than once every 200 milliseconds, so wait that long to make sure there
        # are no other file changes in that time.
        await asyncio.sleep(0.2)
        self.reloading.remove(path)
        await self.bot.plugin_manager.load_plugin(path)

    async def _unload(self, path: StrPath) -> None:
        await self.bot.plugin_manager.unload_plugin(path)


class ConfigReloader(Reloader):
    def __init__(self, bot: AbstractBot) -> None:
        super().__init__(
            bot, ConfigEventHandler, f"*{bot.config_manager.filename}"
        )

    @override
    def reload(self, path: str | bytes) -> None:
        if self.bot.running:
            logger.info("Config changed, triggering reload.")
            # An exception here would kill the observer thread, and the bot
            # would miss any later changes which fix the config
            try:
                asyncio.run_coroutine_threadsafe(
                    self.bot.reload_config(), self.bot.loop
                ).result()
            except FileNotFoundError:
                logger.warning(
                    "Config file not found, keeping the current config until it is restored."
                )
            except Exception:
                logger.exception("Error reloading config.")


class ReloadHandler(PatternMatchingEventHandler):
    def __init__(
        self,
        loader: Reloader,
        *,
        patterns: list[str] | None = None,
        ignore_patterns: list[str] | None = None,
        ignore_directories: bool = False,
        case_sensitive: bool = False,
        ignore_policy: Literal["all", "any"] | IgnorePolicy = IgnorePolicy.ANY,
    ) -> None:
        super().__init__(
            patterns=patterns,
            ignore_patterns=ignore_patterns,
            ignore_directories=ignore_directories,
            case_sensitive=case_sensitive,
            ignore_policy=ignore_policy,
        )
        self.loader: Reloader = loader

    @property
    def bot(self) -> AbstractBot:
        return self.loader.bot


class PluginEventHandler(ReloadHandler):
    @override
    def on_created(self, event: DirCreatedEvent | FileCreatedEvent) -> None:
        self.loader.reload(event.src_path)

    @override
    def on_deleted(self, event: DirDeletedEvent | FileDeletedEvent) -> None:
        self.loader.unload(event.src_path)

    @override
    def on_modified(self, event: DirModifiedEvent | FileModifiedEvent) -> None:
        self.loader.reload(event.src_path)

    @override
    def on_moved(self, event: DirMovedEvent | FileMovedEvent) -> None:
        self.loader.unload(event.src_path)
        # only load if it's moved to a .py file
        end = ".py" if isinstance(event.dest_path, str) else b".py"
        if event.dest_path.endswith(end):
            self.loader.reload(event.dest_path)


class ConfigEventHandler(ReloadHandler):
    @override
    def on_created(self, event: DirCreatedEvent | FileCreatedEvent) -> None:
        self.loader.reload(event.src_path)

    @override
    def on_deleted(self, event: DirDeletedEvent | FileDeletedEvent) -> None:
        self.loader.reload(event.src_path)

    @override
    def on_modified(self, event: DirModifiedEvent | FileModifiedEvent) -> None:
        self.loader.reload(event.src_path)

    @override
    def on_moved(self, event: DirMovedEvent | FileMovedEvent) -> None:
        self.loader.reload(event.dest_path)
