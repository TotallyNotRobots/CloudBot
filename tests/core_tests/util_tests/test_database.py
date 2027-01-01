from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import make_url

from cloudbot.util import database

if TYPE_CHECKING:
    from tests.util.mock_bot import CloudBotLogCaptureFixture
    from tests.util.mock_db import MockDB


def test_configure(mock_db: MockDB) -> None:
    database.configure()
    assert database.make_async_session().bind is None
    database.configure(mock_db.async_engine)
    assert database.make_async_session().bind is mock_db.async_engine


class TestDatabaseURL:
    @pytest.mark.parametrize(
        ("url", "sync_url", "async_url"),
        [
            (
                "sqlite:///cloudbot.db",
                "sqlite+pysqlite:///cloudbot.db",
                "sqlite+aiosqlite:///cloudbot.db",
            ),
            (
                "sqlite+aiosqlite:////data/bot.db",
                "sqlite+pysqlite:////data/bot.db",
                "sqlite+aiosqlite:////data/bot.db",
            ),
            (
                "postgresql://user:p%40ss@host:5433/bot?sslmode=require",
                "postgresql+psycopg://user:p%40ss@host:5433/bot?sslmode=require",
                "postgresql+psycopg://user:p%40ss@host:5433/bot?sslmode=require",
            ),
            (
                "postgresql+psycopg://host/bot",
                "postgresql+psycopg://host/bot",
                "postgresql+psycopg://host/bot",
            ),
        ],
    )
    def test_supported(
        self,
        url: str,
        sync_url: str,
        async_url: str,
        caplog_bot: CloudBotLogCaptureFixture,
    ) -> None:
        # Only the driver should change, including the password
        assert database.get_sync_url(url) == make_url(sync_url)
        assert database.get_async_url(url) == make_url(async_url)
        assert caplog_bot.messages == []

    def test_replaced_driver(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        url = "postgresql+psycopg2://user:secret@host/bot"
        expected = make_url("postgresql+psycopg://user:secret@host/bot")
        assert database.get_sync_url(url) == expected
        assert database.get_async_url(url) == expected
        assert (
            caplog_bot.messages
            == [
                "The psycopg2 database driver is no longer used, using psycopg instead. "
                "Change the start of the database URL to 'postgresql://' to remove this warning."
            ]
            * 2
        )

    @pytest.mark.parametrize(
        "drivername",
        ["mysql", "mysql+pymysql", "postgresql+asyncpg", "sqlite+pysqlcipher"],
    )
    def test_unsupported(self, drivername: str) -> None:
        url = f"{drivername}://user:secret@host/bot"
        for get_url in (database.get_sync_url, database.get_async_url):
            with pytest.raises(
                database.UnsupportedDatabaseError, match=re.escape(drivername)
            ) as exc:
                get_url(url)

            assert "secret" not in str(exc.value)
