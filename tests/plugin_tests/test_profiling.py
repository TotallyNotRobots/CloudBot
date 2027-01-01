from __future__ import annotations

import signal
import sys
import threading
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from cloudbot.event import CommandEvent, Event
from cloudbot.util import web
from plugins import profiling
from tests.util import wrap_hook_response_async
from tests.util.mock_conn import MockClient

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
        event = CommandEvent(
            base_event=Event(
                bot=mock_bot,
                conn=await mock_bot.build_client(MockClient),
                hook=MagicMock(),
            ),
            hook=MagicMock(),
            text="",
            triggered_command="threaddump",
            cmd_prefix=".",
        )
        res = await wrap_hook_response_async(
            profiling.threaddump_command, event
        )
        assert res == [("return", "https://example.com/dump")]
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


class TestGetName:
    """Real thread dumps rarely include unknown threads, so test each case directly"""

    def test_current_thread(self) -> None:
        thread = threading.current_thread()
        assert (
            profiling.get_name(thread.ident)
            == f"{thread.name} ({thread.ident}) - Current thread"
        )

    def test_other_thread(self) -> None:
        stop = threading.Event()
        thread = threading.Thread(target=stop.wait, args=(10,), name="foo")
        thread.start()
        try:
            name = profiling.get_name(thread.ident)
        finally:
            stop.set()
            thread.join()

        assert name == f"foo ({thread.ident})"

    def test_unknown_thread(self) -> None:
        # Thread identifiers are never negative
        assert profiling.get_name(-1) == "Unknown thread (-1)"
