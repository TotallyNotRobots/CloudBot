from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cloudbot import hook
from cloudbot.event import CommandEvent
from cloudbot.hook import HookType, Priority
from cloudbot.plugin_hooks import CommandHook, Hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event import Event


@hook.sieve(priority=Priority.LOWEST)
def cmd_autohelp(bot: AbstractBot, event: Event, _hook: Hook[Any, Any]):  # pyrefly: ignore[unused-parameter, unannotated-return]  # noqa: ARG001
    if (
        isinstance(_hook, CommandHook)
        and _hook.auto_help
        and isinstance(event, CommandEvent)
        and not event.text
        and _hook.doc is not None
    ):
        event.notice_doc()
        return None

    return event


@hook.post_hook(priority=Priority.LOWEST)
def do_reply(result, error, launched_event, launched_hook) -> None:
    if launched_hook.type not in (
        HookType.COMMAND,
        HookType.REGEX,
        HookType.EVENT,
    ):
        return

    if error is None and result is not None:
        if isinstance(result, (list, tuple)):
            # if there are multiple items in the response, return them on multiple lines
            launched_event.reply(*result)
        else:
            launched_event.reply(result)
