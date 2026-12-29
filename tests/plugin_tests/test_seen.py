from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from cloudbot.event import CommandEvent, Event, EventType
from plugins import seen
from tests.util import with_frozen_time, wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


@with_frozen_time()
async def test_seen_track_correction(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    mock_db.create_table(seen.SeenUser)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    event = Event(
        bot=mock_bot,
        conn=conn,
        channel="#foo",
        content="s/a/b/",
        nick="bar",
        event_type=EventType.message,
        hook=MagicMock(),
    )
    res = seen.chat_tracker(event, db)
    assert res is None
    assert mock_db.get_data(seen.SeenUser) == []


@with_frozen_time()
async def test_seen_track_pm(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    event = Event(
        bot=mock_bot,
        conn=conn,
        channel="foo",
        content="foo",
        nick="bar",
        event_type=EventType.message,
        hook=MagicMock(),
    )
    res = seen.chat_tracker(event, db)
    assert res is None
    assert mock_db.get_data(seen.SeenUser) == []


@with_frozen_time()
async def test_seen_track(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    event = Event(
        bot=mock_bot,
        conn=conn,
        channel="#foo",
        content="foo",
        nick="bar",
        event_type=EventType.message,
        hook=MagicMock(),
    )
    res = seen.chat_tracker(event, db)
    assert res is None
    assert mock_db.get_data(seen.SeenUser) == [
        ("bar", 1566497676.0, "foo", "#foo", "None")
    ]


@with_frozen_time()
async def test_seen_track_update(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    nick = "bar"
    chan = "#foo"
    mock_db.add_row(
        seen.SeenUser,
        name=nick,
        time=123,
        quote="foo",
        chan=chan,
        host="foo.bar",
    )
    assert mock_db.get_data(seen.SeenUser) == [
        ("bar", 123.0, "foo", "#foo", "foo.bar")
    ]
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    event = Event(
        bot=mock_bot,
        conn=conn,
        channel=chan,
        content="foo",
        nick=nick,
        event_type=EventType.message,
        hook=MagicMock(),
    )
    res = seen.chat_tracker(event, db)
    assert res is None
    assert mock_db.get_data(seen.SeenUser) == [
        ("bar", 1566497676.0, "foo", "#foo", "None")
    ]


@with_frozen_time()
async def test_seen_track_action(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    event = Event(
        bot=mock_bot,
        conn=conn,
        channel="#foo",
        content="foo",
        nick="bar",
        event_type=EventType.action,
        hook=MagicMock(),
    )
    res = seen.chat_tracker(event, db)
    assert res is None
    assert mock_db.get_data(seen.SeenUser) == [
        ("bar", 1566497676.0, "\x01ACTION foo\x01", "#foo", "None")
    ]


@with_frozen_time()
async def test_seen_bot(mock_db: MockDB, mock_bot: MockBot) -> None:
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            content="foo",
            nick="bar",
            hook=MagicMock(),
        ),
        hook=MagicMock(),
        text=conn.nick,
        triggered_command="seen",
        cmd_prefix=".",
    )
    event.db = db
    res = wrap_hook_response(seen.seen, event)
    assert res == [("return", "You need to get your eyes checked.")]


@with_frozen_time()
async def test_seen_self(mock_db: MockDB, mock_bot: MockBot) -> None:
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "bar"
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            content="foo",
            nick=nick,
            hook=MagicMock(),
        ),
        hook=MagicMock(),
        text=nick,
        triggered_command="seen",
        cmd_prefix=".",
    )
    event.db = db
    res = wrap_hook_response(seen.seen, event)
    assert res == [("return", "Have you looked in a mirror lately?")]


@with_frozen_time()
async def test_seen_not_seen(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "bar"
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            content="foo",
            nick=nick,
            hook=MagicMock(),
        ),
        hook=MagicMock(),
        text="other",
        triggered_command="seen",
        cmd_prefix=".",
    )
    event.db = db
    res = wrap_hook_response(seen.seen, event)
    assert res == [("return", "I've never seen other talking in this channel.")]


@with_frozen_time()
async def test_seen(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    chan = "#foo"
    mock_db.add_row(
        seen.SeenUser,
        name="other",
        time=123,
        quote="foo",
        chan=chan,
        host="foo.bar",
    )

    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "bar"
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel=chan,
            content="foo",
            nick=nick,
            hook=MagicMock(),
        ),
        hook=MagicMock(),
        text="other",
        triggered_command="seen",
        cmd_prefix=".",
    )
    event.db = db
    res = wrap_hook_response(seen.seen, event)
    assert res == [
        ("return", "other was last seen 49 years and 8 months ago saying: foo")
    ]


@with_frozen_time()
async def test_seen_bad_nick(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    chan = "#foo"
    mock_db.add_row(
        seen.SeenUser,
        name="other",
        time=123,
        quote="foo",
        chan=chan,
        host="foo.bar",
    )

    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient, is_nick_valid_return=False)
    nick = "bar"
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel=chan,
            content="foo",
            nick=nick,
            hook=MagicMock(),
        ),
        hook=MagicMock(),
        text="other",
        triggered_command="seen",
        cmd_prefix=".",
    )

    event.db = db
    res = wrap_hook_response(seen.seen, event)
    assert res == [
        ("return", "I can't look up that name, its impossible to use!")
    ]


@with_frozen_time()
async def test_seen_action(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(seen.SeenUser)
    chan = "#foo"
    mock_db.add_row(
        seen.SeenUser,
        name="other",
        time=123,
        quote="\1ACTION foobar\1",
        chan=chan,
        host="foo.bar",
    )

    db = mock_db.session()
    conn = await mock_bot.build_client(MockClient)
    nick = "bar"
    event = CommandEvent(
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel=chan,
            content="foo",
            nick=nick,
            hook=MagicMock(),
        ),
        hook=MagicMock(),
        text="other",
        triggered_command="seen",
        cmd_prefix=".",
    )
    event.db = db
    res = wrap_hook_response(seen.seen, event)
    assert res == [
        (
            "return",
            "other was last seen 49 years and 8 months ago: * other foobar",
        )
    ]
