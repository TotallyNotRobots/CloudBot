from __future__ import annotations

import datetime as dt
from copy import deepcopy
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

from cloudbot.event import CommandEvent, Event
from plugins import notes
from tests.util import with_frozen_time, wrap_hook_response_async
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


@with_frozen_time()
async def test_note_add(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    nick = "bar"
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="add foo",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "Note added!"))
    ]
    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == [
        (1, conn.name, nick, "foo", False, dt.datetime.today())
    ]


@with_frozen_time()
async def test_note_add_multiple(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="add foo",
        triggered_command="note",
        cmd_prefix=".",
    )
    cmd_event1 = CommandEvent(
        base_event=event,
        hook=hook,
        text="add foo1",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "Note added!"))
    ]
    assert await wrap_hook_response_async(notes.note, cmd_event1) == [
        ("notice_or_pm", ("bar", "Note added!"))
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == [
        (1, "test", "bar", "foo", False, dt.datetime.today()),
        (2, "test", "bar", "foo1", False, dt.datetime.today()),
    ]


@with_frozen_time()
async def test_note_del(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    nick = "bar"
    initial_data: list[dict[str, Any]] = [
        {
            "note_id": 1,
            "connection": conn.name,
            "user": nick,
            "text": "testing",
            "added": dt.datetime.today(),
        }
    ]

    mock_db.load_data(notes.Note, deepcopy(initial_data))
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="del 1",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "Note #1 deleted!"))
    ]
    assert conn.mock_calls == []
    expected_data = deepcopy(initial_data)
    expected_data[0]["deleted"] = True
    expected_data[0]["added"] = dt.datetime.today()
    assert mock_db.get_data_mappings(notes.Note) == expected_data


@pytest.mark.parametrize("alias", ["del", "delete", "remove"])
@with_frozen_time()
async def test_note_del_non_numeric(
    mock_db: MockDB, mock_bot: MockBot, alias: str
) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    nick = "bar"
    initial_data: list[dict[str, Any]] = [
        {
            "note_id": 1,
            "connection": conn.name,
            "user": nick,
            "text": "testing",
            "added": dt.datetime.today(),
        }
    ]

    mock_db.load_data(notes.Note, deepcopy(initial_data))
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text=f"{alias} abc",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "Invalid note ID: 'abc', expected a number"))
    ]
    assert conn.mock_calls == []
    expected_data = deepcopy(initial_data)
    expected_data[0]["deleted"] = False
    assert mock_db.get_data_mappings(notes.Note) == expected_data


@with_frozen_time()
async def test_note_del_no_text(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="del",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("return", "No note ID provided!")
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == [
        (1, conn.name, nick, "testing", False, dt.datetime.today())
    ]


@with_frozen_time()
async def test_note_get(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="get 1",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        (
            "notice_or_pm",
            ("bar", "\x02Note #1:\x02 testing - \x0222 Aug, 2019\x02"),
        )
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == [
        (1, conn.name, nick, "testing", False, dt.datetime.today())
    ]


@with_frozen_time()
async def test_note_get_non_numeric(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="get abc",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "Invalid note ID: 'abc', expected a number"))
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == [
        (1, conn.name, nick, "testing", False, dt.datetime.today())
    ]


@with_frozen_time()
async def test_note_get_no_id(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="get",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "No note ID provided!"))
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == [
        (1, conn.name, nick, "testing", False, dt.datetime.today())
    ]


@with_frozen_time()
async def test_note_get_bad_id(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="2",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "2 is not a valid note ID."))
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_show_no_id(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="show",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "No note ID provided!"))
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_show_bad_id(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="show 2",
        triggered_command="note",
        cmd_prefix=".",
    )

    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "2 is not a valid note ID."))
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_share(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="share 1",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("return", "\x02Note #1:\x02 testing - \x0222 Aug, 2019\x02")
    ]

    assert conn.mock_calls == []


@pytest.mark.parametrize("alias", ["del", "delete", "remove"])
@with_frozen_time()
async def test_note_share_non_numeric(
    mock_db: MockDB, mock_bot: MockBot, alias: str
) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text=f"{alias} abc",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "Invalid note ID: 'abc', expected a number"))
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_bad_cmd(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="foo",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "Unknown command: foo"))
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == []


@with_frozen_time()
async def test_note_list(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    notes.add_note(db, conn.name, nick, "testing1")
    notes.add_note(db, conn.name, nick, "testing2")
    notes.delete_note(db, conn.name, nick, 2)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="list",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "All notes for bar:")),
        (
            "notice_or_pm",
            ("bar", "\x02Note #1:\x02 testing - \x0222 Aug, 2019\x02"),
        ),
        (
            "notice_or_pm",
            ("bar", "\x02Note #3:\x02 testing2 - \x0222 Aug, 2019\x02"),
        ),
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_listall(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    nick = "bar"
    notes.add_note(db, conn.name, nick, "testing")
    notes.add_note(db, conn.name, nick, "testing1")
    notes.add_note(db, conn.name, nick, "testing2")
    notes.delete_note(db, conn.name, nick, 2)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="listall",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "All notes for bar:")),
        (
            "notice_or_pm",
            ("bar", "\x02Note #1:\x02 testing - \x0222 Aug, 2019\x02"),
        ),
        (
            "notice_or_pm",
            ("bar", "\x02Note #2:\x02 testing1 - \x0222 Aug, 2019\x02"),
        ),
        (
            "notice_or_pm",
            ("bar", "\x02Note #3:\x02 testing2 - \x0222 Aug, 2019\x02"),
        ),
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_list_no_notes(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick="bar")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="list",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "You have no notes."))
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_listall_no_notes(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    nick = "bar"
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="listall",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "You have no notes."))
    ]

    assert conn.mock_calls == []


@with_frozen_time()
async def test_note_clear(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    db = mock_db.session()
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    nick = "bar"
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick=nick)
    notes.add_note(db, conn.name, nick, "testing")
    notes.add_note(db, conn.name, nick, "testing1")
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="clear",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "All notes deleted!"))
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == [
        (1, conn.name, nick, "testing", True, dt.datetime.today()),
        (2, conn.name, nick, "testing1", True, dt.datetime.today()),
    ]


@with_frozen_time()
async def test_note_del_no_note(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    nick = "bar"
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="del 1",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("notice_or_pm", ("bar", "#1 is not a valid note ID."))
    ]

    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == []


@with_frozen_time()
async def test_note_add_no_text(mock_db: MockDB, mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="test")
    mock_db.create_table(notes.Note)
    hook = MagicMock(required_args=["db"])
    nick = "bar"
    event = Event(hook=hook, bot=mock_bot, conn=conn, nick=nick)
    cmd_event = CommandEvent(
        base_event=event,
        hook=hook,
        text="add",
        triggered_command="note",
        cmd_prefix=".",
    )
    assert await wrap_hook_response_async(notes.note, cmd_event) == [
        ("return", "No text provided!")
    ]
    assert conn.mock_calls == []
    assert mock_db.get_data(notes.Note) == []
