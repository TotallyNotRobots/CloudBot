from __future__ import annotations

import signal
import sys
import threading
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from cloudbot.event import CommandEvent, Event
from cloudbot.hook import CommandFuncHook
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import CommandHook
from cloudbot.util import web
from plugins import profiling
from tests.util.mock_conn import MockClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.util.mock_bot import MockBot


class PasteRecorder:
    def __init__(self) -> None:
        self.thread: int | None = None
        self.data: str = ""
        self.done: threading.Event = threading.Event()

    def paste(self, data: str) -> str:
        self.thread = threading.get_ident()
        self.data = data
        self.done.set()
        return "https://example.com/dump"


@pytest.fixture
def recorder() -> Generator[PasteRecorder]:
    recorder = PasteRecorder()
    with patch.object(web, "paste", recorder.paste):
        yield recorder


class TestPasteThread:
    """The dump is taken on the main thread, but uploaded from another one"""

    @staticmethod
    def main_thread_line() -> str:
        ident = threading.main_thread().ident
        return f"# MainThread ({ident}) - Current thread"

    async def test_command(
        self, mock_bot: MockBot, recorder: PasteRecorder
    ) -> None:
        # Loading the plugin in another test removes its hooks, so make a new one
        func_hook = CommandFuncHook(profiling.threaddump_command)
        func_hook.add_hook("threaddump", {})
        hook = CommandHook(
            Plugin(
                "plugins/profiling.py",
                "profiling.py",
                "profiling",
                MockModule(),
            ),
            func_hook,
        )
        event = CommandEvent(
            base_event=Event(
                bot=mock_bot,
                conn=await mock_bot.build_client(MockClient),
                hook=hook,
            ),
            hook=hook,
            text="",
            triggered_command="threaddump",
            cmd_prefix=".",
        )
        res = await mock_bot.plugin_manager.internal_launch(hook, event)
        assert res == (True, "https://example.com/dump")
        assert recorder.thread is not None
        assert recorder.thread != threading.get_ident()
        assert self.main_thread_line() in recorder.data.splitlines()

    @pytest.mark.skipif(
        sys.platform != "linux", reason="The handler is only added on Linux"
    )
    async def test_signal(
        self, recorder: PasteRecorder, capsys: pytest.CaptureFixture[str]
    ) -> None:
        handler = signal.getsignal(signal.SIGUSR1)
        assert callable(handler)
        handler(signal.SIGUSR1, None)
        # This blocks the loop, the dump should still be uploaded
        assert recorder.done.wait(5)
        for thread in threading.enumerate():
            if thread.name == "thread-dump":
                thread.join(5)

        assert recorder.thread != threading.get_ident()
        assert self.main_thread_line() in recorder.data.splitlines()
        assert capsys.readouterr().out.endswith("https://example.com/dump\n")
