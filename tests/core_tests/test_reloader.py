from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import call, patch

import pytest

from cloudbot.reloader import ConfigReloader, PluginReloader
from tests.util.async_mock import AsyncMock

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBotFactory


class TestConfigReload:
    @pytest.mark.asyncio
    async def test_reload(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        config_file = tmp_path / "config.json"
        config_file.touch()
        bot = mock_bot_factory()
        reloader = ConfigReloader(bot.as_cloudbot())
        bot.running = True
        with patch.object(
            bot, "reload_config", create=True, new_callable=AsyncMock
        ) as mocked:
            await bot.loop.run_in_executor(
                None, reloader.reload, str(config_file)
            )

            assert mocked.mock_calls == [call()]

    @pytest.mark.asyncio
    async def test_reload_not_running(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        config_file = tmp_path / "config.json"
        config_file.touch()
        bot = mock_bot_factory()
        reloader = ConfigReloader(bot.as_cloudbot())
        bot.running = False
        with patch.object(
            bot, "reload_config", create=True, new_callable=AsyncMock
        ) as mocked:
            await bot.loop.run_in_executor(
                None, reloader.reload, str(config_file)
            )

            assert mocked.mock_calls == []


class TestPluginReload:
    @pytest.mark.asyncio
    async def test_reload(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        plugin_file.touch()
        bot = mock_bot_factory()
        reloader = PluginReloader(bot.as_cloudbot())
        with patch.object(
            reloader, "_reload", new_callable=AsyncMock
        ) as mocked:
            await bot.loop.run_in_executor(
                None, reloader.reload, str(plugin_file)
            )

            assert mocked.mock_calls == [call(Path(str(plugin_file)))]

    @pytest.mark.asyncio
    async def test_reload_no_path(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        bot = mock_bot_factory()
        reloader = PluginReloader(bot.as_cloudbot())
        with patch.object(
            reloader, "_reload", new_callable=AsyncMock
        ) as mocked:
            await bot.loop.run_in_executor(
                None, reloader.reload, str(plugin_file)
            )

            assert mocked.mock_calls == []

    @pytest.mark.asyncio
    async def test_unload(
        self, mock_bot_factory: MockBotFactory, tmp_path: Path
    ) -> None:
        plugin_dir = tmp_path / "plugins"
        plugin_dir.mkdir()
        plugin_file = plugin_dir / "plugin.py"
        plugin_file.touch()
        bot = mock_bot_factory()
        reloader = PluginReloader(bot.as_cloudbot())
        with patch.object(
            reloader, "_unload", new_callable=AsyncMock
        ) as mocked:
            await bot.loop.run_in_executor(
                None, reloader.unload, str(plugin_file)
            )

            assert mocked.mock_calls == [call(Path(str(plugin_file)))]
