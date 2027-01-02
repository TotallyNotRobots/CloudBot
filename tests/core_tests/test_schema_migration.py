from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import alembic
import alembic.config
import pytest
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, event, inspect, text
from sqlalchemy.pool import Pool

from cloudbot.db import db_init, get_db_version, get_schema_version
from cloudbot.util import database
from tests.util.mock_db import MockDB

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.util.mock_bot import MockBot, MockBotFactory


async def test_empty_init(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(
        db=mock_db,
        base_dir=Path.cwd(),
        config={
            "connections": [
                {
                    "type": "irc",
                    "name": "foobar",
                    "nick": "TestBot",
                    "channels": [],
                    "connection": {"server": "irc.example.com"},
                }
            ],
            "upgrade_schema": True,
        },
    )

    # Load all remaining unloaded plugins
    mock_bot.plugin_manager.get_plugin_tables(mock_bot.plugin_dir, reload=False)
    assert len(database.metadata.tables) > 10
    assert db_init(mock_bot)


async def test_init_no_upgrade(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    caplog_bot: pytest.LogCaptureFixture,
) -> None:
    mock_bot = mock_bot_factory(
        db=mock_db,
        base_dir=Path.cwd(),
        config={
            "connections": [
                {
                    "type": "irc",
                    "name": "foobar",
                    "nick": "TestBot",
                    "channels": [],
                    "connection": {"server": "irc.example.com"},
                }
            ]
        },
    )

    # Load all remaining unloaded plugins
    mock_bot.plugin_manager.get_plugin_tables(mock_bot.plugin_dir, reload=False)
    assert len(database.metadata.tables) > 10
    assert not db_init(mock_bot)
    assert caplog_bot.record_tuples == [
        (
            "cloudbot",
            50,
            "Database schema is out of date and auto-updating is disabled! Use "
            '`alembic upgrade heads` or set `"upgrade_schema": true` in the '
            "config. NOTE: ALWAYS take a backup of the database before upgrading!",
        )
    ]


@pytest.mark.parametrize("upgrade_schema", [True, False])
async def test_init_closes_connections(
    mock_db: MockDB, mock_bot_factory: MockBotFactory, upgrade_schema: bool
) -> None:
    """The bot created for the checks shouldn't leave any connections open"""
    bot = mock_bot_factory(
        db=mock_db,
        base_dir=Path.cwd(),
        config={"upgrade_schema": upgrade_schema},
    )
    opened: list[object] = []
    closed: list[object] = []

    def on_connect(dbapi_conn: object, _record: object) -> None:
        opened.append(dbapi_conn)

    def on_close(dbapi_conn: object, _record: object) -> None:
        closed.append(dbapi_conn)

    # The engines are created by `db_init`, so this has to apply to all of them
    event.listen(Pool, "connect", on_connect)
    event.listen(Pool, "close", on_close)
    try:
        with patch("cloudbot.db.CloudBot", return_value=bot):
            assert db_init() is upgrade_schema
    finally:
        event.remove(Pool, "connect", on_connect)
        event.remove(Pool, "close", on_close)

    assert opened
    assert closed == opened


@pytest.mark.usefixtures("caplog_bot")
async def test_get_db_version(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(
        db=mock_db,
        base_dir=Path.cwd(),
        config={
            "connections": [
                {
                    "type": "irc",
                    "name": "foobar",
                    "nick": "TestBot",
                    "channels": [],
                    "connection": {"server": "irc.example.com"},
                }
            ]
        },
    )

    # Load all remaining unloaded plugins
    mock_bot.plugin_manager.get_plugin_tables(mock_bot.plugin_dir, reload=False)
    cfg = alembic.config.Config(
        "alembic.ini", "pyproject.toml", attributes={"bot": mock_bot}
    )
    assert get_db_version(cfg) == ""


@pytest.mark.usefixtures("caplog_bot")
async def test_get_schema_version(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    original_cwd = Path.cwd().resolve()
    mock_bot = mock_bot_factory(
        db=mock_db,
        base_dir=Path.cwd(),
        config={
            "connections": [
                {
                    "type": "irc",
                    "name": "foobar",
                    "nick": "TestBot",
                    "channels": [],
                    "connection": {"server": "irc.example.com"},
                }
            ]
        },
    )

    # Load all remaining unloaded plugins
    mock_bot.plugin_manager.get_plugin_tables(mock_bot.plugin_dir, reload=False)
    cfg = alembic.config.Config(
        Path.cwd() / "alembic.ini",
        Path.cwd() / "pyproject.toml",
        attributes={"bot": mock_bot},
    )
    assert Path.cwd().resolve() == original_cwd
    assert get_schema_version(cfg) != ""


class TestDatabaseMove:
    """Test the checks done before moving data between databases"""

    @pytest.fixture
    def old_db(self, tmp_path: Path) -> Generator[MockDB]:
        with MockDB(f"sqlite:///{tmp_path / 'old.db'!s}") as db:
            yield db

    @staticmethod
    def add_table(engine: Engine) -> None:
        with engine.begin() as conn:
            conn.execute(text("create table some_data(a varchar)"))
            conn.execute(text("insert into some_data values ('foo')"))

    @staticmethod
    def stamp(engine: Engine, revision: str = "heads") -> None:
        cfg = alembic.config.Config("alembic.ini", "pyproject.toml")
        with engine.begin() as conn:
            MigrationContext.configure(conn).stamp(
                ScriptDirectory.from_config(cfg), revision
            )

    @staticmethod
    def get_bot(
        factory: MockBotFactory,
        mock_db: MockDB,
        old_db: MockDB,
        *,
        migrate_db: bool = True,
        upgrade_schema: bool = True,
    ) -> MockBot:
        return factory(
            db=mock_db,
            base_dir=Path.cwd(),
            config={
                "old_database": str(old_db.engine.url),
                "migrate_db": migrate_db,
                "upgrade_schema": upgrade_schema,
            },
        )

    @staticmethod
    def get_errors(caplog: pytest.LogCaptureFixture) -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if record.levelname == "CRITICAL"
        ]

    @pytest.mark.parametrize("revision", [None, "263108d18172"])
    @pytest.mark.parametrize("upgrade_schema", [True, False])
    async def test_old_database_outdated(
        self,
        mock_db: MockDB,
        old_db: MockDB,
        mock_bot_factory: MockBotFactory,
        caplog_bot: pytest.LogCaptureFixture,
        revision: str | None,
        upgrade_schema: bool,
    ) -> None:
        self.add_table(old_db.engine)
        if revision:
            self.stamp(old_db.engine, revision)

        bot = self.get_bot(
            mock_bot_factory, mock_db, old_db, upgrade_schema=upgrade_schema
        )

        assert not db_init(bot)
        [error] = self.get_errors(caplog_bot)
        assert 'the schema of "old_database" is out of date' in error
        # Neither database should be changed
        assert inspect(mock_db.engine).get_table_names() == []
        with old_db.engine.connect() as conn:
            rows = conn.execute(text("select * from some_data")).fetchall()

        assert rows == [("foo",)]

    @pytest.mark.parametrize("revision", [None, "263108d18172", "heads"])
    async def test_target_not_empty(
        self,
        mock_db: MockDB,
        old_db: MockDB,
        mock_bot_factory: MockBotFactory,
        caplog_bot: pytest.LogCaptureFixture,
        revision: str | None,
    ) -> None:
        self.add_table(old_db.engine)
        self.stamp(old_db.engine)
        self.add_table(mock_db.engine)
        if revision:
            self.stamp(mock_db.engine, revision)

        tables = inspect(mock_db.engine).get_table_names()
        bot = self.get_bot(mock_bot_factory, mock_db, old_db)

        assert not db_init(bot)
        [error] = self.get_errors(caplog_bot)
        assert 'the target "database" is not empty' in error
        assert inspect(mock_db.engine).get_table_names() == tables

    async def test_target_table_without_rows(
        self, mock_db: MockDB, old_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        with mock_db.engine.begin() as conn:
            conn.execute(text("create table some_data(a varchar)"))

        assert not db_init(self.get_bot(mock_bot_factory, mock_db, old_db))

    async def test_all_errors_reported(
        self,
        mock_db: MockDB,
        old_db: MockDB,
        mock_bot_factory: MockBotFactory,
        caplog_bot: pytest.LogCaptureFixture,
    ) -> None:
        self.add_table(old_db.engine)
        self.add_table(mock_db.engine)
        bot = self.get_bot(mock_bot_factory, mock_db, old_db)

        assert not db_init(bot)
        assert len(self.get_errors(caplog_bot)) == 2

    @pytest.mark.parametrize("target_stamped", [True, False])
    async def test_allowed(
        self,
        mock_db: MockDB,
        old_db: MockDB,
        mock_bot_factory: MockBotFactory,
        target_stamped: bool,
    ) -> None:
        """An empty target may have already been stamped by alembic"""
        self.add_table(old_db.engine)
        self.stamp(old_db.engine)
        if target_stamped:
            self.stamp(mock_db.engine)

        assert db_init(self.get_bot(mock_bot_factory, mock_db, old_db))

    async def test_move_disabled(
        self, mock_db: MockDB, old_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        self.add_table(old_db.engine)
        self.add_table(mock_db.engine)
        bot = self.get_bot(mock_bot_factory, mock_db, old_db, migrate_db=False)

        assert db_init(bot)
