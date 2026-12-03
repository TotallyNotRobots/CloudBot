from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest
from irclib.parser import Message

from cloudbot import hook
from cloudbot.event import CommandEvent, Event, IrcOutEvent
from tests.util.mock_conn import MockClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util import PatchImportModule
    from tests.util.mock_bot import MockBot


def test_event_copy() -> None:
    event = Event(
        bot=MagicMock(),
        conn=MagicMock(),
        hook=MagicMock(),
        event_type=object(),
        channel="#foo",
        nick="foobar",
        user=object(),
        host=object(),
    )

    new_event = Event(base_event=event)

    assert event.bot is new_event.bot
    assert event.conn is new_event.conn
    assert event.hook is new_event.hook
    assert event.nick == new_event.nick
    assert len(event) == 20
    assert len(new_event) == len(event)


def test_event_message_no_rarget(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(conn=conn, bot=mock_bot)
    with pytest.raises(ValueError, match="Target must be specified"):
        event.message("foobar")

    assert conn.mock_calls == []


def test_event_reply_no_rarget(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(conn=conn, bot=mock_bot)
    with pytest.raises(ValueError, match="Target must be specified"):
        event.reply("foobar")

    assert conn.mock_calls == []


def test_event_action_no_rarget(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(conn=conn, bot=mock_bot)
    with pytest.raises(ValueError, match="Target must be specified"):
        event.action("foobar")

    assert conn.mock_calls == []


def test_event_ctcp_no_rarget(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(conn=conn, bot=mock_bot)
    with pytest.raises(ValueError, match="Target must be specified"):
        event.ctcp("foobar", "PING")

    assert conn.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("caplog_bot")
async def test_check_permission(mock_bot: MockBot) -> None:
    conn = MagicMock(config={})
    event = Event(conn=conn, mask="n!u@h", bot=mock_bot)
    conn.permissions.has_perm_mask.return_value = True
    res = await event.check_permission("foo")
    assert res is True
    assert conn.mock_calls == [
        call.permissions.has_perm_mask("n!u@h", "foo", notice=True)
    ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("caplog_bot")
async def test_check_permission_no_hooks(mock_bot: MockBot) -> None:
    conn = MagicMock(config={})
    event = Event(conn=conn, mask="n!u@h", bot=mock_bot)
    conn.permissions.has_perm_mask.return_value = False
    res = await event.check_permission("foo")
    assert res is False
    assert conn.mock_calls == [
        call.permissions.has_perm_mask("n!u@h", "foo", notice=True)
    ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("caplog_bot")
async def test_check_permission_hooks(
    mock_bot: MockBot, patch_import_module: PatchImportModule
) -> None:
    conn = MagicMock(config={})
    event = Event(conn=conn, mask="n!u@h", bot=mock_bot)

    @hook.permission("foo")
    def foo_perm() -> bool:
        return True

    mod = MockModule()

    mod.foo_perm = foo_perm
    patch_import_module.return_value = mod

    await mock_bot.plugin_manager.load_plugin(
        mock_bot.base_dir / "plugins" / "test.py"
    )

    conn.permissions.has_perm_mask.return_value = False
    res = await event.check_permission("foo")
    assert res is True
    assert conn.mock_calls == [
        call.permissions.has_perm_mask("n!u@h", "foo", notice=True)
    ]


def test_event_notice_with_rarget(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(conn=conn, bot=mock_bot)
    event.notice("foobar", target="foo")

    assert conn.mock_calls == [call.notice("foo", "foobar")]


def test_event_notice_no_rarget(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(conn=conn, bot=mock_bot)
    with pytest.raises(ValueError, match="Target must be specified"):
        event.notice("foobar")

    assert conn.mock_calls == []


@pytest.mark.parametrize(
    ("reply_ping", "messages", "chan", "nick", "target", "calls"),
    [
        (True, [], "#foo", "bar", None, []),
        (
            True,
            ["test"],
            "#foo",
            "bar",
            None,
            [("message", ("#foo", "(bar) test"), {})],
        ),
        (
            False,
            ["test"],
            "#foo",
            "bar",
            None,
            [("message", ("#foo", "test"), {})],
        ),
        (
            True,
            ["test"],
            "bar",
            "bar",
            None,
            [("message", ("bar", "test"), {})],
        ),
        (
            True,
            ["test"],
            "bar",
            "bar",
            "baz",
            [("message", ("baz", "(bar) test"), {})],
        ),
    ],
)
def test_reply(
    reply_ping: bool,
    messages: list[str],
    chan: str,
    nick: str,
    target: str | None,
    calls: tuple[str, tuple[str, ...]],
    mock_bot: MockBot,
) -> None:
    conn = MockClient(bot=mock_bot, config={"reply_ping": reply_ping})
    event = Event(channel=chan, conn=conn, nick=nick, bot=mock_bot)
    event.reply(*messages, target=target)
    assert conn.mock_calls == calls


def test_event_message(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(channel="#foo", conn=conn, bot=mock_bot)
    event.message("foobar")
    assert conn.mock_calls == [call.message("#foo", "foobar")]


def test_irc_out_prepare_threaded(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(
        base_event=Event(bot=mock_bot), hook=_hook, line="PING foo"
    )
    event.prepare_threaded()
    assert event.parsed_line == Message(None, None, "PING", "foo")


def test_irc_out_prepare_error_threaded(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(base_event=Event(bot=mock_bot), hook=_hook, line="@")
    with patch("cloudbot.event.Message.parse") as mocked:
        mocked.side_effect = ValueError()
        event.prepare_threaded()

    assert event.parsed_line is None


@pytest.mark.asyncio
async def test_irc_out_prepare(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(
        base_event=Event(bot=mock_bot), hook=_hook, line="PING foo"
    )
    await event.prepare()
    assert event.parsed_line == Message(None, None, "PING", "foo")


def test_get_irc_raw(mock_bot: MockBot) -> None:
    event = Event(irc_raw="foo", bot=mock_bot)
    assert event.irc_raw == "foo"
    assert event["irc_raw"] == "foo"
    assert dict(event)["irc_raw"] == "foo"


@pytest.mark.asyncio
async def test_irc_out_prepare_error(mock_bot: MockBot) -> None:
    _hook = MagicMock(required_args=["parsed_line"])
    event = IrcOutEvent(base_event=Event(bot=mock_bot), hook=_hook, line="@")
    with patch("cloudbot.event.Message.parse") as mocked:
        mocked.side_effect = ValueError()
        await event.prepare()

    assert event.parsed_line is None


def test_notice_doc(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = CommandEvent(
        hook=MagicMock(doc=None),
        text="",
        triggered_command="foo",
        cmd_prefix=".",
        conn=conn,
        base_event=Event(bot=conn.bot, nick="bar", channel="#foo"),
    )

    event.notice_doc()
    assert conn.mock_calls == [
        call.notice("bar", ".foo requires additional arguments.")
    ]


def test_admin_log_single_conn(mock_bot: MockBot) -> None:
    conns = [
        MockClient(bot=mock_bot, name=f"conn{i}", connected=i % 2 == 0)
        for i in range(5)
    ]
    mock_bot.connections.update({conn.name: conn for conn in conns})
    event = Event(bot=mock_bot, conn=conns[2])
    event.admin_log("foobar", broadcast=False)
    assert conns[0].mock_calls == []
    assert conns[1].mock_calls == []
    assert conns[2].mock_calls == [
        ("admin_log", ("foobar",), {"console": True})
    ]
    assert conns[3].mock_calls == []
    assert conns[4].mock_calls == []


def test_admin_log_single_conn_not_connected(mock_bot: MockBot) -> None:
    conns = [
        MockClient(bot=mock_bot, name=f"conn{i}", connected=i % 2 == 0)
        for i in range(5)
    ]
    mock_bot.connections.update({conn.name: conn for conn in conns})
    event = Event(bot=mock_bot, conn=conns[1])
    event.admin_log("foobar", broadcast=False)
    assert conns[0].mock_calls == []
    assert conns[1].mock_calls == []
    assert conns[2].mock_calls == []
    assert conns[3].mock_calls == []
    assert conns[4].mock_calls == []


def test_admin_log_broadcast(mock_bot: MockBot) -> None:
    conns = [
        MockClient(bot=mock_bot, name=f"conn{i}", connected=i % 2 == 0)
        for i in range(5)
    ]
    mock_bot.connections.update({conn.name: conn for conn in conns})
    event = Event(bot=mock_bot, conn=conns[2])
    event.admin_log("foobar", broadcast=True)
    assert conns[0].mock_calls == [
        ("admin_log", ("foobar",), {"console": False})
    ]
    assert conns[1].mock_calls == []
    assert conns[2].mock_calls == [
        ("admin_log", ("foobar",), {"console": False})
    ]
    assert conns[3].mock_calls == []
    assert conns[4].mock_calls == [
        ("admin_log", ("foobar",), {"console": False})
    ]
