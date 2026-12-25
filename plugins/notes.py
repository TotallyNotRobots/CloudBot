"""
Notes/todo list
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, final

from sqlalchemy import ColumnElement, Row, and_, func, not_, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from cloudbot import hook
from cloudbot.util import database

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cloudbot.client import Client
    from cloudbot.event import Event
    from cloudbot.event_functions import EventNotice


@final
class Note(database.Base, kw_only=True):
    __tablename__ = "notes"

    note_id: Mapped[int] = mapped_column(primary_key=True)
    connection: Mapped[str] = mapped_column(primary_key=True)
    user: Mapped[str] = mapped_column(primary_key=True)
    text: Mapped[str]
    deleted: Mapped[bool] = mapped_column(default=False)
    added: Mapped[datetime]


def where_user(server: str, user: str) -> ColumnElement[bool]:
    """Generate a whereclause to match a user"""
    return and_(Note.connection == server.lower(), Note.user == user.lower())


def read_all_notes(
    db: Session, server: str, user: str, show_deleted: bool = False
) -> Sequence[Row[int, str, datetime]]:
    query = select(Note.note_id, Note.text, Note.added).where(
        where_user(server, user)
    )

    if not show_deleted:
        query = query.where(not_(Note.deleted))

    query = query.order_by(Note.added)
    return db.execute(query).fetchall()


def delete_all_notes(db: Session, server: str, user: str) -> None:
    query = update(Note).where(where_user(server, user)).values(deleted=True)

    db.execute(query)
    db.commit()


def read_note(
    db: Session, server: str, user: str, note_id: int
) -> Row[int, str, datetime] | None:
    query = (
        select(Note.note_id, Note.text, Note.added)
        .where(where_user(server, user))
        .where(Note.note_id == note_id)
    )
    return db.execute(query).fetchone()


def delete_note(db: Session, server: str, user: str, note_id: int) -> None:
    query = (
        update(Note)
        .where(where_user(server, user))
        .where(Note.note_id == note_id)
        .values(deleted=True)
    )
    db.execute(query)
    db.commit()


def add_note(db: Session, server: str, user: str, text: str) -> None:
    id_query = select(func.max(Note.note_id).label("maxid")).where(
        where_user(server, user)
    )
    max_id = db.execute(id_query).scalar()

    if max_id is None:
        note_id = 1
    else:
        note_id = max_id + 1

    db.add(
        Note(
            note_id=note_id,
            connection=server.lower(),
            user=user.lower(),
            text=text,
            added=datetime.today(),
        )
    )
    db.commit()


def format_note(data: tuple[int, str, datetime]) -> str:
    note_id, note_text, added = data

    # format timestamp
    added_string = added.strftime("%d %b, %Y")

    return f"\x02Note #{note_id}:\x02 {note_text} - \x02{added_string}\x02"


@hook.command("note", "notes", "todo")
def note(
    text: str,
    db: Session,
    event: Event,
    conn: Client,
    nick: str,
    notice: EventNotice,
) -> str | None:
    """<add|list|get|del|clear> args - manipulates your list of notes"""
    args, cmd = parse_args(text)

    if cmd in ["add", "new"]:
        return cmd_add(args, db, event, conn, nick)

    if cmd in ["del", "delete", "remove"]:
        return cmd_del(args, db, event, conn, nick)

    if cmd == "clear":
        cmd_clear(db, event, conn, nick)
        return None

    if cmd == "get":
        return cmd_get(args, db, event, conn, nick)

    if cmd in ["share", "show"]:
        return cmd_show(args, db, event, conn, nick)

    if cmd == "list":
        return cmd_list(db, event, conn, nick)

    if cmd == "listall":
        return cmd_listall(db, event, conn, nick)

    notice(f"Unknown command: {cmd}")
    return None


def parse_args(text: str) -> tuple[list[str], str]:
    parts = text.split()
    if len(parts) == 1 and text.isdigit():
        cmd = "get"
        args = parts
    else:
        cmd = parts[0].lower()
        args = parts[1:]

    return args, cmd


def cmd_clear(db: Session, event: Event, conn: Client, nick: str) -> None:
    # user is deleting all notes
    delete_all_notes(db, conn.name, nick)
    event.notice("All notes deleted!")


def cmd_listall(db: Session, event: Event, conn: Client, nick: str) -> None:
    # user is getting all notes including deleted ones
    notes = read_all_notes(db, conn.name, nick, show_deleted=True)
    if not notes:
        event.notice("You have no notes.")
        return

    event.notice(f"All notes for {nick}:")
    for n in notes:
        # show the note
        text = format_note(n)
        event.notice(text)

    return


def cmd_list(db: Session, event: Event, conn: Client, nick: str) -> None:
    # user is getting all notes
    notes = read_all_notes(db, conn.name, nick)
    if not notes:
        event.notice("You have no notes.")
        return

    event.notice(f"All notes for {nick}:")
    for n in notes:
        # show the note
        text = format_note(n)
        event.notice(text)

    return


def cmd_show(
    args: list[str], db: Session, event: Event, conn: Client, nick: str
) -> str | None:
    # user is sharing a single note
    if not args:
        event.notice("No note ID provided!")
        return None

    try:
        note_id = int(args[0])
    except ValueError:
        event.notice(f"Invalid note ID: {args[0]!r}, expected a number")
        return None

    n = read_note(db, conn.name, nick, note_id)
    if not n:
        event.notice(f"{note_id} is not a valid note ID.")
        return None

    # show the note
    return format_note(n)


def cmd_get(
    args: list[str], db: Session, event: Event, conn: Client, nick: str
) -> None:
    # user is getting a single note
    # show the note
    if (text := cmd_show(args, db, event, conn, nick)) is not None:
        event.notice(text)


def cmd_del(
    args: list[str], db: Session, event: Event, conn: Client, nick: str
) -> str | None:
    # user is deleting a note
    if not args:
        return "No note ID provided!"

    # but lets get the note first
    try:
        note_id = int(args[0])
    except ValueError:
        event.notice(f"Invalid note ID: {args[0]!r}, expected a number")
        return None

    n = read_note(db, conn.name, nick, note_id)
    if not n:
        event.notice(f"#{note_id} is not a valid note ID.")
        return None

    # now we delete it
    delete_note(db, conn.name, nick, note_id)
    event.notice(f"Note #{note_id} deleted!")
    return None


def cmd_add(
    args: list[str], db: Session, event: Event, conn: Client, nick: str
) -> str | None:
    """user is adding a note"""
    if not args:
        return "No text provided!"

    note_text = " ".join(args)
    # add note to database
    add_note(db, conn.name, nick, note_text)
    event.notice("Note added!")
    return None
