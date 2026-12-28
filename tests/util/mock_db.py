from __future__ import annotations

from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, Self

import pytest
from sqlalchemy import Engine, RowMapping, Table, create_engine, insert, select
from sqlalchemy import orm as sa_orm
from sqlalchemy.orm import close_all_sessions, scoped_session, sessionmaker

from cloudbot.util import database
from cloudbot.util.database import Base, Session, create_table, get_table

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from types import TracebackType

    from sqlalchemy.engine.row import Row


class MockDB(AbstractContextManager):
    def __init__(
        self, path: str = "sqlite:///:memory:", force_session: bool = False
    ) -> None:
        self.engine: Engine = create_engine(path, future=True)
        if force_session:
            self.session: scoped_session[sa_orm.Session] = scoped_session(
                sessionmaker(bind=self.engine, future=True)
            )
        else:
            self.session = Session

        self._configure_global: bool = False

    def configure_global(self) -> Self:
        self._configure_global = True
        return self

    def __enter__(self) -> Self:
        if self._configure_global:
            database.configure(self.engine)

        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._configure_global:
            database.configure()

        self.close()

    def create_table(self, table: Table | type[Base]) -> None:
        create_table(table, self.engine, checkfirst=True)

    def close(self) -> None:
        self.session.remove()
        close_all_sessions()
        self.engine.dispose()

    def get_data(self, table: Table | type[Base]) -> Sequence[Row[Any]]:
        return self.session().execute(select(get_table(table))).fetchall()

    def get_data_mappings(
        self, table: Table | type[Base]
    ) -> Sequence[RowMapping]:
        return (
            self.session()
            .execute(select(get_table(table)))
            .mappings()
            .fetchall()
        )

    def add_row(self, table: Table | type[Base], /, **data: Any) -> None:
        self.session().execute(insert(table).values(data))
        self.session().commit()

    def load_data(
        self, table: Table | type[Base], data: list[dict[str, Any]]
    ) -> None:
        with self.session() as session, session.begin():
            for item in data:
                session.execute(insert(table).values(item))

    def add(self, instance: Base) -> None:
        with self.session() as session:
            session.add(instance)
            session.commit()

    def add_all(self, instances: Iterable[Base]) -> None:
        with self.session() as session:
            session.add_all(instances)
            session.commit()


def with_mock_db() -> pytest.MarkDecorator:
    """
    Use the mock DB setup for the decorated test
    """
    return pytest.mark.usefixtures("mock_db")
