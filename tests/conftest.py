from __future__ import annotations

import asyncio
import datetime as dt
import importlib
import logging
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import freezegun
import pytest
import pytest_asyncio
from freezegun.api import (
    FrozenDateTimeFactory,
    StepTickTimeFactory,
    TickingDateTimeFactory,
)
from responses import RequestsMock
from sqlalchemy import orm as sa_orm

import cloudbot
from cloudbot.bot import bot_instance
from tests.util.mock_bot import (
    CloudBotLogCaptureFixture,
    MockApiKeys,
    MockBot,
    MockBotArgs,
    MockBotFactory,
)
from tests.util.mock_db import MockDB

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator
    from pathlib import Path

    from typing_extensions import Unpack

    from tests.util import PatchImportModule, PatchImportReload


@pytest.fixture
def temp_metadata() -> Generator[None]:
    new_base = sa_orm.declarative_base()
    with (
        patch("cloudbot.util.database.Base", new=new_base),
        patch("cloudbot.util.database.base", new=new_base),
        patch("cloudbot.util.database.metadata", new=new_base.metadata),
    ):
        yield


@pytest.fixture
def tmp_logs(tmp_path: Path) -> None:
    cloudbot._setup(tmp_path)


@pytest.fixture
def caplog_bot(caplog: pytest.LogCaptureFixture) -> CloudBotLogCaptureFixture:
    caplog.set_level(logging.WARNING, "asyncio")
    caplog.set_level(logging.WARNING, "alembic")
    caplog.set_level(0, "cloudbot")
    caplog.set_level(0, "plugins")
    caplog.set_level(0)
    logging.getLogger("cloudbot").propagate = True
    return caplog


@pytest.fixture
def patch_import_module() -> Generator[PatchImportModule]:
    with patch.object(importlib, "import_module") as mocked:
        yield mocked


@pytest.fixture
def patch_import_reload() -> Generator[PatchImportReload]:
    with patch.object(importlib, "reload") as mocked:
        yield mocked


@pytest.fixture
def mock_db(tmp_path: Path) -> Generator[MockDB]:
    with MockDB(
        f"sqlite:///{tmp_path / 'database.db'!s}"
    ).configure_global() as db:
        yield db


@pytest.fixture
def mock_bot_factory(
    tmp_path: Path, mock_db: MockDB
) -> Generator[MockBotFactory]:
    instances: list[MockBot] = []

    def _factory(**kwargs: Unpack[MockBotArgs]) -> MockBot:
        loop = kwargs.get("loop")
        if loop is None:
            loop = asyncio.get_running_loop()

        base_dir = kwargs.get("base_dir")
        if base_dir is None:
            base_dir = tmp_path

        db = kwargs.get("db")
        if db is None:
            db = mock_db

        _bot = MockBot(
            loop=loop, base_dir=base_dir, db=db, config=kwargs.get("config")
        )
        bot_instance.set(_bot)
        instances.append(_bot)
        return _bot

    try:
        yield _factory
    finally:
        for b in instances:
            b.close()


@pytest_asyncio.fixture()
async def mock_bot(mock_bot_factory: MockBotFactory) -> AsyncGenerator[MockBot]:
    yield mock_bot_factory()


@pytest.fixture(autouse=True)
def mock_requests() -> Generator[RequestsMock]:
    with RequestsMock() as reqs:
        yield reqs


@pytest.fixture
def freeze_time() -> Generator[FrozenDateTimeFactory]:
    # Make sure some randomness in the time doesn't break a test
    ts = dt.datetime(2019, 8, 22, 18, 14, 36)
    with freezegun.freeze_time(ts, tz_offset=-5) as ft:
        if isinstance(ft, (StepTickTimeFactory, TickingDateTimeFactory)):
            raise TypeError(f"freeze_time returned the wrong type: {type(ft)}")

        yield ft


@pytest.fixture
def mock_api_keys(mock_bot: MockBot) -> MockApiKeys:
    get_api_key = MagicMock()
    get_api_key.return_value = "APIKEY"
    # pyrefly: ignore[method-assign]
    mock_bot.config_manager.get_api_key = get_api_key
    return mock_bot


@pytest.fixture(autouse=True)
def unset_bot() -> Generator[None]:
    try:
        yield
    finally:
        bot_instance.set(None)


@pytest.fixture
def mock_feedparse() -> Generator[MagicMock]:
    with patch("feedparser.parse") as mock:
        yield mock
