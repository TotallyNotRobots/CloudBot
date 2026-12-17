from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

from cloudbot.event import CommandEvent, Event
from cloudbot.util.irc import ChannelMode, ModeType
from plugins import admin_channel
from plugins.core.server_info import ServerInfo, ServerInfoExt
from tests.util import wrap_hook_response_async
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


@pytest.mark.asyncio
async def test_ban_no_char(mock_bot: MockBot) -> None:
    conn = MockIrcClient(bot=mock_bot)
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            hook=MagicMock(),
            conn=conn,
            channel="#bar",
            nick="test",
        ),
        text="foo",
        cmd_prefix=".",
        triggered_command="ban",
        hook=MagicMock(),
    )
    assert await wrap_hook_response_async(admin_channel.ban, event) == [
        (
            "notice_or_pm",
            (
                "test",
                "Mode character 'b' does not seem to exist on this network.",
            ),
        )
    ]
    assert conn.mock_calls == []


@pytest.mark.asyncio
async def test_ban(mock_bot: MockBot) -> None:
    conn = MockIrcClient(bot=mock_bot)
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            hook=MagicMock(),
            conn=conn,
            channel="#bar",
            nick="test",
        ),
        text="foo",
        triggered_command="ban",
        cmd_prefix=".",
        hook=MagicMock(),
    )
    ServerInfoExt.set(
        conn, ServerInfo(channel_modes={"b": ChannelMode("b", ModeType.A)})
    )
    assert await wrap_hook_response_async(admin_channel.ban, event) == [
        ("notice_or_pm", ("test", "Attempting to ban foo in #bar..."))
    ]
    assert conn.mock_calls == [("send", ("MODE #bar +b foo", True), {})]


@pytest.mark.asyncio
async def test_ban_other_chan(mock_bot: MockBot) -> None:
    conn = MockIrcClient(bot=mock_bot)
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            hook=MagicMock(),
            conn=conn,
            channel="#bar",
            nick="test",
        ),
        text="#baz foo",
        triggered_command="ban",
        cmd_prefix=".",
        hook=MagicMock(),
    )
    ServerInfoExt.set(
        conn, ServerInfo(channel_modes={"b": ChannelMode("b", ModeType.A)})
    )
    assert await wrap_hook_response_async(admin_channel.ban, event) == [
        ("notice_or_pm", ("test", "Attempting to ban foo in #baz..."))
    ]
    assert conn.mock_calls == [("send", ("MODE #baz +b foo", True), {})]


@pytest.mark.asyncio
async def test_lock(mock_bot: MockBot) -> None:
    conn = MockIrcClient(bot=mock_bot)
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            hook=MagicMock(),
            conn=conn,
            channel="#bar",
            nick="test",
        ),
        triggered_command="ban",
        cmd_prefix=".",
        hook=MagicMock(),
        text="",
    )
    ServerInfoExt.set(
        conn, ServerInfo(channel_modes={"i": ChannelMode("i", ModeType.D)})
    )
    assert await wrap_hook_response_async(admin_channel.lock, event) == [
        ("notice_or_pm", ("test", "Attempting to lock #bar..."))
    ]
    assert conn.mock_calls == [("send", ("MODE #bar +i", True), {})]


@pytest.mark.asyncio
async def test_quiet(mock_bot: MockBot) -> None:
    conn = MockIrcClient(bot=mock_bot)
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#bar",
            nick="test",
            hook=MagicMock(),
        ),
        text="foo",
        triggered_command="ban",
        cmd_prefix=".",
        hook=MagicMock(),
    )
    ServerInfoExt.set(
        conn,
        ServerInfo(
            channel_modes={"b": ChannelMode("b", ModeType.A)},
            extban_prefix="",
            extbans="m",
        ),
    )

    assert await wrap_hook_response_async(admin_channel.quiet, event) == [
        ("notice_or_pm", ("test", "Attempting to quiet m:foo in #bar..."))
    ]

    assert conn.mock_calls == [("send", ("MODE #bar +b m:foo", True), {})]
