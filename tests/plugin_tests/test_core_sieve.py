from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest

from cloudbot.config import AclConfig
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


async def test_rate_limit_command(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="foobarconn")

    hook = MagicMock()
    hook.type = HookType.COMMAND
    event = CommandEvent(
        text="bar",
        cmd_prefix=".",
        triggered_command="foo",
        hook=hook,
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    for _ in range(3):
        res = core_sieve.rate_limit(event.bot, event, event.hook)
        assert res is event

    res = core_sieve.rate_limit(event.bot, event, event.hook)
    assert res is None


async def test_rate_limit_regex(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="foobarconn")

    hook = MagicMock()
    hook.type = HookType.REGEX
    event = RegexEvent(
        hook=hook,
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
        match=MagicMock(),
    )
    for _ in range(3):
        res = core_sieve.rate_limit(event.bot, event, event.hook)
        assert res is event

    res = core_sieve.rate_limit(event.bot, event, event.hook)
    assert res is None


async def test_rate_limit_regex_strict(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="foobarconn")
    conn.config.ratelimit.strict = False

    hook = MagicMock()
    hook.type = HookType.REGEX
    event = RegexEvent(
        hook=hook,
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
        match=MagicMock(),
    )
    for _ in range(3):
        res = core_sieve.rate_limit(event.bot, event, event.hook)
        assert res is event

    res = core_sieve.rate_limit(event.bot, event, event.hook)
    assert res is None


async def test_rate_limit_other(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient, name="foobarconn")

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
        ({"foo": AclConfig(allow_except=["#foo"])}, False),
        ({"foo": AclConfig(deny_except=["#bar"])}, False),
        ({"foo": AclConfig(deny_except=["#foo"])}, True),
        ({"foo": AclConfig(allow_except=["#bar"])}, True),
        ({"bar": AclConfig(deny_except=["#bar"])}, True),
        ({"foo": AclConfig(allow_except=[])}, True),
        ({"foo": AclConfig(deny_except=[])}, False),
    ],
)
async def test_check_acls(
    config: dict[str, Any], allowed: bool, mock_bot: MockBot
) -> None:
    conn, event = await make_command_event(mock_bot=mock_bot)
    conn.config.acls = config
    res = core_sieve.check_acls(event.bot, event, event.hook)
    if allowed:
        assert res is event
    else:
        assert res is None


async def test_check_acls_no_chan(mock_bot: MockBot) -> None:
    _conn, event = await make_command_event(mock_bot=mock_bot, chan=None)
    assert core_sieve.check_acls(event.bot, event, event.hook) is event


async def test_permissions(mock_bot: MockBot) -> None:
    _conn, event = await make_command_event(mock_bot=mock_bot)
    event.hook.permissions = ["admin"]

    with patch.object(event, "has_permission") as perm:
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is event

        perm.return_value = False
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is None


async def test_permissions_no_perms(mock_bot: MockBot) -> None:
    _conn, event = await make_command_event(mock_bot=mock_bot)
    event.hook.permissions = []

    with patch.object(event, "has_permission") as perm:
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is event

        perm.return_value = False
        res = await core_sieve.perm_sieve(event.bot, event, event.hook)
        assert res is event


async def make_command_event(
    mock_bot: MockBot, chan: str | None = "#foo"
) -> tuple[MockClient, CommandEvent]:
    conn = await mock_bot.build_client(MockClient, name="foobarconn")

    hook = MagicMock()
    hook.type = HookType.COMMAND
    hook.function_name = "foo"
    return conn, CommandEvent(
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
            hook=MagicMock(),
        ),
    )


async def test_disabled(mock_bot: MockBot) -> None:
    conn, event = await make_command_event(mock_bot=mock_bot)
    conn.config.disabled_commands = [event.triggered_command]
    assert core_sieve.check_disabled(event.bot, event, event.hook) is None
    conn.config.disabled_commands = ["random"]
    assert core_sieve.check_disabled(event.bot, event, event.hook) is event
    conn.config.disabled_commands = []
    assert core_sieve.check_disabled(event.bot, event, event.hook) is event


def test_disabled_non_command(mock_bot: MockBot) -> None:
    event = Event(hook=MagicMock(type="ievent"), bot=mock_bot)
    assert core_sieve.check_disabled(event.bot, event, event.hook) is event
