"""Tests for migrations which move existing plugin data"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import TYPE_CHECKING, Final

import alembic.command
import alembic.config
import pytest
import sqlalchemy as sa

from cloudbot.config import ConnConfig, GroupConfig
from cloudbot.permissions import Group, GroupMember, GroupPermission
from cloudbot.util.database import Base, get_table
from plugins import grab, profile, weather
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from tests.util.mock_bot import MockBotFactory
    from tests.util.mock_db import MockDB

FORMATTED_MESSAGE = "\U0001f600 \xfcber https://example.com/?q=1&b=%20 \x02bold\x02 \x0304red\x03"
ACTION = "\x01ACTION waves at everyone\x01"


@pytest.fixture
async def alembic_config(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> alembic.config.Config:
    bot = mock_bot_factory(db=mock_db, base_dir=Path.cwd())
    return alembic.config.Config(
        "alembic.ini", "pyproject.toml", attributes={"bot": bot}
    )


def get_schema(
    engine: sa.Engine, name: str
) -> tuple[list[tuple[str, str, bool]], list[str]]:
    """Get the columns and primary key of a table"""
    inspector = sa.inspect(engine)
    return (
        [
            (column["name"], str(column["type"]), column["nullable"])
            for column in inspector.get_columns(name)
        ],
        inspector.get_pk_constraint(name)["constrained_columns"],
    )


def get_model_schema(
    model: type[Base],
) -> tuple[list[tuple[str, str, bool]], list[str]]:
    """Get the schema which would be created for a new database"""
    table = get_table(model)
    engine = sa.create_engine("sqlite://")
    try:
        table.create(engine)
        return get_schema(engine, table.name)
    finally:
        engine.dispose()


class TestGrabMigration:
    revision: Final = "ab5171c8f1d3"
    previous: Final = "1dd19c045639"

    # The table definition used by the plugin before the migration
    old_table: Final = sa.Table(
        "grab",
        sa.MetaData(),
        sa.Column("name", sa.String),
        sa.Column("time", sa.String),
        sa.Column("quote", sa.String),
        sa.Column("chan", sa.String),
    )

    @pytest.fixture(autouse=True)
    def clear_cache(self) -> Generator[None]:
        grab.grab_cache.clear()
        yield
        grab.grab_cache.clear()

    def add_old_rows(
        self, mock_db: MockDB, rows: Sequence[tuple[str, float, str, str]]
    ) -> None:
        """Add rows using the same insert as the old plugin

        The time was passed as the float returned from `time.time()`
        """
        with mock_db.engine.begin() as conn:
            for name, time, quote, chan in rows:
                conn.execute(
                    sa.insert(self.old_table).values(
                        name=name, time=time, quote=quote, chan=chan
                    )
                )

    def upgrade(self, config: alembic.config.Config) -> None:
        alembic.command.stamp(config, self.previous)
        alembic.command.upgrade(config, self.revision)

    def load_cache(self, mock_db: MockDB) -> dict[str, dict[str, list[str]]]:
        with mock_db.session() as session:
            grab.load_cache(session)

        return grab.grab_cache

    @pytest.fixture
    def old_schema(self, mock_db: MockDB) -> None:
        self.old_table.create(mock_db.engine)

    @pytest.fixture
    def untyped_schema(self, mock_db: MockDB) -> None:
        """The table created by the first version of the plugin, times are stored as floats"""
        with mock_db.engine.begin() as conn:
            conn.execute(sa.text("create table grab(name, time, quote, chan)"))

    @pytest.mark.parametrize("schema", ["old_schema", "untyped_schema"])
    def test_data(
        self,
        mock_db: MockDB,
        alembic_config: alembic.config.Config,
        request: pytest.FixtureRequest,
        schema: str,
    ) -> None:
        request.getfixturevalue(schema)
        now = 1767139200.123456
        self.add_old_rows(
            mock_db,
            [
                ("linuxdaemon", now, FORMATTED_MESSAGE, "#cloudbot"),
                ("linuxdaemon", now + 1, ACTION, "#cloudbot"),
                ("linuxdaemon", 1429000000.5, "old", "#cloudbot"),
                ("[foo]^", now, FORMATTED_MESSAGE, "#cloudbot"),
                ("linuxdaemon", now, FORMATTED_MESSAGE, "##other"),
            ],
        )

        self.upgrade(alembic_config)

        assert self.load_cache(mock_db) == {
            "#cloudbot": {
                "linuxdaemon": ["old", FORMATTED_MESSAGE, ACTION],
                "[foo]^": [FORMATTED_MESSAGE],
            },
            "##other": {"linuxdaemon": [FORMATTED_MESSAGE]},
        }
        with mock_db.session() as session:
            times = session.scalars(
                sa.select(grab.Grab.time)
                .where(grab.Grab.name == "linuxdaemon")
                .where(grab.Grab.chan == "#cloudbot")
                .order_by(grab.Grab.time)
            ).all()

        # SQLite rounds the floats when storing them as text
        assert [time.timestamp() for time in times] == pytest.approx(
            [1429000000.5, now, now + 1], rel=0, abs=0.001
        )

    @pytest.mark.usefixtures("old_schema")
    def test_casefolds_and_keeps_newest_duplicate(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.add_old_rows(
            mock_db,
            [
                ("LinuxDaemon", 1429000000.5, "first", "#CloudBot"),
                ("linuxdaemon", 1429000001.5, "second", "#cloudbot"),
                ("linuxdaemon", 1429000002.5, "first", "#cloudbot"),
            ],
        )

        self.upgrade(alembic_config)

        assert mock_db.session().execute(
            sa.select(get_table(grab.Grab)).order_by(grab.Grab.time)
        ).fetchall() == [
            (
                "linuxdaemon",
                dt.datetime.fromtimestamp(1429000001.5),
                "second",
                "#cloudbot",
            ),
            (
                "linuxdaemon",
                dt.datetime.fromtimestamp(1429000002.5),
                "first",
                "#cloudbot",
            ),
        ]

    @pytest.mark.usefixtures("old_schema")
    def test_empty_table(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.upgrade(alembic_config)

        assert mock_db.get_data(grab.Grab) == []
        assert get_schema(mock_db.engine, "grab") == get_model_schema(grab.Grab)

    def test_missing_table(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.upgrade(alembic_config)
        alembic.command.downgrade(alembic_config, self.previous)

        assert not sa.inspect(mock_db.engine).has_table("grab")

    @pytest.mark.usefixtures("old_schema")
    def test_downgrade(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        old_schema = get_schema(mock_db.engine, "grab")
        rows = [
            ("linuxdaemon", 1429000000.5, FORMATTED_MESSAGE, "#cloudbot"),
            ("linuxdaemon", 1429000001.5, ACTION, "#cloudbot"),
        ]
        self.add_old_rows(mock_db, rows)
        old_data = mock_db.get_data(self.old_table)

        self.upgrade(alembic_config)
        alembic.command.downgrade(alembic_config, self.previous)

        assert get_schema(mock_db.engine, "grab") == old_schema
        assert mock_db.get_data(self.old_table) == old_data


class TestProfileMigration:
    revision: Final = "624c7e692bd7"
    previous: Final = "ab5171c8f1d3"

    # The table definition used by the plugin before the migration
    old_table: Final = sa.Table(
        "profile",
        sa.MetaData(),
        sa.Column("chan", sa.String),
        sa.Column("nick", sa.String),
        sa.Column("category", sa.String),
        sa.Column("text", sa.String),
    )

    @pytest.fixture(autouse=True)
    def clear_cache(self) -> Generator[None]:
        profile.profile_cache.clear()
        yield
        profile.profile_cache.clear()

    def add_old_rows(
        self, mock_db: MockDB, rows: Sequence[tuple[str, str, str, str]]
    ) -> None:
        """Add rows using the same insert as the old plugin"""
        with mock_db.engine.begin() as conn:
            for chan, nick, category, text in rows:
                conn.execute(
                    sa.insert(self.old_table).values(
                        chan=chan, nick=nick, category=category, text=text
                    )
                )

    def upgrade(self, config: alembic.config.Config) -> None:
        alembic.command.stamp(config, self.previous)
        alembic.command.upgrade(config, self.revision)

    def load_cache(
        self, mock_db: MockDB
    ) -> dict[str, dict[str, dict[str, str]]]:
        with mock_db.session() as session:
            profile.load_cache(session)

        return profile.profile_cache

    @pytest.fixture
    def old_schema(self, mock_db: MockDB) -> None:
        self.old_table.create(mock_db.engine)

    @pytest.mark.usefixtures("old_schema")
    def test_data(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.add_old_rows(
            mock_db,
            [
                ("#cloudbot", "linuxdaemon", "os", FORMATTED_MESSAGE),
                ("#cloudbot", "linuxdaemon", "editor", "vim  +  tmux"),
                ("#cloudbot", "[foo]^", "os", "BSD"),
                ("##other", "linuxdaemon", "os", "Debian"),
            ],
        )

        self.upgrade(alembic_config)

        assert self.load_cache(mock_db) == {
            "#cloudbot": {
                "linuxdaemon": {
                    "editor": "vim  +  tmux",
                    "os": FORMATTED_MESSAGE,
                },
                "[foo]^": {"os": "BSD"},
            },
            "##other": {"linuxdaemon": {"os": "Debian"}},
        }

    @pytest.mark.usefixtures("old_schema")
    def test_casefolds(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.add_old_rows(
            mock_db, [("#CloudBot", "LinuxDaemon", "OS", "Debian 13")]
        )

        self.upgrade(alembic_config)

        assert mock_db.get_data(profile.Profile) == [
            ("#cloudbot", "linuxdaemon", "os", "Debian 13")
        ]

    @pytest.mark.usefixtures("old_schema")
    @pytest.mark.parametrize(
        "rows",
        [
            pytest.param(
                [
                    ("#CloudBot", "LinuxDaemon", "OS", "old"),
                    ("#cloudbot", "linuxdaemon", "os", "current"),
                ],
                id="casefolded-last",
            ),
            pytest.param(
                [
                    ("#cloudbot", "linuxdaemon", "os", "current"),
                    ("#CloudBot", "LinuxDaemon", "OS", "old"),
                ],
                id="casefolded-first",
            ),
            pytest.param(
                [
                    ("#CloudBot", "LinuxDaemon", "OS", "old"),
                    ("#CloudBot", "LinuxDaemon", "os", "current"),
                ],
                id="none-casefolded",
            ),
            pytest.param(
                [
                    ("#cloudbot", "linuxdaemon", "os", "old"),
                    ("#cloudbot", "linuxdaemon", "os", "current"),
                ],
                id="identical-keys",
            ),
        ],
    )
    def test_duplicates(
        self,
        mock_db: MockDB,
        alembic_config: alembic.config.Config,
        rows: list[tuple[str, str, str, str]],
    ) -> None:
        self.add_old_rows(mock_db, rows)

        self.upgrade(alembic_config)

        assert mock_db.get_data(profile.Profile) == [
            ("#cloudbot", "linuxdaemon", "os", "current")
        ]

    @pytest.mark.usefixtures("old_schema")
    def test_empty_table(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.upgrade(alembic_config)

        assert mock_db.get_data(profile.Profile) == []
        assert get_schema(mock_db.engine, "profile") == get_model_schema(
            profile.Profile
        )

    def test_missing_table(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.upgrade(alembic_config)
        alembic.command.downgrade(alembic_config, self.previous)

        assert not sa.inspect(mock_db.engine).has_table("profile")

    @pytest.mark.usefixtures("old_schema")
    def test_downgrade(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        old_schema = get_schema(mock_db.engine, "profile")
        rows = [
            ("#cloudbot", "linuxdaemon", "editor", "vim"),
            ("#cloudbot", "linuxdaemon", "os", FORMATTED_MESSAGE),
        ]
        self.add_old_rows(mock_db, rows)

        self.upgrade(alembic_config)
        alembic.command.downgrade(alembic_config, self.previous)

        assert get_schema(mock_db.engine, "profile") == old_schema
        assert sorted(mock_db.get_data(self.old_table)) == rows


class TestWeatherMigration:
    revision: Final = "4082d6d3845c"
    previous: Final = "616fa007dc63"

    old_table: Final = sa.Table(
        "weather",
        sa.MetaData(),
        sa.Column("nick", sa.String, primary_key=True),
        sa.Column("loc", sa.String, nullable=False),
    )

    def upgrade(self, config: alembic.config.Config) -> None:
        alembic.command.stamp(config, self.previous)
        alembic.command.upgrade(config, self.revision)

    def test_data(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        """Locations are kept even if there are no connections in the config"""
        rows = [("bar", "london"), ("foo", "paris")]
        self.old_table.create(mock_db.engine)
        with mock_db.engine.begin() as conn:
            conn.execute(
                sa.insert(self.old_table),
                [{"nick": nick, "loc": loc} for nick, loc in rows],
            )

        self.upgrade(alembic_config)
        assert mock_db.session().execute(
            sa.select(
                weather.WeatherLocation.conn,
                weather.WeatherLocation.nick,
                weather.WeatherLocation.loc,
            ).order_by(weather.WeatherLocation.nick)
        ).fetchall() == [("", nick, loc) for nick, loc in rows]
        mock_db.session.remove()
        assert get_schema(mock_db.engine, "weather") == get_model_schema(
            weather.WeatherLocation
        )

        alembic.command.downgrade(alembic_config, self.previous)
        assert mock_db.get_data(self.old_table) == rows


class TestPermissionsMigration:
    revision: Final = "60f88c7765e0"
    previous: Final = "263108d18172"

    old_metadata: Final = sa.MetaData()
    old_group: Final = sa.Table(
        "perm_group",
        old_metadata,
        sa.Column("name", sa.String, primary_key=True),
        sa.Column("config", sa.Boolean),
    )
    old_perm: Final = sa.Table(
        "group_perm",
        old_metadata,
        sa.Column(
            "group_id", sa.ForeignKey("perm_group.name"), primary_key=True
        ),
        sa.Column("name", sa.String, primary_key=True),
        sa.Column("config", sa.Boolean),
    )
    old_member: Final = sa.Table(
        "group_member",
        old_metadata,
        sa.Column(
            "group_id", sa.ForeignKey("perm_group.name"), primary_key=True
        ),
        sa.Column("mask", sa.String, primary_key=True),
        sa.Column("config", sa.Boolean),
    )

    @pytest.fixture
    def upgraded(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        self.old_metadata.create_all(mock_db.engine)
        with mock_db.engine.begin() as conn:
            for table, rows in {
                self.old_group: [
                    ("admins", True),
                    ("unused", True),
                    ("custom", False),
                    ("older", None),
                ],
                self.old_perm: [
                    ("admins", "botcontrol", True),
                    ("custom", "ignore", False),
                ],
                self.old_member: [
                    ("admins", "config!*@*", True),
                    ("admins", "added!*@*", False),
                    ("unused", "config!*@*", True),
                    ("older", "older!*@*", None),
                ],
            }.items():
                for row in rows:
                    conn.execute(sa.insert(table).values(row))

        alembic.command.stamp(alembic_config, self.previous)
        alembic.command.upgrade(alembic_config, self.revision)

    @pytest.mark.usefixtures("upgraded")
    def test_data(self, mock_db: MockDB) -> None:
        """Only rows which aren't from the config are kept"""
        assert sorted(mock_db.get_data(Group)) == [
            ("", "admins", False),
            ("", "custom", False),
            ("", "older", False),
        ]
        assert mock_db.get_data(GroupPermission) == [
            ("", "custom", "ignore", False)
        ]
        assert sorted(mock_db.get_data(GroupMember)) == [
            ("", "admins", "added!*@*", False),
            ("", "older", "older!*@*", False),
        ]

    @pytest.mark.usefixtures("upgraded")
    async def test_access(
        self, mock_db: MockDB, mock_bot_factory: MockBotFactory
    ) -> None:
        """Users from the old config lose access once they are removed from the config"""
        bot = mock_bot_factory(db=mock_db)
        config = ConnConfig(
            name="net",
            nick="bot",
            permissions={
                "admins": GroupConfig(users=["new!*@*"], perms=["botcontrol"])
            },
        )
        conn = await bot.build_client(MockClient, name="net", config=config)
        perms = conn.permissions
        assert await perms.has_perm_mask("new!a@b", "botcontrol")
        assert await perms.has_perm_mask("added!a@b", "botcontrol")
        assert not await perms.has_perm_mask("config!a@b", "botcontrol")

    @pytest.mark.usefixtures("upgraded")
    def test_downgrade(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        alembic.command.downgrade(alembic_config, self.previous)
        assert sorted(mock_db.get_data(self.old_group)) == [
            ("admins", False),
            ("custom", False),
            ("older", False),
        ]
        assert sorted(mock_db.get_data(self.old_member)) == [
            ("admins", "added!*@*", False),
            ("older", "older!*@*", False),
        ]


class TestQuoteBooleanMigration:
    revision: Final = "18971030c3e0"
    previous: Final = "60f88c7765e0"

    # The table definition used by the plugin before the migration
    old_table: Final = sa.Table(
        "quote",
        sa.MetaData(),
        sa.Column("chan", sa.String(25)),
        sa.Column("nick", sa.String(25)),
        sa.Column("add_nick", sa.String(25)),
        sa.Column("msg", sa.String(500)),
        sa.Column("time", sa.REAL),
        sa.Column("deleted", sa.String(5), default=0),
        sa.PrimaryKeyConstraint("chan", "nick", "time"),
    )
    new_table: Final = sa.table(
        "new_quote",
        sa.column("chan", sa.String),
        sa.column("nick", sa.String),
        sa.column("add_nick", sa.String),
        sa.column("msg", sa.String),
        sa.column("time", sa.REAL),
        sa.column("deleted", sa.Boolean),
    )
    old_rows: Final = [
        ("#cloudbot", "foo", "bar", FORMATTED_MESSAGE, 1429000000.5, "0"),
        ("#cloudbot", "foo", "bar", ACTION, 1429000001.5, "1"),
    ]

    @pytest.fixture
    def upgraded(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        with mock_db.engine.begin() as conn:
            self.old_table.create(conn)
            conn.execute(sa.insert(self.old_table).values(self.old_rows))

        alembic.command.stamp(alembic_config, self.previous)
        alembic.command.upgrade(alembic_config, self.revision)

    @pytest.mark.usefixtures("upgraded")
    def test_data(self, mock_db: MockDB) -> None:
        with mock_db.engine.connect() as conn:
            rows = conn.execute(
                sa.select(self.new_table).order_by(self.new_table.c.time)
            ).fetchall()

        assert rows == [
            ("#cloudbot", "foo", "bar", FORMATTED_MESSAGE, 1429000000.5, False),
            ("#cloudbot", "foo", "bar", ACTION, 1429000001.5, True),
        ]
        assert not sa.inspect(mock_db.engine).has_table("quote")

    @pytest.mark.usefixtures("upgraded")
    def test_downgrade(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        alembic.command.downgrade(alembic_config, self.previous)

        assert sorted(mock_db.get_data(self.old_table)) == sorted(self.old_rows)
        assert not sa.inspect(mock_db.engine).has_table("new_quote")


class TestTellMessageIdMigration:
    revision: Final = "e31beb6a9203"
    previous: Final = "18971030c3e0"

    # The table definition used by the plugin before the migration
    old_table: Final = sa.Table(
        "tells",
        sa.MetaData(),
        sa.Column("connection", sa.String, index=True),
        sa.Column("sender", sa.String),
        sa.Column("target", sa.String, index=True),
        sa.Column("message", sa.String),
        sa.Column("is_read", sa.Boolean, default=False, index=True),
        sa.Column("time_sent", sa.DateTime),
        sa.Column("time_read", sa.DateTime),
    )
    new_table: Final = sa.table(
        "tell_messages",
        sa.column("msg_id", sa.Integer),
        sa.column("conn", sa.String),
        sa.column("sender", sa.String),
        sa.column("target", sa.String),
        sa.column("message", sa.String),
        sa.column("is_read", sa.Boolean),
        sa.column("time_sent", sa.DateTime),
        sa.column("time_read", sa.DateTime),
    )
    sent: Final = dt.datetime(2025, 11, 17, 21, 20, 53, 433195)
    read: Final = dt.datetime(2025, 11, 18, 8, 0, 1)
    old_rows: Final = [
        ("net", "foo", "bar", FORMATTED_MESSAGE, False, sent, None),
        ("net", "bar", "foo", ACTION, True, sent, read),
    ]

    @pytest.fixture
    def upgraded(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        with mock_db.engine.begin() as conn:
            self.old_table.create(conn)
            conn.execute(sa.insert(self.old_table).values(self.old_rows))

        alembic.command.stamp(alembic_config, self.previous)
        alembic.command.upgrade(alembic_config, self.revision)

    @pytest.mark.usefixtures("upgraded")
    def test_data(self, mock_db: MockDB) -> None:
        with mock_db.engine.connect() as conn:
            rows = conn.execute(
                sa.select(self.new_table).order_by(self.new_table.c.msg_id)
            ).fetchall()

        assert rows == [
            (msg_id, *row) for msg_id, row in enumerate(self.old_rows, start=1)
        ]
        assert not sa.inspect(mock_db.engine).has_table("tells")

    @pytest.mark.usefixtures("upgraded")
    def test_downgrade(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        alembic.command.downgrade(alembic_config, self.previous)

        assert mock_db.get_data(self.old_table) == self.old_rows
        assert not sa.inspect(mock_db.engine).has_table("tell_messages")


class TestChainMigration:
    revision: Final = "a1c96e5a186d"
    previous: Final = "7ddf6215d3dd"

    # The table definition used by the plugin before the migration
    old_table: Final = sa.Table(
        "chain_commands",
        sa.MetaData(),
        sa.Column("hook", sa.String),
        sa.Column("allowed", sa.Boolean, default=True),
        sa.PrimaryKeyConstraint("hook", "allowed"),
    )
    new_table: Final = sa.table(
        "chain_commands_v2",
        sa.column("hook", sa.String),
        sa.column("allowed", sa.Boolean),
    )
    rows: Final = [("admin_bot.say", False), ("utility.reverse", True)]

    @pytest.fixture
    def upgraded(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        with mock_db.engine.begin() as conn:
            self.old_table.create(conn)
            conn.execute(sa.insert(self.old_table).values(self.rows))

        alembic.command.stamp(alembic_config, self.previous)
        alembic.command.upgrade(alembic_config, self.revision)

    @pytest.mark.usefixtures("upgraded")
    def test_data(self, mock_db: MockDB) -> None:
        with mock_db.engine.connect() as conn:
            rows = conn.execute(
                sa.select(self.new_table).order_by(self.new_table.c.hook)
            ).fetchall()

        assert rows == self.rows
        assert not sa.inspect(mock_db.engine).has_table("chain_commands")

    @pytest.mark.usefixtures("upgraded")
    def test_downgrade(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        alembic.command.downgrade(alembic_config, self.previous)

        assert sorted(mock_db.get_data(self.old_table)) == self.rows
        assert not sa.inspect(mock_db.engine).has_table("chain_commands_v2")


class TestMultipleMigrations:
    """Test moving the data of several plugins in a single upgrade"""

    previous: Final = TestQuoteBooleanMigration.previous
    revision: Final = TestChainMigration.revision

    def test_round_trip(
        self, mock_db: MockDB, alembic_config: alembic.config.Config
    ) -> None:
        data: list[tuple[sa.Table, Sequence[tuple[object, ...]]]] = [
            (
                TestQuoteBooleanMigration.old_table,
                TestQuoteBooleanMigration.old_rows,
            ),
            (
                TestTellMessageIdMigration.old_table,
                TestTellMessageIdMigration.old_rows,
            ),
            (TestChainMigration.old_table, TestChainMigration.rows),
        ]
        with mock_db.engine.begin() as conn:
            for table, rows in data:
                table.create(conn)
                conn.execute(sa.insert(table).values(rows))

        alembic.command.stamp(alembic_config, self.previous)
        alembic.command.upgrade(alembic_config, self.revision)

        inspector = sa.inspect(mock_db.engine)
        for table, _ in data:
            assert not inspector.has_table(table.name)

        alembic.command.downgrade(alembic_config, self.previous)

        for table, rows in data:
            assert sorted(mock_db.get_data(table)) == sorted(rows)
