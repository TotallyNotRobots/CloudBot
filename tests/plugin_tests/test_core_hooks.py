from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from cloudbot.event import CommandEvent, Event
from cloudbot.hook import CommandFuncHook, RawFuncHook
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import CommandHook, RawHook
from plugins.core import core_hooks
from tests.util.mock_conn import MockClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


async def test_autohelp(mock_bot: MockBot) -> None:
    def f() -> None:
        """foo"""

    plugin = Plugin("", "", "", MockModule())
    raw_hook = RawFuncHook(f)
    raw_hook.add_hook("FOO", {})
    conn = await mock_bot.build_client(MockClient)
    event = Event(hook=RawHook(plugin, raw_hook), bot=mock_bot)
    res = core_hooks.cmd_autohelp(event.bot, event, event.hook)
    assert res is event

    cmd_hook = CommandFuncHook(f)
    cmd_hook.add_hook("foo", {})
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foo",
            hook=MagicMock(),
        ),
        hook=CommandHook(plugin, cmd_hook),
        cmd_prefix=".",
        text="",
        triggered_command="foo",
    )
    res = core_hooks.cmd_autohelp(event.bot, event, event.hook)
    assert res is None
    assert conn.mock_calls == [("notice", ("foo", ".foo foo"), {})]
