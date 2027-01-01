from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, call, patch

import anyio
import pytest
from watchdog.events import (
    FileCreatedEvent,
    FileDeletedEvent,
    FileModifiedEvent,
    FileMovedEvent,
)

from cloudbot.bot import CloudBot
from cloudbot.config import Config
from cloudbot.reloader import ConfigReloader, PluginReloader

if TYPE_CHECKING:
    from collections.abc import Generator

    from watchdog.events import FileSystemEvent

    from tests.util.mock_bot import CloudBotLogCaptureFixture, MockBot


class TestConfigReload:
    async def test_reload(self, mock_bot: MockBot, tmp_path: Path) -> None:
        config_file = tmp_path / "config.json"
        config_file.touch()
        reloader = ConfigReloader(mock_bot)
        mock_bot.running = True
        with patch.object(
            mock_bot, "reload_config", create=True, new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.reload, str(config_file)
            )

            assert mocked.mock_calls == [call()]

    async def test_reload_not_running(
        self, mock_bot: MockBot, tmp_path: Path
    ) -> None:
        config_file = tmp_path / "config.json"
        config_file.touch()
        reloader = ConfigReloader(mock_bot)
        mock_bot.running = False
        with patch.object(
            mock_bot, "reload_config", create=True, new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.reload, str(config_file)
            )

            assert mocked.mock_calls == []


class TestConfigFileReplaced:
    """Run file events through to a real config, like the observer thread does"""

    @pytest.fixture
    def config_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> anyio.Path:
        # The bot watches the working directory, so events have relative paths
        monkeypatch.chdir(tmp_path)
        config_file = tmp_path / "config.json"
        config_file.write_text('{"repo_link": "old"}')
        return anyio.Path(config_file)

    @pytest.fixture
    def reloader(
        self, mock_bot: MockBot, config_file: anyio.Path
    ) -> Generator[ConfigReloader]:
        async def reload_config() -> None:
            await CloudBot.reload_config(mock_bot.as_cloudbot())

        with (
            patch.object(
                mock_bot, "_config", Config(filename=config_file.name)
            ),
            patch.object(mock_bot, "reload_config", reload_config),
        ):
            yield ConfigReloader(mock_bot)

    @staticmethod
    async def dispatch(
        reloader: ConfigReloader, event: FileSystemEvent
    ) -> None:
        await reloader.bot.run_in_worker_thread(
            reloader.event_handler.dispatch, event
        )

    async def test_delete_and_restore(
        self,
        mock_bot: MockBot,
        reloader: ConfigReloader,
        config_file: anyio.Path,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:
        await config_file.unlink()
        await self.dispatch(reloader, FileDeletedEvent(config_file.name))
        assert mock_bot.settings.repo_link == "old"
        assert (
            "Config file not found, keeping the current config until it is restored."
            in caplog_bot.messages
        )

        await config_file.write_text('{"repo_link": "new"}')
        await self.dispatch(reloader, FileCreatedEvent(config_file.name))
        assert mock_bot.settings.repo_link == "new"

    async def test_restored_before_contents_written(
        self,
        mock_bot: MockBot,
        reloader: ConfigReloader,
        config_file: anyio.Path,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:
        await config_file.write_text("")
        await self.dispatch(reloader, FileCreatedEvent(config_file.name))
        assert mock_bot.settings.repo_link == "old"
        assert "Error reloading config." in caplog_bot.messages

        await config_file.write_text('{"repo_link": "new"}')
        await self.dispatch(reloader, FileModifiedEvent(config_file.name))
        assert mock_bot.settings.repo_link == "new"

    async def test_moved_away_and_back(
        self,
        mock_bot: MockBot,
        reloader: ConfigReloader,
        config_file: anyio.Path,
    ) -> None:
        backup = config_file.with_name("config.json.bak")
        await config_file.rename(backup)
        await self.dispatch(
            reloader, FileMovedEvent(config_file.name, backup.name)
        )
        assert mock_bot.settings.repo_link == "old"

        await backup.write_text('{"repo_link": "new"}')
        await backup.rename(config_file)
        await self.dispatch(
            reloader, FileMovedEvent(backup.name, config_file.name)
        )
        assert mock_bot.settings.repo_link == "new"

    async def test_missing_keeps_connections(
        self,
        mock_bot: MockBot,
        reloader: ConfigReloader,
        config_file: anyio.Path,
    ) -> None:
        await config_file.unlink()
        with patch.object(mock_bot, "create_connections") as create:
            await self.dispatch(reloader, FileDeletedEvent(config_file.name))

        assert create.mock_calls == []


class TestPluginReload:
    async def test_reload(self, mock_bot: MockBot, tmp_path: Path) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        plugin_file.touch()
        reloader = PluginReloader(mock_bot)
        with patch.object(
            reloader, "_reload", new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.reload, str(plugin_file)
            )

            assert mocked.mock_calls == [call(Path(str(plugin_file)))]

    async def test_reload_no_path(
        self, mock_bot: MockBot, tmp_path: Path
    ) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        reloader = PluginReloader(mock_bot)
        with patch.object(
            reloader, "_reload", new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.reload, str(plugin_file)
            )

            assert mocked.mock_calls == []

    async def test_unload(self, mock_bot: MockBot, tmp_path: Path) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        plugin_file.touch()
        reloader = PluginReloader(mock_bot)
        with patch.object(
            reloader, "_unload", new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.unload, str(plugin_file)
            )

            assert mocked.mock_calls == [call(Path(str(plugin_file)))]
