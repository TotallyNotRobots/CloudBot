from __future__ import annotations

import logging
from time import time
from typing import TYPE_CHECKING, Any

from cloudbot import hook
from cloudbot.hook import HookType
from cloudbot.util.tokenbucket import TokenBucket

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event import CommandEvent, Event
    from cloudbot.plugin_hooks import Hook

ready = False
buckets: dict[str, TokenBucket] = {}
logger = logging.getLogger("cloudbot")


@hook.periodic(600)
def task_clear() -> None:
    for uid, _bucket in buckets.copy().items():
        if (time() - _bucket.timestamp) > 600:
            del buckets[uid]


@hook.sieve()
def check_acls(
    bot: AbstractBot,  # pyrefly: ignore[unused-parameter]  # noqa: ARG001
    event: Event,
    _hook: Hook[Any, Any],
) -> Event | None:
    """
    Handle config ACLs
    """
    if event.chan is None or event.conn is None:
        return event

    conn = event.conn

    # check acls

    if (acl := conn.config.acls.get(_hook.function_name)) is not None:
        chan = event.chan.lower()
        if (allowlist := acl.deny_except) is not None:
            allowed_channels = list(map(str.lower, allowlist))
            if chan not in allowed_channels:
                return None

        if (denylist := acl.allow_except) is not None:
            denied_channels = list(map(str.lower, denylist))
            if chan in denied_channels:
                return None

    return event


@hook.sieve()
async def perm_sieve(
    bot: AbstractBot,  # pyrefly: ignore[unused-parameter]  # noqa: ARG001
    event: Event,
    _hook: Hook[Any, Any],
) -> Event | None:
    """check permissions"""
    allowed_permissions = _hook.permissions
    if allowed_permissions:
        allowed = False
        for perm in allowed_permissions:
            if await event.check_permission(perm):
                allowed = True
                break

        if not allowed:
            event.notice("Sorry, you are not allowed to use this command.")
            return None

    return event


@hook.sieve()
def check_disabled(
    bot: AbstractBot,  # pyrefly: ignore[unused-parameter]  # noqa: ARG001
    event: CommandEvent,
    _hook: Hook[Any, Any],
) -> Event | None:
    """
    check disabled_commands
    """
    conn = event.conn
    if _hook.type == HookType.COMMAND and conn is not None:
        disabled_commands = conn.config.disabled_commands
        if event.triggered_command in disabled_commands:
            return None

    return event


@hook.sieve()
def rate_limit(
    bot: AbstractBot,  # pyrefly: ignore[unused-parameter]  # noqa: ARG001
    event: Event,
    _hook: Hook[Any, Any],
) -> Event | None:
    """
    Handle rate limiting certain hooks
    """
    conn = event.conn
    # check command spam tokens
    if _hook.type in (HookType.COMMAND, HookType.REGEX) and conn is not None:
        uid = f"{conn.name}!{event.chan}!{event.nick}".lower()

        config = conn.config.ratelimit
        tokens = config.tokens
        restore_rate = config.restore_rate
        message_cost = config.message_cost
        strict = config.strict

        try:
            bucket = buckets[uid]
        except KeyError:
            buckets[uid] = bucket = TokenBucket(tokens, restore_rate)

        if not bucket.consume(message_cost):
            logger.info(
                "[%s|sieve] Refused command from %s. Entity had %s tokens, needed %s.",
                conn.name,
                uid,
                bucket.tokens,
                message_cost,
            )
            if strict:
                # bad person loses all tokens
                bucket.empty()

            return None

    return event
