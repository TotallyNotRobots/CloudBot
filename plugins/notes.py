"""
Notes/todo list
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Integer,
    PrimaryKeyConstraint,
    String,
    Table,
    and_,
    func,
    insert,
    not_,
    update,
)
from sqlalchemy.sql import select

from cloudbot import hook
from cloudbot.util import database

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cloudbot.client import Client
    from cloudbot.event import Event

table = Table(
    "notes",
    database.metadata,
    Column("note_id", Integer),
    Column("connection", String),
    Column("user", String),
    Column("text", String),
    Column("priority", Integer),
    Column("deleted", Boolean),
    Column("added", DateTime),
    PrimaryKeyConstraint("note_id", "connection", "user"),
)


def where_user(server, user):
    """Generate a whereclause to match a user"""
    return and_(
        table.c.connection == server.lower(), table.c.user == user.lower()
    )


def read_all_notes(db: Session, server, user, show_deleted=False):
    query = select(table.c.note_id, table.c.text, table.c.added).where(
        where_user(server, user)
    )

    if not show_deleted:
        query = query.where(not_(table.c.deleted))

    query = query.order_by(table.c.added)
    return db.execute(query).fetchall()


def delete_all_notes(db: Session, server, user) -> None:
    query = update(table).where(where_user(server, user)).values(deleted=True)

    db.execute(query)
    db.commit()


def read_note(db: Session, server, user, note_id):
    query = (
        select(table.c.note_id, table.c.text, table.c.added)
        .where(where_user(server, user))
        .where(table.c.note_id == note_id)
    )
    return db.execute(query).fetchone()


def delete_note(db: Session, server, user, note_id) -> None:
    query = (
        update(table)
        .where(where_user(server, user))
        .where(table.c.note_id == note_id)
        .values(deleted=True)
    )
    db.execute(query)
    db.commit()


def add_note(db: Session, server, user, text: str) -> None:
    id_query = select(func.max(table.c.note_id).label("maxid")).where(
        where_user(server, user)
    )
    max_id = db.execute(id_query).scalar()

    if max_id is None:
        note_id = 1
    else:
        note_id = max_id + 1

    query = insert(table).values(
        note_id=note_id,
        connection=server,
        user=user.lower(),
        text=text,
        deleted=False,
        added=datetime.today(),
    )
    db.execute(query)
    db.commit()


def format_note(data) -> str:
    note_id, note_text, added = data

    # format timestamp
    added_string = added.strftime("%d %b, %Y")

    return f"\x02Note #{note_id}:\x02 {note_text} - \x02{added_string}\x02"


@hook.command("note", "notes", "todo")
def note(text: str, db: Session, event: Event, conn: Client) -> str | None:
    """<add|list|get|del|clear> args - manipulates your list of notes"""
    notice = event.notice
    args, cmd = parse_args(text)

    if cmd in ["add", "new"]:
        return cmd_add(args, db, event, conn)

    if cmd in ["del", "delete", "remove"]:
        return cmd_del(args, db, event, conn)

    if cmd == "clear":
        cmd_clear(db, event, conn)
        return None

    if cmd == "get":
        return cmd_get(args, db, event, conn)

    if cmd in ["share", "show"]:
        return cmd_show(args, db, event, conn)

    if cmd == "list":
        return cmd_list(db, event, conn)

    if cmd == "listall":
        return cmd_listall(db, event, conn)

    notice(f"Unknown command: {cmd}")
    return None


def parse_args(text: str):
    parts = text.split()
    if len(parts) == 1 and text.isdigit():
        cmd = "get"
        args = parts
    else:
        cmd = parts[0].lower()
        args = parts[1:]

    return args, cmd


def cmd_clear(db: Session, event: Event, conn: Client) -> None:
    # user is deleting all notes
    delete_all_notes(db, conn.name, event.nick)
    event.notice("All notes deleted!")


def cmd_listall(db: Session, event: Event, conn: Client) -> None:
    # user is getting all notes including deleted ones
    notes = read_all_notes(db, conn.name, event.nick, show_deleted=True)
    if not notes:
        event.notice("You have no notes.")
        return

    event.notice(f"All notes for {event.nick}:")
    for n in notes:
        # show the note
        text = format_note(n)
        event.notice(text)

    return


def cmd_list(db: Session, event: Event, conn: Client) -> None:
    # user is getting all notes
    notes = read_all_notes(db, conn.name, event.nick)
    if not notes:
        event.notice("You have no notes.")
        return

    event.notice(f"All notes for {event.nick}:")
    for n in notes:
        # show the note
        text = format_note(n)
        event.notice(text)

    return


def cmd_show(args, db: Session, event: Event, conn: Client):
    # user is sharing a single note
    if not args:
        event.notice("No note ID provided!")
        return None

    note_id = args[0]
    n = read_note(db, conn.name, event.nick, note_id)
    if not n:
        event.notice(f"{note_id} is not a valid note ID.")
        return None

    # show the note
    return format_note(n)


def cmd_get(args, db: Session, event: Event, conn: Client) -> None:
    # user is getting a single note
    # show the note
    if (text := cmd_show(args, db, event, conn)) is not None:
        event.notice(text)


def cmd_del(args, db: Session, event: Event, conn: Client):
    # user is deleting a note
    if not args:
        return "No note ID provided!"

    # but lets get the note first
    note_id = args[0]
    n = read_note(db, conn.name, event.nick, note_id)
    if not n:
        event.notice(f"#{note_id} is not a valid note ID.")
        return None

    # now we delete it
    delete_note(db, conn.name, event.nick, note_id)
    event.notice(f"Note #{note_id} deleted!")
    return None


def cmd_add(args, db: Session, event: Event, conn: Client):
    """user is adding a note"""
    if not args:
        return "No text provided!"

    note_text = " ".join(args)
    # add note to database
    add_note(db, conn.name, event.nick, note_text)
    event.notice("Note added!")
    return None
