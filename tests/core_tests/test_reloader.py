from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, call, patch

from cloudbot.reloader import ConfigReloader, PluginReloader

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBotFactory


class TestConfigReload:
    async def test_reload(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        config_file = tmp_path / "config.json"
        config_file.touch()
        mock_bot = mock_bot_factory()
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
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        config_file = tmp_path / "config.json"
        config_file.touch()
        mock_bot = mock_bot_factory()
        reloader = ConfigReloader(mock_bot)
        mock_bot.running = False
        with patch.object(
            mock_bot, "reload_config", create=True, new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.reload, str(config_file)
            )

            assert mocked.mock_calls == []


class TestPluginReload:
    async def test_reload(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        plugin_file.touch()
        mock_bot = mock_bot_factory()
        reloader = PluginReloader(mock_bot)
        with patch.object(
            reloader, "_reload", new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.reload, str(plugin_file)
            )

            assert mocked.mock_calls == [call(Path(str(plugin_file)))]

    async def test_reload_no_path(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        mock_bot = mock_bot_factory()
        reloader = PluginReloader(mock_bot)
        with patch.object(
            reloader, "_reload", new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.reload, str(plugin_file)
            )

            assert mocked.mock_calls == []

    async def test_unload(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        plugin_file.touch()
        mock_bot = mock_bot_factory()
        reloader = PluginReloader(mock_bot)
        with patch.object(
            reloader, "_unload", new_callable=AsyncMock
        ) as mocked:
            await mock_bot.loop.run_in_executor(
                None, reloader.unload, str(plugin_file)
            )

            assert mocked.mock_calls == [call(Path(str(plugin_file)))]
