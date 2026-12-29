from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, call, patch

from irclib.parser import Prefix

from cloudbot.event import CommandEvent, Event
from cloudbot.util.web import Syntax
from plugins import tell
from tests.util import with_frozen_time, wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory

    from cloudbot.client import Client
    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


def init_tables(mock_db: MockDB) -> None:
    mock_db.create_table(tell.TellMessage)
    mock_db.create_table(tell.TellDisable)
    mock_db.create_table(tell.TellIgnore)
    session = mock_db.session()
    tell.load_cache(session)
    tell.load_disabled(session)
    tell.load_ignores(session)


def test_tellcmd(mock_db: MockDB) -> None:
    init_tables(mock_db)
    session = mock_db.session()

    mock_event = MagicMock()
    mock_event.is_nick_valid.return_value = True
    mock_conn = MagicMock()
    mock_conn.nick = "BotNick"
    mock_conn.name = "MockConn"
    sender = Prefix("TestUser", "user", "example.com")

    def _test(text: str, output) -> None:
        tell.tell_cmd(
            text, sender.nick, session, mock_conn, sender.mask, mock_event
        )

        mock_event.notice.assert_called_with(output)

        mock_event.reset_mock()

    tell.tell_cmd(
        "OtherUser", sender.nick, session, mock_conn, sender.mask, mock_event
    )

    mock_event.notice_doc.assert_called_once_with()

    mock_event.reset_mock()

    _test(
        "OtherUser some message",
        "Your message has been saved, and OtherUser will be notified once they are active.",
    )

    assert tell.count_unread(session, mock_conn.name, "OtherUser") == 1

    for i in range(9):
        _test(
            "OtherUser some message",
            "Your message has been saved, and OtherUser will be notified once they are active.",
        )

        assert tell.count_unread(session, mock_conn.name, "OtherUser") == 2 + i

    assert tell.count_unread(session, mock_conn.name, "OtherUser") == 10

    _test(
        "OtherUser some message",
        "Sorry, OtherUser has too many messages queued already.",
    )

    assert tell.count_unread(session, mock_conn.name, "OtherUser") == 10

    mock_event.is_nick_valid.return_value = False

    _test("OtherUser some message", "Invalid nick 'OtherUser'.")

    assert tell.count_unread(session, mock_conn.name, "OtherUser") == 10

    mock_event.is_nick_valid.return_value = True
    _test(f"{sender.nick} some message", "Have you looked in a mirror lately?")

    assert tell.count_unread(session, mock_conn.name, "OtherUser") == 10

    with patch("plugins.tell.can_send_to_user") as mocked:
        mocked.return_value = False
        _test("OtherUser some message", "You may not send a tell to that user.")

    assert tell.count_unread(session, mock_conn.name, "OtherUser") == 10


async def test_showtells(
    mock_db: MockDB, freeze_time: FrozenDateTimeFactory, mock_bot: MockBot
) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    server = conn.name.lower()
    sender = "foo"
    nick = target = "other"
    message = "bar"
    event = MagicMock()
    tell.add_tell(mock_db.session(), server, sender, target, message)

    assert mock_db.get_data(tell.TellMessage) == [
        (
            1,
            "testconn",
            "foo",
            "other",
            "bar",
            False,
            dt.datetime(2019, 8, 22, 13, 14, 36),
            None,
        )
    ]

    freeze_time.tick(dt.timedelta(minutes=1))
    res = tell.showtells(nick, event.notice, db, conn)
    assert res is None
    assert event.mock_calls == [
        call.notice("foo sent you a message 60 seconds ago: bar")
    ]
    assert mock_db.get_data(tell.TellMessage) == [
        (
            1,
            "testconn",
            "foo",
            "other",
            "bar",
            True,
            dt.datetime(2019, 8, 22, 13, 14, 36),
            None,
        )
    ]


@with_frozen_time()
async def test_showtells_no_tells(mock_db: MockDB, mock_bot: MockBot) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "other"
    event = MagicMock()
    res = tell.showtells(nick, event.notice, db, conn)
    assert res is None
    assert event.mock_calls == [call.notice("You have no pending messages.")]


@with_frozen_time()
async def test_tellinput_showtells(mock_db: MockDB, mock_bot: MockBot) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "other"
    event = MagicMock()
    content = ". showtells 1 2 3"
    res = tell.tellinput(conn, db, nick, event.notice, content)
    assert res is None
    assert event.mock_calls == []


@with_frozen_time()
async def test_tellinput_no_tells(mock_db: MockDB, mock_bot: MockBot) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "other"
    event = MagicMock()
    content = "aa"
    tell.tell_cache.append((conn.name, "someuser"))
    res = tell.tellinput(conn, db, nick, event.notice, content)
    assert res is None
    assert event.mock_calls == []


@with_frozen_time()
async def test_tellinput_bad_cache(mock_db: MockDB, mock_bot: MockBot) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "other"
    event = MagicMock()
    content = "aa"
    tell.tell_cache.append((conn.name, nick.lower()))
    res = tell.tellinput(conn, db, nick, event.notice, content)
    assert res is None
    assert event.mock_calls == []


@with_frozen_time()
async def test_tellinput(mock_db: MockDB, mock_bot: MockBot) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    sender = "foo"
    nick = "other"
    message = "bar"
    event = MagicMock()
    content = "aa"
    tell.add_tell(db, conn.name.lower(), sender, nick, message)
    res = tell.tellinput(conn, db, nick, event.notice, content)
    assert res is None
    assert event.mock_calls == [
        call.notice("foo sent you a message 0 minutes ago: bar")
    ]


async def test_read_tell_spam(
    mock_db: MockDB, freeze_time: FrozenDateTimeFactory, mock_bot: MockBot
) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    conn.config.command_prefix = "."
    sender = "foo"
    nick = "other"
    message = "bar"
    message2 = "baraa"
    event = MagicMock()
    content = "aa"
    tell.add_tell(db, conn.name.lower(), sender, nick, message)
    freeze_time.tick()
    tell.add_tell(db, conn.name.lower(), sender, nick, message)
    freeze_time.tick()
    tell.add_tell(db, conn.name.lower(), sender, nick, message)
    freeze_time.tick()
    tell.add_tell(db, conn.name.lower(), sender, nick, message2)
    assert mock_db.get_data(tell.TellMessage) == [
        (
            1,
            "testconn",
            sender,
            nick,
            message,
            False,
            dt.datetime(2019, 8, 22, 13, 14, 36),
            None,
        ),
        (
            2,
            "testconn",
            sender,
            nick,
            message,
            False,
            dt.datetime(2019, 8, 22, 13, 14, 37),
            None,
        ),
        (
            3,
            "testconn",
            sender,
            nick,
            message,
            False,
            dt.datetime(2019, 8, 22, 13, 14, 38),
            None,
        ),
        (
            4,
            "testconn",
            sender,
            nick,
            message2,
            False,
            dt.datetime(2019, 8, 22, 13, 14, 39),
            None,
        ),
    ]
    res = tell.tellinput(conn, db, nick, event.notice, content)
    assert res is None
    assert event.mock_calls == [
        call.notice(
            "foo sent you a message 3 seconds ago: bar (+3 more, .showtells to view)"
        )
    ]


@with_frozen_time()
async def test_tellinput_multiple(mock_db: MockDB, mock_bot: MockBot) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    conn.config.command_prefix = "."
    sender = "foo"
    nick = "other"
    message = "bar"
    event = MagicMock()
    content = "aa"
    tell.add_tell(db, conn.name.lower(), sender, nick, message)
    tell.add_tell(db, conn.name.lower(), sender, nick, "test")
    tell.add_tell(db, conn.name.lower(), sender, nick, "z")
    res = tell.tellinput(conn, db, nick, event.notice, content)
    assert res is None
    assert event.mock_calls == [
        call.notice(
            "foo sent you a message 0 minutes ago: bar (+2 more, .showtells to view)"
        )
    ]
    assert mock_db.get_data(tell.TellMessage) == [
        (
            1,
            "testconn",
            "foo",
            "other",
            "bar",
            True,
            dt.datetime(2019, 8, 22, 13, 14, 36),
            dt.datetime(2019, 8, 22, 13, 14, 36),
        ),
        (
            2,
            "testconn",
            "foo",
            "other",
            "test",
            False,
            dt.datetime(2019, 8, 22, 13, 14, 36),
            None,
        ),
        (
            3,
            "testconn",
            "foo",
            "other",
            "z",
            False,
            dt.datetime(2019, 8, 22, 13, 14, 36),
            None,
        ),
    ]


@with_frozen_time()
async def test_can_send_to_user(mock_db: MockDB, mock_bot: MockBot) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    target = "otheruser"
    sender_mask = "foo!bar@baz"
    tell.add_ignore(db, conn, target, "foo")
    assert tell.can_send_to_user(conn, sender_mask, target) is True


@with_frozen_time()
async def test_can_send_to_user_disabled(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    target = "otheruser"
    sender_mask = "foo!bar@baz"
    assert tell.can_send_to_user(conn, sender_mask, target) is True

    tell.add_disable(db, conn, target, target)
    assert tell.can_send_to_user(conn, sender_mask, target) is False


@with_frozen_time()
async def test_can_send_to_user_ignored(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    init_tables(mock_db)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    target = "otheruser"
    sender_mask = "foo!bar@baz"
    assert tell.can_send_to_user(conn, sender_mask, target) is True

    tell.add_ignore(db, conn, target, sender_mask)
    assert tell.can_send_to_user(conn, sender_mask, target) is False


@with_frozen_time()
def test_load_disabled(mock_db: MockDB) -> None:
    init_tables(mock_db)
    session = mock_db.session()

    mock_db.add_row(
        tell.TellDisable,
        conn="foo",
        target="bar",
        setter="baz",
        set_at=dt.datetime.now(),
    )

    tell.load_disabled(session)

    assert tell.disable_cache == {"foo": {"bar"}}


@with_frozen_time()
async def test_add_disabled(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(tell.TellDisable)
    session = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    now = dt.datetime.now()
    tell.add_disable(session, conn, "foo", "bar", now=now)

    assert tell.disable_cache == {"testconn": {"bar"}}
    assert mock_db.get_data(tell.TellDisable) == [
        ("testconn", "bar", "foo", dt.datetime(2019, 8, 22, 13, 14, 36))
    ]


@with_frozen_time()
async def test_del_disabled(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(tell.TellDisable)
    session = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    mock_db.add_row(
        tell.TellDisable,
        conn=conn.name.lower(),
        target="bar",
        setter="baz",
        set_at=dt.datetime.now(),
    )

    tell.load_disabled(session)

    tell.del_disable(session, conn, "bar")

    assert mock_db.get_data(tell.TellDisable) == []
    assert tell.disable_cache == {}


@with_frozen_time()
def test_load_ignored(mock_db: MockDB) -> None:
    mock_db.create_table(tell.TellIgnore)
    session = mock_db.session()

    mock_db.add_row(
        tell.TellIgnore,
        conn="foo",
        nick="bar",
        mask="baz",
        set_at=dt.datetime.now(),
    )

    tell.load_ignores(session)

    assert tell.ignore_cache == {"foo": {"bar": ["baz"]}}


async def _tell_disable(
    mock_bot: MockBot,
    conn: Client,
    nick: str,
    text: str,
    *,
    has_permission_return: bool = True,
):
    hook = MagicMock(required_args=["db"])
    event = Event(bot=mock_bot, conn=conn, hook=hook, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text=text,
        triggered_command="tellenable",
        cmd_prefix=".",
    )
    has_permission = AsyncMock()
    has_permission.return_value = has_permission_return
    cmd_event.has_permission = has_permission

    return await mock_bot.run_in_worker_thread(
        wrap_hook_response, tell.tell_disable, cmd_event
    )


async def _tell_enable(
    mock_bot: MockBot,
    conn: Client,
    nick: str,
    text: str,
    *,
    has_permission_return: bool = True,
):
    hook = MagicMock(required_args=["db"])
    event = Event(bot=mock_bot, conn=conn, hook=hook, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text=text,
        triggered_command="tellenable",
        cmd_prefix=".",
    )
    has_permission = AsyncMock()
    has_permission.return_value = has_permission_return
    cmd_event.has_permission = has_permission

    return await mock_bot.run_in_worker_thread(
        wrap_hook_response, tell.tell_enable, cmd_event
    )


@with_frozen_time()
async def test_tell_disable(mock_db: MockDB, mock_bot: MockBot) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    text = ""
    nick = "foo"
    res = await _tell_disable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are now disabled for you.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == [
        ("testconn", "foo", "foo", dt.datetime(2019, 8, 22, 13, 14, 36))
    ]


@with_frozen_time()
async def test_tell_disable_self(mock_db: MockDB, mock_bot: MockBot) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = nick
    res = await _tell_disable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are now disabled for you.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == [
        ("testconn", "foo", "foo", dt.datetime(2019, 8, 22, 13, 14, 36))
    ]


@with_frozen_time()
async def test_tell_disable_no_perms(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    res = await _tell_disable(
        mock_bot, conn, nick, text, has_permission_return=False
    )
    assert res == [
        (
            "notice_or_pm",
            ("foo", "Sorry, you are not allowed to use this command."),
        )
    ]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == []


@with_frozen_time()
async def test_tell_disable_other(mock_db: MockDB, mock_bot: MockBot) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    res = await _tell_disable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are now disabled for 'other'.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == [
        ("testconn", "other", "foo", dt.datetime(2019, 8, 22, 13, 14, 36))
    ]


@with_frozen_time()
async def test_tell_disable_already_disabled(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    nick = "foo"
    text = ""
    conn = await mock_bot.build_client(MockClient)
    mock_db.add_row(
        tell.TellDisable,
        conn=conn.name.lower(),
        target=nick,
        setter=nick,
        set_at=dt.datetime.now(),
    )
    tell.load_disabled(mock_db.session())
    res = await _tell_disable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are already disabled for you.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == [
        ("testconn", "foo", "foo", dt.datetime(2019, 8, 22, 13, 14, 36))
    ]


@with_frozen_time()
async def test_tell_disable_already_disabled_other(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    nick = "foo"
    text = "other"
    conn = await mock_bot.build_client(MockClient)
    mock_db.add_row(
        tell.TellDisable,
        conn=conn.name.lower(),
        target=text,
        setter=nick,
        set_at=dt.datetime.now(),
    )
    tell.load_disabled(mock_db.session())
    res = await _tell_disable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are already disabled for 'other'.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == [
        ("testconn", "other", "foo", dt.datetime(2019, 8, 22, 13, 14, 36))
    ]


@with_frozen_time()
async def test_tell_enable(mock_db: MockDB, mock_bot: MockBot) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    text = ""
    nick = "foo"
    mock_db.add_row(
        tell.TellDisable,
        conn=conn.name.lower(),
        target=nick,
        setter=nick,
        set_at=dt.datetime.now(),
    )
    tell.load_disabled(mock_db.session())
    res = await _tell_enable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are now enabled for you.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == []


@with_frozen_time()
async def test_tell_enable_self(mock_db: MockDB, mock_bot: MockBot) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = nick
    mock_db.add_row(
        tell.TellDisable,
        conn=conn.name.lower(),
        target=nick,
        setter=nick,
        set_at=dt.datetime.now(),
    )
    tell.load_disabled(mock_db.session())
    res = await _tell_enable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are now enabled for you.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == []


@with_frozen_time()
async def test_tell_enable_no_perms(mock_db: MockDB, mock_bot: MockBot) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    res = await _tell_enable(
        mock_bot, conn, nick, text, has_permission_return=False
    )
    assert res == [
        (
            "notice_or_pm",
            ("foo", "Sorry, you are not allowed to use this command."),
        )
    ]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == []


@with_frozen_time()
async def test_tell_enable_other(mock_db: MockDB, mock_bot: MockBot) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    mock_db.add_row(
        tell.TellDisable,
        conn=conn.name.lower(),
        target=text,
        setter=nick,
        set_at=dt.datetime.now(),
    )
    tell.load_disabled(mock_db.session())
    res = await _tell_enable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are now enabled for 'other'.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == []


@with_frozen_time()
async def test_tell_enable_already_enabled(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    nick = "foo"
    text = ""
    conn = await mock_bot.build_client(MockClient)
    res = await _tell_enable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are already enabled for you.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == []


@with_frozen_time()
async def test_tell_enable_already_enabled_other(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    nick = "foo"
    text = "other"
    conn = await mock_bot.build_client(MockClient)
    res = await _tell_enable(mock_bot, conn, nick, text)
    assert res == [("return", "Tells are already enabled for 'other'.")]
    assert conn.mock_calls == []
    assert mock_db.get_data(tell.TellDisable) == []


@with_frozen_time()
async def test_tell_list_disabled(
    mock_db: MockDB, mock_bot: MockBot, patch_paste: MagicMock
) -> None:
    patch_paste.return_value = "Pasted."
    event = MagicMock()
    tell.disable_cache.clear()
    mock_db.create_table(tell.TellDisable)
    event.has_permission.return_value = True
    conn = await mock_bot.build_client(MockClient)
    db = mock_db.session()
    nick = "foo"
    text = "other"
    mock_db.add_row(
        tell.TellDisable,
        conn=conn.name.lower(),
        target=text,
        setter=nick,
        set_at=dt.datetime.now(),
    )
    tell.load_disabled(mock_db.session())
    res = tell.list_tell_disabled(conn, db)
    assert res == "Pasted."
    assert event.mock_calls == []
    assert patch_paste.mock_calls == [
        call(
            "| Connection | Target | Setter | Set At                   |\n"
            "| ---------- | ------ | ------ | ------------------------ |\n"
            "| testconn   | other  | foo    | Thu Aug 22 13:14:36 2019 |",
            Syntax.MARKDOWN,
        )
    ]


@with_frozen_time()
async def test_tell_ignore(mock_db: MockDB, mock_bot: MockBot) -> None:
    event = MagicMock()
    tell.ignore_cache.clear()
    mock_db.create_table(tell.TellIgnore)
    event.has_permission.return_value = True
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    db = mock_db.session()
    tell.load_ignores(mock_db.session())
    res = tell.tell_ignore(db, conn, nick, text, event.notice)
    assert res is None
    assert event.mock_calls == [
        call.notice("You are now ignoring tells from 'other'")
    ]
    assert mock_db.get_data(tell.TellIgnore) == [
        ("testconn", dt.datetime(2019, 8, 22, 13, 14, 36), "foo", "other")
    ]


@with_frozen_time()
async def test_tell_ignore_existing(mock_db: MockDB, mock_bot: MockBot) -> None:
    event = MagicMock()
    tell.ignore_cache.clear()
    mock_db.create_table(tell.TellIgnore)
    event.has_permission.return_value = True
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    db = mock_db.session()
    tell.add_ignore(db, conn, nick, text, now=dt.datetime.now())
    res = tell.tell_ignore(db, conn, nick, text, event.notice)
    assert res is None
    assert event.mock_calls == [
        call.notice("You are already ignoring tells from 'other'")
    ]
    assert mock_db.get_data(tell.TellIgnore) == [
        ("testconn", dt.datetime(2019, 8, 22, 13, 14, 36), "foo", "other")
    ]


@with_frozen_time()
async def test_tell_unignore_not_Set(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    event = MagicMock()
    tell.ignore_cache.clear()
    mock_db.create_table(tell.TellIgnore)
    event.has_permission.return_value = True
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    db = mock_db.session()
    tell.load_ignores(mock_db.session())
    res = tell.tell_unignore(db, conn, nick, text, event.notice)
    assert res is None
    assert event.mock_calls == [
        call.notice("No ignore matching 'other' exists.")
    ]
    assert mock_db.get_data(tell.TellIgnore) == []


@with_frozen_time()
async def test_tell_unignore(mock_db: MockDB, mock_bot: MockBot) -> None:
    event = MagicMock()
    tell.ignore_cache.clear()
    mock_db.create_table(tell.TellIgnore)
    event.has_permission.return_value = True
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    db = mock_db.session()
    mock_db.add_row(
        tell.TellIgnore,
        conn=conn.name.lower(),
        nick=nick,
        mask=text,
        set_at=dt.datetime.now(),
    )
    tell.load_ignores(mock_db.session())
    res = tell.tell_unignore(db, conn, nick, text, event.notice)
    assert res is None
    assert event.mock_calls == [call.notice("'other' has been unignored")]
    assert mock_db.get_data(tell.TellIgnore) == []


@with_frozen_time()
async def test_tell_list_ignores(mock_db: MockDB, mock_bot: MockBot) -> None:
    event = MagicMock()
    tell.ignore_cache.clear()
    mock_db.create_table(tell.TellIgnore)
    event.has_permission.return_value = True
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    text = "other"
    mock_db.add_row(
        tell.TellIgnore,
        conn=conn.name.lower(),
        nick=nick,
        mask=text,
        set_at=dt.datetime.now(),
    )
    tell.load_ignores(mock_db.session())
    res = tell.list_tell_ignores(conn, nick)
    assert res == "You are ignoring tell from: 'other'"
    assert event.mock_calls == []


@with_frozen_time()
async def test_tell_list_ignores_empty(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    event = MagicMock()
    tell.ignore_cache.clear()
    mock_db.create_table(tell.TellIgnore)
    event.has_permission.return_value = True
    conn = await mock_bot.build_client(MockClient)
    nick = "foo"
    tell.load_ignores(mock_db.session())
    res = tell.list_tell_ignores(conn, nick)
    assert res == "You are not ignoring tells from any users"
    assert event.mock_calls == []
