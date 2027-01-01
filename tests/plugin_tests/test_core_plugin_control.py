from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from cloudbot import hook
from cloudbot.event import CommandEvent, Event
from cloudbot.plugin import Plugin
from plugins.core import plugin_control
from tests.util import HookResult, wrap_hook_response_async
from tests.util.mock_conn import MockClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util import PatchImportModule
    from tests.util.mock_bot import MockBot


@pytest.mark.usefixtures("patch_import_reload")
class TestPluginLoad:
    @pytest.fixture
    async def event(self, mock_bot: MockBot) -> CommandEvent:
        conn = await mock_bot.build_client(MockClient)
        return CommandEvent(
            base_event=Event(
                bot=mock_bot,
                conn=conn,
                hook=MagicMock(),
                channel="#foo",
                nick="nick",
            ),
            hook=MagicMock(),
            text=str(mock_bot.plugin_dir / "test.py"),
            triggered_command="pluginload",
            cmd_prefix=".",
        )

    @staticmethod
    async def load(event: CommandEvent) -> list[HookResult]:
        return await wrap_hook_response_async(plugin_control.pluginload, event)

    async def test_loaded(
        self, event: CommandEvent, patch_import_module: PatchImportModule
    ) -> None:
        patch_import_module.return_value = MockModule()
        assert await self.load(event) == [
            HookResult("return", "Plugin loaded successfully.")
        ]
        assert await self.load(event) == [
            HookResult("return", "Plugin reloaded successfully.")
        ]

    async def test_disabled(
        self,
        event: CommandEvent,
        mock_bot: MockBot,
        patch_import_module: PatchImportModule,
    ) -> None:
        mock_bot.config_manager.update(
            {"plugin_loading": {"blacklist": ["test"]}}
        )
        assert await self.load(event) == [
            HookResult("return", "Plugin is disabled, not loaded.")
        ]
        patch_import_module.assert_not_called()

    @pytest.mark.parametrize(
        ("error", "message"),
        [
            (
                ModuleNotFoundError("No module named 'foo'"),
                "ModuleNotFoundError: No module named 'foo'",
            ),
            (
                SyntaxError(
                    "invalid syntax",
                    (str(Path("plugins", "test.py")), 3, 7, "def f(:\n"),
                ),
                "SyntaxError: invalid syntax (test.py, line 3)",
            ),
            (ValueError("first\n  second"), "ValueError: first second"),
        ],
    )
    async def test_import_error(
        self,
        event: CommandEvent,
        patch_import_module: PatchImportModule,
        error: Exception,
        message: str,
    ) -> None:
        patch_import_module.side_effect = error
        assert await self.load(event) == [
            HookResult("return", f"Plugin failed to load: {message}")
        ]

    async def test_on_start_error(
        self, event: CommandEvent, patch_import_module: PatchImportModule
    ) -> None:
        @hook.on_start()
        def start() -> None:
            raise ValueError

        patch_import_module.return_value = MockModule(start=start)
        assert await self.load(event) == [
            HookResult(
                "return",
                "Plugin failed to load: on_start hook errored, check the logs for details",
            )
        ]

    async def test_unexpected_error(
        self, event: CommandEvent, patch_import_module: PatchImportModule
    ) -> None:
        """Errors from creating the tables aren't part of the result"""
        patch_import_module.return_value = MockModule()
        results: list[HookResult] = []
        with (
            patch.object(Plugin, "create_tables", side_effect=OSError("foo")),
            pytest.raises(OSError, match="foo"),
        ):
            await wrap_hook_response_async(
                plugin_control.pluginload, event, results
            )

        assert results == [
            HookResult("message", ("#foo", "(nick) Plugin failed to load."))
        ]
