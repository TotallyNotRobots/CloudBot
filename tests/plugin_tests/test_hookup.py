from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from cloudbot.util import database
from cloudbot.util.database import get_table
from cloudbot.util.textgen import TemplateConfig
from plugins import hookup, seen

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory

    from tests.util.mock_bot import MockBotFactory
    from tests.util.mock_db import MockDB


@pytest.mark.asyncio
async def test_load_data(mock_bot_factory: MockBotFactory) -> None:
    bot = mock_bot_factory(
        base_dir=Path(__file__).parent.parent.parent.resolve()
    )
    hookup.load_data(bot)
    assert hookup.data.hookups


@pytest.mark.usefixtures("temp_metadata")
def test_hookup_no_seen(mock_db: MockDB) -> None:
    hookup.data.hookups = TemplateConfig(
        templates=["{user1} : {user2}"], parts={}
    )

    db = mock_db.session()
    res = hookup.hookup(db, "#chan")
    assert res is None


@pytest.mark.usefixtures("temp_metadata")
def test_hookup_no_data(mock_db: MockDB) -> None:
    hookup.data.hookups = TemplateConfig(
        templates=["{user1} : {user2}"], parts={}
    )
    tbl = get_table(seen.SeenUser)

    database.metadata._add_table(tbl.name, tbl.schema, tbl)
    mock_db.create_table(seen.SeenUser)
    db = mock_db.session()
    res = hookup.hookup(db, "#chan")
    assert res == "something went wrong"


def test_hookup_one_user(
    mock_db: MockDB, freeze_time: FrozenDateTimeFactory
) -> None:
    hookup.data.hookups = TemplateConfig(
        templates=["{user1} : {user2}"], parts={}
    )
    tbl = get_table(seen.SeenUser)

    database.metadata._add_table(tbl.name, tbl.schema, tbl)
    mock_db.create_table(seen.SeenUser)

    mock_db.load_data(
        seen.SeenUser,
        [
            {
                "name": "testnick",
                "time": (
                    freeze_time.time_to_freeze - timedelta(hours=1)
                ).timestamp(),
                "quote": "foo bar baz",
                "chan": "#chan",
                "host": "user@host",
            }
        ],
    )

    db = mock_db.session()
    res = hookup.hookup(db, "#chan")
    assert res == "something went wrong"


def test_hookup_basic(
    mock_db: MockDB, freeze_time: FrozenDateTimeFactory
) -> None:
    hookup.data.hookups = TemplateConfig(
        templates=["{user1} : {user2}"], parts={}
    )
    tbl = get_table(seen.SeenUser)

    database.metadata._add_table(tbl.name, tbl.schema, tbl)
    mock_db.create_table(seen.SeenUser)
    mock_db.load_data(
        seen.SeenUser,
        [
            {
                "name": "testnick",
                "time": (
                    freeze_time.time_to_freeze - timedelta(hours=2)
                ).timestamp(),
                "quote": "foo bar baz",
                "chan": "#chan",
                "host": "user@host",
            },
            {
                "name": "testnick2",
                "time": (
                    freeze_time.time_to_freeze - timedelta(hours=1)
                ).timestamp(),
                "quote": "foo bar baz",
                "chan": "#chan",
                "host": "user@host",
            },
        ],
    )

    db = mock_db.session()
    random.seed(1)
    res = hookup.hookup(db, "#chan")
    assert res == "testnick2 : testnick"


def test_hookup_active_time(
    mock_db: MockDB, freeze_time: FrozenDateTimeFactory
) -> None:
    hookup.data.hookups = TemplateConfig(
        templates=["{user1} : {user2}"], parts={}
    )
    tbl = get_table(seen.SeenUser)

    database.metadata._add_table(tbl.name, tbl.schema, tbl)
    mock_db.create_table(seen.SeenUser)
    mock_db.load_data(
        seen.SeenUser,
        [
            {
                "name": "testnick",
                "time": (
                    freeze_time.time_to_freeze - timedelta(weeks=1)
                ).timestamp(),
                "quote": "foo bar baz",
                "chan": "#chan",
                "host": "user@host",
            },
            {
                "name": "testnick2",
                "time": (
                    freeze_time.time_to_freeze - timedelta(hours=1)
                ).timestamp(),
                "quote": "foo bar baz",
                "chan": "#chan",
                "host": "user@host",
            },
        ],
    )

    db = mock_db.session()
    res = hookup.hookup(db, "#chan")
    assert res == "something went wrong"
