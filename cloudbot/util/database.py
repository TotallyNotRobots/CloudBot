"""
database - contains variables set by cloudbot to be easily access
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final, overload

from sqlalchemy import Column, Connection, MetaData, Table, inspect
from sqlalchemy import orm as sa_orm
from sqlalchemy.orm import (
    DeclarativeBase,
    MappedAsDataclass,
    close_all_sessions,
    scoped_session,
    sessionmaker,
)
from sqlalchemy.sql.base import ReadOnlyColumnCollection
from typing_extensions import TypeVar

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from sqlalchemy.engine.mock import MockConnection

__all__ = ("Base", "Session", "base", "configure", "metadata")


class Base(MappedAsDataclass, DeclarativeBase):
    pass


base = Base

metadata: MetaData = Base.metadata

# Used as the connection for rows which were added before the table stored the
# connection, these apply to every connection
ANY_CONNECTION: Final = ""
Session: scoped_session[sa_orm.Session] = scoped_session(
    sessionmaker(future=True)
)

# Session not scoped to a thread, more useful with context managers
make_session: sessionmaker[sa_orm.Session] = sessionmaker(future=True)


def configure(bind: Engine | None = None) -> None:
    close_all_sessions()
    Session.remove()
    Session.configure(bind=bind)
    make_session.configure(bind=bind)


_T = TypeVar("_T", bound=ReadOnlyColumnCollection[str, Column[Any]])


@overload
def get_table(table: Table[_T]) -> Table[_T]: ...
@overload
def get_table(table: type[Base]) -> Table[Any]: ...


def get_table(table: Table[_T] | type[Base]) -> Table[Any] | Table[_T]:
    if not isinstance(table, Table):
        inspector = inspect(table)
        local_table = inspector.local_table
        if not isinstance(local_table, Table):
            raise TypeError(f"Can't get Table from {table.__name__}")

        return local_table

    return table


def create_table(
    table: Table | type[Base],
    engine: Engine | Connection | MockConnection,
    checkfirst: bool | None = None,
) -> None:
    tbl = get_table(table)
    if checkfirst is not None:
        tbl.create(engine, checkfirst=checkfirst)
    else:
        tbl.create(engine)
