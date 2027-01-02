from __future__ import annotations

from itertools import chain
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest

from cloudbot.event import Event, PostHookEvent
from plugins.core import chan_log
from tests.util import wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


def test_format_exception_chain() -> None:
    def _get_data(exc):
        yield repr(exc)
        if hasattr(exc, "add_note"):  # pragma: no cover
            yield f"  add_note = {exc.add_note!r}"

        yield f"  args = {exc.args!r}"
        yield f"  with_traceback = {exc.with_traceback!r}"
        yield ""

    err = ValueError("Test")
    err1 = ValueError("Test 2")
    err2 = ValueError("Test 3")
    try:
        try:
            try:
                raise err
            except ValueError as e:
                raise err1 from e
        except ValueError:
            raise err2 from None
    except ValueError as e:
        assert list(chan_log.format_error_chain(e)) == list(  # noqa: PT017
            chain(_get_data(err2), _get_data(err1), _get_data(err))
        )


class TestOnHookEnd:
    async def run_hook(
        self, mock_bot: MockBot, error: Exception | None = None
    ) -> list[str]:
        """Run the hook for a hook which failed, and return the messages it logs"""
        if error is None:
            error = ValueError("hook error")

        conn = await mock_bot.build_client(MockClient)
        launched_hook = MagicMock()
        launched_hook.plugin.title = "foo"
        launched_hook.function_name = "bar"
        launched_event = Event(bot=mock_bot, conn=conn, hook=launched_hook)
        with pytest.raises(type(error)) as exc_info:
            raise error

        event = PostHookEvent(
            hook=MagicMock(),
            base_event=launched_event,
            launched_hook=launched_hook,
            launched_event=launched_event,
            error=(exc_info.type, exc_info.value, exc_info.tb),
        )
        with patch.object(mock_bot, "admin_log") as admin_log:
            assert wrap_hook_response(chan_log.on_hook_end, event) == []

        messages = [args[0] for _, args, _ in admin_log.mock_calls]
        assert admin_log.mock_calls == [call(message) for message in messages]
        return messages

    async def test_logs_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        patch_paste.side_effect = ["<traceback>", "<event>"]
        assert await self.run_hook(mock_bot) == [
            "Error occurred in foo.bar",
            "ValueError: hook error",
            "Traceback: <traceback>",
            "Event: <event>",
        ]

    async def test_multiline_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        """The whole error should be logged, not only the last line"""
        patch_paste.return_value = "<paste>"
        error = ValueError("first\n  second")
        error.add_note("a note")
        messages = await self.run_hook(mock_bot, error)
        assert messages[1] == "ValueError: first second a note"

    async def test_paste_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        error = OSError("paste failed\nfor some reason")
        error.add_note("a note")
        patch_paste.side_effect = error
        assert await self.run_hook(mock_bot) == [
            "Error occurred in foo.bar",
            "ValueError: hook error",
            "Error occurred while gathering traceback OSError: paste failed for some reason a note",
            "Error occurred while gathering error data OSError: paste failed for some reason a note",
        ]

    async def test_format_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        patch_paste.return_value = "<event>"
        with patch(
            "plugins.core.chan_log.traceback.format_exception",
            side_effect=TypeError("can't format"),
        ):
            messages = await self.run_hook(mock_bot)

        assert messages == [
            "Error occurred in foo.bar",
            "Error occurred while formatting error TypeError: can't format",
            "Event: <event>",
        ]
