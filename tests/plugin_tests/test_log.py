from __future__ import annotations

import datetime as dt
import os
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest

from cloudbot.clients import irc
from cloudbot.event import Event
from plugins.core import log
from tests.util import with_temp_logs
from tests.util.mock_irc_client import MockIrcClient

if TYPE_CHECKING:
    from collections.abc import Generator

    from freezegun.api import FrozenDateTimeFactory

    from tests.util.mock_bot import MockBot


@pytest.fixture(autouse=True)
def clear_caches() -> Generator[None]:
    log.close_logs()
    yield
    log.close_logs()


@with_temp_logs()
def test_get_log_stream(freeze_time: FrozenDateTimeFactory) -> None:
    res = log.get_log_stream("foo", "bar")
    assert res.writable()
    assert log.stream_cache == {("foo", "bar"): (res.name, res)}

    freeze_time.tick(dt.timedelta(days=1))
    res1 = log.get_log_stream("foo", "bar")
    assert res1.writable()
    assert log.stream_cache == {("foo", "bar"): (res1.name, res1)}
    assert res1 is not res


@with_temp_logs()
def test_get_raw_log_stream(freeze_time: FrozenDateTimeFactory) -> None:
    res = log.get_raw_log_stream("foo")
    assert res.writable()
    assert log.raw_cache == {"foo": (res.name, res)}
    freeze_time.tick(dt.timedelta(days=1))
    res1 = log.get_raw_log_stream("foo")
    assert res1.writable()
    assert log.raw_cache == {"foo": (res1.name, res1)}
    assert res1 is not res


async def test_log_irc_join(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    conn.bot.settings.logging.file_log = True
    proto = irc._IrcProtocol(conn)
    incoming_event = proto.parse_line("@a=b;c=d :nick!user@mask JOIN #chan")
    event = Event.from_incoming_event(
        incoming_event=incoming_event, hook=MagicMock()
    )
    expected = "[testconn:#chan] -!- nick [user@mask] has joined"
    with patch.object(log, "get_log_stream") as mocked:
        log.log(event, conn)
        assert mocked.mock_calls == [
            call("testconn", "#chan"),
            call().write(f"{expected}{os.linesep}"),
            call().flush(),
        ]


async def test_log_file_log_disabled(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    conn.bot.settings.logging.file_log = False
    proto = irc._IrcProtocol(conn)
    incoming_event = proto.parse_line("@a=b;c=d :nick!user@mask JOIN #chan")
    event = Event.from_incoming_event(
        incoming_event=incoming_event, hook=MagicMock()
    )
    with patch.object(log, "get_log_stream") as mocked:
        log.log(event, conn)
        assert mocked.mock_calls == []


def parse_event(conn: MockIrcClient, line: str) -> Event:
    return Event.from_incoming_event(
        incoming_event=irc._IrcProtocol(conn).parse_line(line), hook=MagicMock()
    )


class TestRawLog:
    line = ":nick!user@mask JOIN #chan"

    async def test_enabled(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        conn.bot.settings.logging.raw_file_log = True
        event = parse_event(conn, self.line)
        with patch.object(log, "get_raw_log_stream") as mocked:
            log.log_raw(event, conn)

        assert mocked.mock_calls == [
            call("testconn"),
            call().write(f"{self.line}{os.linesep}"),
            call().flush(),
        ]

    async def test_disabled(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        conn.bot.settings.logging.raw_file_log = False
        event = parse_event(conn, self.line)
        with patch.object(log, "get_raw_log_stream") as mocked:
            log.log_raw(event, conn)

        assert mocked.mock_calls == []


class TestConsoleLog:
    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            (
                ":nick!user@mask PRIVMSG #chan :Hello \x02there",
                "[testconn:#chan] <nick> Hello there",
            ),
            (
                ":nick!user@mask TOPIC #chan :New topic",
                "[testconn:#chan] -!- nick has changed the topic to: New topic",
            ),
            (
                ":irc.example.com 001 TestBot :Welcome",
                "[testconn] :irc.example.com 001 TestBot :Welcome",
            ),
        ],
    )
    async def test_logged(
        self, mock_bot: MockBot, line: str, expected: str
    ) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        event = parse_event(conn, line)
        with patch.object(log, "logger") as mocked:
            await log.console_log(event, conn)

        assert mocked.mock_calls == [call.info(expected)]

    async def test_ignored(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        event = parse_event(conn, "PING :irc.example.com")
        with patch.object(log, "logger") as mocked:
            await log.console_log(event, conn)

        assert mocked.mock_calls == []
