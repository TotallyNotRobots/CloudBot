from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

from cloudbot.event import CommandEvent, Event
from cloudbot.hook import CommandFuncHook, RawFuncHook, command, irc_raw
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import CommandHook, RawHook
from plugins.core import ignore
from tests.util.mock_bot import MockBotFactory
from tests.util.mock_conn import MockClient
from tests.util.mock_db import MockDB
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBotFactory
    from tests.util.mock_db import MockDB


def setup_db(mock_db: MockDB) -> None:
    mock_db.create_table(ignore.Ignored)

    sess = mock_db.session()

    ignore.load_cache(sess)


@pytest.mark.asyncio
async def test_ignore(
    mock_db: MockDB, patch_paste, mock_bot_factory: MockBotFactory
) -> None:
    bot = mock_bot_factory(db=mock_db)
    setup_db(mock_db)

    sess = mock_db.session()

    conn = MockClient(bot=bot, name="testconn")

    ignore.add_ignore(sess, conn.name, "#chan", "*!*@host")
    ignore.add_ignore(sess, conn.name, "#chan", "*!*@host")

    ignore.add_ignore(sess, conn.name, "*", "*!*@evil.host")

    assert ignore.is_ignored(conn.name, "#chan", "nick!user@host")
    assert ignore.is_ignored(conn.name, "#a_chan", "evil!user@evil.host")

    assert not ignore.is_ignored(conn.name, "#chan", "nick!user@otherhost")

    assert not ignore.is_ignored(conn.name, "#otherchan", "nick!user@host")

    assert not ignore.is_ignored("otherconn", "#chan", "nick!user@host")

    ignore.listignores(sess, conn, "#chan")

    patch_paste.assert_called_with("*!*@host\n")

    ignore.list_all_ignores(sess, conn, "")

    patch_paste.assert_called_with(
        "Ignores for #chan:\n- *!*@host\n\nIgnores for *:\n- *!*@evil.host\n\n"
    )

    ignore.list_all_ignores(sess, conn, "#chan")

    patch_paste.assert_called_with("Ignores for #chan:\n- *!*@host\n\n")

    ignore.list_global_ignores(sess, conn)

    patch_paste.assert_called_with("*!*@evil.host\n")


def test_remove_ignore(mock_db: MockDB) -> None:
    setup_db(mock_db)

    sess = mock_db.session()

    ignore.add_ignore(sess, "testconn", "#chan", "*!*@host")

    assert ignore.is_ignored("testconn", "#chan", "nick!user@host")

    assert ignore.remove_ignore(sess, "testconn", "#chan", "*!*@host")

    assert not ignore.remove_ignore(sess, "testconn", "#chan", "*!*@host")

    assert not ignore.is_ignored("testconn", "#chan", "nick!user@host")


def test_ignore_case(mock_db: MockDB) -> None:
    setup_db(mock_db)

    sess = mock_db.session()

    ignore.add_ignore(sess, "aTestConn", "#AChan", "*!*@OtherHost")

    assert ignore.is_ignored("atestconn", "#achan", "nick!user@otherhost")

    assert ignore.is_ignored("atestcOnn", "#acHan", "nICk!uSer@otherHost")

    assert ignore.remove_ignore(sess, "atestconn", "#achan", "*!*@OTherHost")

    assert mock_db.get_data(ignore.Ignored) == []


@pytest.mark.asyncio
async def test_ignore_sieve_allows_irc_raw(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @irc_raw("FOO")
    def foo() -> None:
        raise NotImplementedError

    bot = mock_bot_factory(db=mock_db)
    setup_db(mock_db)

    sess = mock_db.session()

    ignore.add_ignore(sess, "testconn", "#chan", "*!*@host")

    _hook = RawHook(
        Plugin("", "", "", MockModule()),
        RawFuncHook.get_hook(foo, raise_on_missing=True),
    )
    event = Event(
        bot=bot,
        hook=_hook,
        conn=MockClient(bot=bot, name="testconn"),
        channel="#chan",
        mask="nick!user@host",
    )

    assert (await ignore.ignore_sieve(bot, event, _hook)) is event


@pytest.mark.asyncio
async def test_ignore_sieve_allows_non_user(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @command()
    def foo() -> None:
        raise NotImplementedError

    bot = mock_bot_factory(db=mock_db)
    setup_db(mock_db)

    sess = mock_db.session()

    ignore.add_ignore(sess, "testconn", "#chan", "*!*@host")

    _hook = CommandHook(
        Plugin("", "", "", MockModule()),
        CommandFuncHook.get_hook(foo, raise_on_missing=True),
    )
    event = CommandEvent(
        hook=_hook,
        triggered_command="somecommand",
        text="",
        cmd_prefix=".",
        base_event=Event(
            conn=MockClient(bot=bot, name="testconn"),
            channel="#chan",
            mask=None,
            bot=bot,
            hook=MagicMock(),
        ),
    )

    assert (await ignore.ignore_sieve(bot, event, _hook)) is event


@pytest.mark.asyncio
async def test_ignore_sieve_block(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @command()
    def foo() -> None:
        raise NotImplementedError

    bot = mock_bot_factory(db=mock_db)
    setup_db(mock_db)

    sess = mock_db.session()

    ignore.add_ignore(sess, "testconn", "#chan", "*!*@host")

    _hook = CommandHook(
        Plugin("", "", "", MockModule()),
        CommandFuncHook.get_hook(foo, raise_on_missing=True),
    )
    event = CommandEvent(
        hook=_hook,
        triggered_command="somecommand",
        text="",
        cmd_prefix=".",
        base_event=Event(
            conn=MockClient(bot=bot, name="testconn"),
            channel="#chan",
            mask="nick!user@host",
            bot=bot,
            hook=MagicMock(),
        ),
    )

    assert (await ignore.ignore_sieve(bot, event, _hook)) is None


@pytest.mark.asyncio
async def test_ignore_sieve_allows_unignore(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @command("unignore")
    def foo() -> None:
        raise NotImplementedError

    bot = mock_bot_factory(db=mock_db)
    setup_db(mock_db)

    sess = mock_db.session()

    ignore.add_ignore(sess, "testconn", "#chan", "*!*@host")

    _hook = CommandHook(
        Plugin("", "", "", MockModule()),
        CommandFuncHook.get_hook(foo, raise_on_missing=True),
    )
    event = CommandEvent(
        hook=_hook,
        triggered_command="unignore",
        text="",
        cmd_prefix=".",
        base_event=Event(
            conn=MockClient(bot=bot, name="testconn"),
            channel="#chan",
            mask="nick!user@host",
            bot=bot,
            hook=MagicMock(),
        ),
    )

    assert (await ignore.ignore_sieve(bot, event, _hook)) is event


@pytest.mark.asyncio
async def test_ignore_sieve_no_match(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @command()
    def foo() -> None:
        raise NotImplementedError

    bot = mock_bot_factory(db=mock_db)
    setup_db(mock_db)

    sess = mock_db.session()

    ignore.add_ignore(sess, "testconn", "#chan", "*!*@host")

    _hook = CommandHook(
        Plugin("", "", "", MockModule()),
        CommandFuncHook.get_hook(foo, raise_on_missing=True),
    )
    event = CommandEvent(
        hook=_hook,
        triggered_command="somecommand",
        text="",
        cmd_prefix=".",
        base_event=Event(
            conn=MockClient(bot=bot, name="testconn1"),
            channel="#chan",
            mask="nick!user@host",
            bot=bot,
            hook=MagicMock(),
        ),
    )

    assert (await ignore.ignore_sieve(bot, event, _hook)) is event


def test_get_user() -> None:
    conn = MagicMock()

    conn.memory = {}

    assert ignore.get_user(conn, "nick") == "nick!*@*"
    assert ignore.get_user(conn, "nick!user@host") == "nick!user@host"

    conn.memory["users"] = {
        "nick": {"nick": "nick", "user": "user", "host": "host"}
    }

    assert ignore.get_user(conn, "nick") == "*!*@host"


def test_ignore_command(mock_db: MockDB) -> None:
    setup_db(mock_db)

    sess = mock_db.session()

    conn = MagicMock()

    conn.name = "testconn"
    conn.memory = {}

    event = MagicMock()

    ignore.ignore(
        "*!*@host", sess, "#chan", conn, event.notice, event.admin_log, "opnick"
    )

    event.admin_log.assert_called_with(
        "opnick used IGNORE to make me ignore *!*@host in #chan"
    )
    event.notice.assert_called_with("*!*@host has been ignored in #chan.")
    assert ignore.is_ignored("testconn", "#chan", "nick!user@host")

    event.reset_mock()

    ignore.global_ignore(
        "*!*@host", sess, conn, event.notice, "opnick", event.admin_log
    )

    event.admin_log.assert_called_with(
        "opnick used GLOBAL_IGNORE to make me ignore *!*@host everywhere"
    )
    event.notice.assert_called_with("*!*@host has been globally ignored.")
    assert ignore.is_ignored("testconn", "#otherchan", "nick!user@host")

    event.reset_mock()

    ignore.ignore(
        "*!*@host", sess, "#chan", conn, event.notice, event.admin_log, "opnick"
    )

    event.notice.assert_called_with("*!*@host is already ignored in #chan.")

    event.reset_mock()

    ignore.global_ignore(
        "*!*@host", sess, conn, event.notice, "opnick", event.admin_log
    )

    event.notice.assert_called_with("*!*@host is already globally ignored.")


def test_unignore_command(mock_db: MockDB) -> None:
    setup_db(mock_db)

    sess = mock_db.session()

    conn = MagicMock()

    conn.name = "testconn"
    conn.memory = {}

    event = MagicMock()

    ignore.unignore(
        "*!*@host", sess, "#chan", conn, event.notice, "opnick", event.admin_log
    )

    event.notice.assert_called_with("*!*@host is not ignored in #chan.")

    ignore.add_ignore(sess, "testconn", "#chan", "*!*@host")

    event.reset_mock()

    ignore.unignore(
        "*!*@host", sess, "#chan", conn, event.notice, "opnick", event.admin_log
    )

    event.notice.assert_called_with("*!*@host has been un-ignored in #chan.")
    event.admin_log.assert_called_with(
        "opnick used UNIGNORE to make me stop ignoring *!*@host in #chan"
    )

    assert not ignore.is_ignored("testconn", "#chan", "nick!user@host")

    event.reset_mock()

    ignore.global_unignore(
        "*!*@host", sess, conn, event.notice, "opnick", event.admin_log
    )

    event.notice.assert_called_with("*!*@host is not globally ignored.")

    ignore.add_ignore(sess, "testconn", "*", "*!*@host")

    event.reset_mock()

    ignore.global_unignore(
        "*!*@host", sess, conn, event.notice, "opnick", event.admin_log
    )

    event.notice.assert_called_with("*!*@host has been globally un-ignored.")
    event.admin_log.assert_called_with(
        "opnick used GLOBAL_UNIGNORE to make me stop ignoring *!*@host everywhere"
    )

    assert not ignore.is_ignored("testconn", "#chan", "nick!user@host")

    event.reset_mock()
