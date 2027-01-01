"""
database - contains variables set by cloudbot to be easily access
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, overload

from sqlalchemy import (
    URL,
    Column,
    Connection,
    MetaData,
    Table,
    inspect,
    make_url,
)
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

logger = logging.getLogger("cloudbot")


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


class UnsupportedDatabaseError(ValueError):
    """The database or driver in a database URL isn't supported"""

    def __init__(self, drivername: str) -> None:
        # Only include the driver, the URL may contain a password
        super().__init__(
            f"Unsupported database {drivername!r}, only SQLite (sqlite://) and PostgreSQL (postgresql://) are supported"
        )
        self.drivername: str = drivername


@dataclass(frozen=True, kw_only=True)
class Drivers:
    """The drivers used to connect to a type of database"""

    sync_driver: str
    async_driver: str
    replaced: tuple[str, ...] = ()
    """Drivers which were supported in the past, URLs with these still work"""


DATABASE_DRIVERS: Final[dict[str, Drivers]] = {
    "sqlite": Drivers(sync_driver="pysqlite", async_driver="aiosqlite"),
    "postgresql": Drivers(
        sync_driver="psycopg", async_driver="psycopg", replaced=("psycopg2",)
    ),
}


def _get_drivers(url: URL) -> Drivers:
    """Get the drivers for a URL, checking any driver which it asks for"""
    backend, _, driver = url.drivername.partition("+")
    drivers = DATABASE_DRIVERS.get(backend)
    if drivers is None:
        raise UnsupportedDatabaseError(url.drivername)

    if driver in drivers.replaced:
        logger.warning(
            "The %s database driver is no longer used, using %s instead. Change the start of the database URL to '%s://' to remove this warning.",
            driver,
            drivers.sync_driver,
            backend,
        )
    elif driver and driver not in (drivers.sync_driver, drivers.async_driver):
        raise UnsupportedDatabaseError(url.drivername)

    return drivers


def get_sync_url(url: str | URL) -> URL:
    """Get the URL to use for a sync engine, which should only be used during startup"""
    url = make_url(url)
    drivers = _get_drivers(url)
    return url.set(drivername=f"{url.get_backend_name()}+{drivers.sync_driver}")


def get_async_url(url: str | URL) -> URL:
    """Get the URL to use for an async engine"""
    url = make_url(url)
    drivers = _get_drivers(url)
    return url.set(
        drivername=f"{url.get_backend_name()}+{drivers.async_driver}"
    )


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
