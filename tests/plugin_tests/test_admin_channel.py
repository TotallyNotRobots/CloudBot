from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from cloudbot.event import CommandEvent, Event
from cloudbot.util.irc import ChannelMode, ModeType
from plugins import admin_channel
from plugins.core import server_info
from tests.util import wrap_hook_response
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


async def test_ban_no_char(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    hook = MagicMock(required_args=[])
    event = Event(
        channel="#bar", nick="test", bot=mock_bot, conn=conn, hook=hook
    )
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        cmd_prefix=".",
        triggered_command="ban",
        text="foo",
    )
    res = wrap_hook_response(admin_channel.ban, cmd_event)
    assert res == [
        (
            "notice_or_pm",
            (
                "test",
                "Mode character 'b' does not seem to exist on this network.",
            ),
        )
    ]
    assert conn.mock_calls == []


async def test_ban(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    serv_info = server_info.get_server_info(conn)
    serv_info.channel_modes["b"] = ChannelMode("b", ModeType.A)
    hook = MagicMock(required_args=[])
    event = Event(
        channel="#bar", nick="test", bot=mock_bot, conn=conn, hook=hook
    )
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        cmd_prefix=".",
        triggered_command="ban",
        text="foo",
    )
    res = wrap_hook_response(admin_channel.ban, cmd_event)
    assert res == [
        ("notice_or_pm", ("test", "Attempting to ban foo in #bar..."))
    ]
    assert conn.mock_calls == [
        ("admin_log", ("test used ban to set +b on foo in #bar.", True), {}),
        ("send", ("MODE #bar +b foo", True), {}),
    ]


async def test_ban_other_chan(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    serv_info = server_info.get_server_info(conn)
    serv_info.channel_modes["b"] = ChannelMode("b", ModeType.A)
    hook = MagicMock(required_args=[])
    event = Event(
        channel="#bar", nick="test", bot=mock_bot, conn=conn, hook=hook
    )
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        cmd_prefix=".",
        triggered_command="ban",
        text="#baz foo",
    )
    res = wrap_hook_response(admin_channel.ban, cmd_event)
    assert res == [
        ("notice_or_pm", ("test", "Attempting to ban foo in #baz..."))
    ]
    assert conn.mock_calls == [
        ("admin_log", ("test used ban to set +b on foo in #baz.", True), {}),
        ("send", ("MODE #baz +b foo", True), {}),
    ]


async def test_lock(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    serv_info = server_info.get_server_info(conn)
    serv_info.channel_modes["i"] = ChannelMode("i", ModeType.D)
    hook = MagicMock(required_args=[])
    event = Event(
        channel="#bar", nick="test", bot=mock_bot, conn=conn, hook=hook
    )
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        cmd_prefix=".",
        triggered_command="lock",
        text="",
    )
    res = wrap_hook_response(admin_channel.lock, cmd_event)
    assert res == [("notice_or_pm", ("test", "Attempting to lock #bar..."))]
    assert conn.mock_calls == [
        ("admin_log", ("test used lock to set +i in #bar.", True), {}),
        ("send", ("MODE #bar +i", True), {}),
    ]


async def test_quiet(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    event = Event(
        channel="#bar",
        nick="test",
        conn=conn,
        bot=mock_bot,
        hook=MagicMock(required_args=[]),
    )
    cmd_event = CommandEvent(
        text="foo",
        hook=MagicMock(required_args=[]),
        base_event=event,
        triggered_command="quiet",
        cmd_prefix=".",
    )
    serv_info = server_info.get_server_info(conn)
    serv_info.extbans = "m"
    serv_info.channel_modes["b"] = ChannelMode("b", ModeType.A)
    res = wrap_hook_response(admin_channel.quiet, cmd_event)
    assert res == [
        ("notice_or_pm", ("test", "Attempting to quiet m:foo in #bar..."))
    ]
    assert conn.mock_calls == [
        (
            "admin_log",
            ("test used quiet to set +b on m:foo in #bar.", True),
            {},
        ),
        ("send", ("MODE #bar +b m:foo", True), {}),
    ]
