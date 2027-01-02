from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Column, String, Table, insert, select
from sqlalchemy.exc import IntegrityError

from cloudbot.util import database
from cloudbot.util.sync_session import make_sync_session

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    import sqlalchemy.orm as sa_orm
    from sqlalchemy.ext.asyncio import AsyncSession

    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


@pytest.fixture
def table(mock_db: MockDB, temp_metadata: None) -> Table:  # noqa: ARG001
    table = Table(
        "foobar", database.metadata, Column("a", String, primary_key=True)
    )
    mock_db.create_table(table)
    return table


@pytest.fixture
async def async_db(mock_db: MockDB) -> AsyncGenerator[AsyncSession]:  # noqa: ARG001
    async with database.make_async_session() as session:
        yield session


@pytest.fixture
def db(mock_bot: MockBot, async_db: AsyncSession) -> sa_orm.Session:
    return make_sync_session(mock_bot, async_db)


class TestSharedSession:
    """The wrapper should use the connection and transaction of the async session"""

    async def test_uncommitted_rows(
        self,
        mock_bot: MockBot,
        mock_db: MockDB,
        table: Table,
        db: sa_orm.Session,
        async_db: AsyncSession,
    ) -> None:
        await mock_bot.run_in_worker_thread(
            db.execute, insert(table).values(a="foo")
        )

        res = await async_db.execute(select(table))
        assert res.all() == [("foo",)]
        assert mock_db.get_data(table) == []
        mock_db.session.remove()

        await async_db.commit()
        assert mock_db.get_data(table) == [("foo",)]

    async def test_commit(
        self,
        mock_bot: MockBot,
        mock_db: MockDB,
        table: Table,
        db: sa_orm.Session,
        async_db: AsyncSession,
    ) -> None:
        await async_db.execute(insert(table).values(a="foo"))
        await mock_bot.run_in_worker_thread(db.commit)
        assert mock_db.get_data(table) == [("foo",)]

    async def test_rollback(
        self,
        mock_bot: MockBot,
        table: Table,
        db: sa_orm.Session,
        async_db: AsyncSession,
    ) -> None:
        await async_db.execute(insert(table).values(a="foo"))
        await mock_bot.run_in_worker_thread(db.rollback)
        res = await async_db.execute(select(table))
        assert res.all() == []


class TestTransactions:
    async def test_begin_commits(
        self,
        mock_bot: MockBot,
        mock_db: MockDB,
        table: Table,
        db: sa_orm.Session,
    ) -> None:
        def run() -> None:
            with db.begin():
                db.execute(insert(table).values(a="foo"))

        await mock_bot.run_in_worker_thread(run)
        assert mock_db.get_data(table) == [("foo",)]

    async def test_begin_rolls_back_on_error(
        self,
        mock_bot: MockBot,
        mock_db: MockDB,
        table: Table,
        db: sa_orm.Session,
    ) -> None:
        def run() -> None:
            with db.begin():
                db.execute(insert(table).values(a="foo"))
                raise ValueError("test error")

        with pytest.raises(ValueError, match="test error"):
            await mock_bot.run_in_worker_thread(run)

        assert mock_db.get_data(table) == []

    async def test_nested_rollback_keeps_outer(
        self,
        mock_bot: MockBot,
        mock_db: MockDB,
        table: Table,
        db: sa_orm.Session,
    ) -> None:
        def insert_duplicate() -> None:
            with db.begin_nested():
                db.execute(insert(table).values(a="foo"))

        def run() -> None:
            db.execute(insert(table).values(a="foo"))
            with pytest.raises(IntegrityError):
                insert_duplicate()

            db.commit()

        await mock_bot.run_in_worker_thread(run)
        assert mock_db.get_data(table) == [("foo",)]

    async def test_session_context_closes(
        self,
        mock_bot: MockBot,
        mock_db: MockDB,
        table: Table,
        db: sa_orm.Session,
    ) -> None:
        def run() -> bool:
            with db as session:
                session.execute(insert(table).values(a="foo"))

            return db.in_transaction()

        assert not await mock_bot.run_in_worker_thread(run)
        assert mock_db.get_data(table) == []


class TestQuery:
    async def test_query(
        self,
        mock_bot: MockBot,
        mock_db: MockDB,
        table: Table,
        db: sa_orm.Session,
    ) -> None:
        mock_db.add_row(table, a="foo")
        mock_db.add_row(table, a="bar")

        def run() -> tuple[int, list[str]]:
            query = db.query(table.c.a)
            return query.count(), [
                row.a for row in query.order_by(table.c.a).all()
            ]

        assert await mock_bot.run_in_worker_thread(run) == (2, ["bar", "foo"])


class TestEventLoop:
    async def test_use_on_loop_errors(
        self, table: Table, db: sa_orm.Session
    ) -> None:
        with pytest.raises(RuntimeError, match="from the event loop"):
            db.execute(select(table))
