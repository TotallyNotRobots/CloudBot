from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from cloudbot.event import CommandEvent, Event, RegexEvent
from cloudbot.hook import HookType
from cloudbot.util.tokenbucket import TokenBucket
from plugins.core import core_sieve
from tests.util import with_frozen_time
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.util.mock_bot import MockBot


@pytest.fixture(autouse=True)
def reset_buckets() -> Iterator[None]:
    """
    Clear bucket data after a test
    """
    try:
        yield
    finally:
        core_sieve.buckets.clear()


def test_rate_limit_command() -> None:
    conn = MagicMock()
    conn.name = "foobarconn"
    conn.config = {}
    conn.bot = MagicMock()

    hook = MagicMock()
    hook.type = HookType.COMMAND
    event = CommandEvent(
        text="bar",
        cmd_prefix=".",
        triggered_command="foo",
        hook=hook,
        base_event=Event(
            bot=conn.bot, conn=conn, channel="#foo", nick="foobaruser"
        ),
    )
    for _ in range(3):
        res = core_sieve.rate_limit(event.bot, event, event.hook)
        assert res is event

    res = core_sieve.rate_limit(event.bot, event, event.hook)
    assert res is None


def test_rate_limit_regex() -> None:
    conn = MagicMock()
    conn.name = "foobarconn"
    conn.config = {}
    conn.bot = MagicMock()

    hook = MagicMock()
    hook.type = HookType.REGEX
    event = RegexEvent(
        hook=hook,
        base_event=Event(
            bot=conn.bot, conn=conn, channel="#foo", nick="foobaruser"
        ),
        match=MagicMock(),
    )
    for _ in range(3):
        res = core_sieve.rate_limit(event.bot, event, event.hook)
        assert res is event

    res = core_sieve.rate_limit(event.bot, event, event.hook)
    assert res is None


def test_rate_limit_regex_strict() -> None:
    conn = MagicMock()
    conn.name = "foobarconn"
    conn.config = {"ratelimit": {"strict": False}}
    conn.bot = MagicMock()

    hook = MagicMock()
    hook.type = HookType.REGEX
    event = RegexEvent(
        hook=hook,
        base_event=Event(
            bot=conn.bot, conn=conn, channel="#foo", nick="foobaruser"
        ),
        match=MagicMock(),
    )
    for _ in range(3):
        res = core_sieve.rate_limit(event.bot, event, event.hook)
        assert res is event

    res = core_sieve.rate_limit(event.bot, event, event.hook)
    assert res is None


def test_rate_limit_other() -> None:
    conn = MagicMock()
    conn.name = "foobarconn"
    conn.config = {}
    conn.bot = MagicMock()

    hook = MagicMock()
    hook.type = HookType.EVENT
    event = Event(
        hook=hook, bot=conn.bot, conn=conn, channel="#foo", nick="foobaruser"
    )
    for _ in range(3):
        res = core_sieve.rate_limit(event.bot, event, event.hook)
        assert res is event

    res = core_sieve.rate_limit(event.bot, event, event.hook)
    assert res is event


@with_frozen_time()
def test_task_clear() -> None:
    core_sieve.buckets["a"] = bucket = TokenBucket(10, 2)
    bucket.timestamp = 0
    core_sieve.buckets["b"] = TokenBucket(10, 2)
    assert len(core_sieve.buckets) == 2
    core_sieve.task_clear()
    assert len(core_sieve.buckets) == 1


@pytest.mark.parametrize(
    ("config", "allowed"),
    [
        ({"foo": {"allow-except": ["#foo"]}}, False),
        ({"foo": {"deny-except": ["#bar"]}}, False),
        ({"foo": {"deny-except": ["#foo"]}}, True),
        ({"foo": {"allow-except": ["#bar"]}}, True),
        ({"bar": {"deny-except": ["#bar"]}}, True),
        ({"foo": {"allow-except": []}}, True),
        ({"foo": {"deny-except": []}}, False),
    ],
)
def test_check_acls(config, allowed) -> None:
    event = make_command_event()
    event.conn.config["acls"] = config
    res = core_sieve.check_acls(event.bot, event, event.hook)
    if allowed:
        assert res is event
    else:
        assert res is None


def test_check_acls_no_chan() -> None:
    event = make_command_event(chan=None)
    assert core_sieve.check_acls(event.bot, event, event.hook) is event


@pytest.mark.asyncio
async def test_permissions() -> None:
    event = make_command_event()
    event.hook.permissions = ["admin"]

    with patch.object(event, "has_permission") as perm:
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is event

        perm.return_value = False
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is None


@pytest.mark.asyncio
async def test_permissions_no_perms() -> None:
    event = make_command_event()
    event.hook.permissions = []

    with patch.object(event, "has_permission") as perm:
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is event

        perm.return_value = False
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is event


def make_command_event(chan: str | None = "#foo") -> CommandEvent:
    conn = MagicMock()
    conn.name = "foobarconn"
    conn.config = {}
    conn.bot = MagicMock()

    hook = MagicMock()
    hook.type = HookType.COMMAND
    hook.function_name = "foo"
    return CommandEvent(
        text="bar",
        cmd_prefix=".",
        triggered_command="foo",
        hook=hook,
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel=chan,
            nick="foobaruser",
            user="user",
            host="host",
        ),
    )


def test_disabled() -> None:
    event = make_command_event()
    event.conn.config["disabled_commands"] = [event.triggered_command]
    assert core_sieve.check_disabled(event.bot, event, event.hook) is None
    event.conn.config["disabled_commands"] = ["random"]
    assert core_sieve.check_disabled(event.bot, event, event.hook) is event
    event.conn.config["disabled_commands"] = []
    assert core_sieve.check_disabled(event.bot, event, event.hook) is event


def test_disabled_non_command(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    event = Event(hook=MagicMock(type="ievent"), conn=conn, bot=mock_bot)
    assert core_sieve.check_disabled(event.bot, event, event.hook) is event
