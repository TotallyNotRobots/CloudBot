from __future__ import annotations

import warnings
from typing import Any

from cloudbot._hooks.base import Action as Action
from cloudbot._hooks.base import FuncHook as FuncHook
from cloudbot._hooks.base import HookFunc as HookFunc
from cloudbot._hooks.base import HookKwargs as HookKwargs
from cloudbot._hooks.base import Hooks as Hooks
from cloudbot._hooks.base import HookType as HookType
from cloudbot._hooks.base import Priority as Priority
from cloudbot._hooks.cap import CapAckFuncHook as CapAckFuncHook
from cloudbot._hooks.cap import CapAckReturn as CapAckReturn
from cloudbot._hooks.cap import CapAvailableFuncHook as CapAvailableFuncHook
from cloudbot._hooks.cap import CapAvailableReturn as CapAvailableReturn
from cloudbot._hooks.cap import CapFuncHook as CapFuncHook
from cloudbot._hooks.cap import on_cap_ack as on_cap_ack
from cloudbot._hooks.cap import on_cap_available as on_cap_available
from cloudbot._hooks.command import CommandFuncHook as CommandFuncHook
from cloudbot._hooks.command import CommandHookKwargs as CommandHookKwargs
from cloudbot._hooks.command import Return as CommandReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.command import command as command
from cloudbot._hooks.command import valid_command_re as valid_command_re
from cloudbot._hooks.config import ConfigFuncHook as ConfigFuncHook
from cloudbot._hooks.config import Return as ConfigReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.config import config as config
from cloudbot._hooks.connect import ConnectFuncHook as ConnectFuncHook
from cloudbot._hooks.connect import Return as ConnectReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.connect import on_connect as on_connect
from cloudbot._hooks.event import EventFuncHook as EventFuncHook
from cloudbot._hooks.event import Return as EventReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.event import event as event
from cloudbot._hooks.irc_out import IrcOutFuncHook as IrcOutFuncHook
from cloudbot._hooks.irc_out import Return as IrcOutReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.irc_out import irc_out as irc_out
from cloudbot._hooks.irc_raw import RawFuncHook as RawFuncHook
from cloudbot._hooks.irc_raw import Return as RawReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.irc_raw import irc_raw as irc_raw
from cloudbot._hooks.on_start import OnStartFuncHook as OnStartFuncHook
from cloudbot._hooks.on_start import Return as OnStartReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.on_start import on_start as on_start
from cloudbot._hooks.on_stop import OnStopFuncHook as OnStopFuncHook
from cloudbot._hooks.on_stop import Return as OnStopReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.on_stop import on_stop as on_stop
from cloudbot._hooks.periodic import PeriodicFuncHook as PeriodicFuncHook
from cloudbot._hooks.periodic import PeriodicHookKwargs as PeriodicHookKwargs
from cloudbot._hooks.periodic import Return as PeriodicReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.periodic import periodic as periodic
from cloudbot._hooks.permission import PermissionFuncHook as PermissionFuncHook
from cloudbot._hooks.permission import Return as PermissionReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.permission import permission as permission
from cloudbot._hooks.post_hook import PostHookFuncHook as PostHookFuncHook
from cloudbot._hooks.post_hook import Return as PostHookReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.post_hook import post_hook as post_hook
from cloudbot._hooks.regex import RegexFuncHook as RegexFuncHook
from cloudbot._hooks.regex import RegexHookKwargs as RegexHookKwargs
from cloudbot._hooks.regex import Return as RegexReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.regex import regex as regex
from cloudbot._hooks.sieve import Return as SieveReturn  # pyrefly: ignore[unused-import]
from cloudbot._hooks.sieve import SieveFuncHook as SieveFuncHook
from cloudbot._hooks.sieve import sieve as sieve
from cloudbot.event import EventType as EventType

__all__ = [
    "Action",
    "CapAckFuncHook",
    "CapAckReturn",
    "CapAvailableFuncHook",
    "CapAvailableReturn",
    "CapFuncHook",
    "command",
    "CommandFuncHook",
    "CommandHookKwargs",
    "CommandReturn",
    "config",
    "ConfigFuncHook",
    "ConfigReturn",
    "ConnectFuncHook",
    "ConnectReturn",
    "event",
    "EventFuncHook",
    "EventReturn",
    "EventType",
    "FuncHook",
    "HookFunc",
    "HookKwargs",
    "Hooks",
    "HookType",
    "irc_out",
    "irc_raw",
    "IrcOutFuncHook",
    "IrcOutReturn",
    "on_cap_ack",
    "on_cap_available",
    "on_connect",
    "on_start",
    "on_stop",
    "OnStartFuncHook",
    "OnStartReturn",
    "OnStopFuncHook",
    "OnStopReturn",
    "periodic",
    "PeriodicFuncHook",
    "PeriodicHookKwargs",
    "PeriodicReturn",
    "permission",
    "PermissionFuncHook",
    "PermissionReturn",
    "post_hook",
    "PostHookFuncHook",
    "PostHookReturn",
    "Priority",
    "RawFuncHook",
    "RawReturn",
    "regex",
    "RegexFuncHook",
    "RegexHookKwargs",
    "RegexReturn",
    "sieve",
    "SieveFuncHook",
    "SieveReturn",
    "valid_command_re",
]


_deprecated_aliases = {
    "_Hook": "FuncHook",
    "_CommandHook": "CommandFuncHook",
    "_RegexHook": "RegexFuncHook",
    "_RawHook": "RawFuncHook",
    "_PeriodicHook": "PeriodicFuncHook",
    "_EventHook": "EventFuncHook",
    "_CapHook": "CapFuncHook",
    "_PermissionHook": "PermissionFuncHook",
    "connect": "on_connect",
    "on_unload": "on_stop",
    "onload": "on_start",
}

__all__.extend(_deprecated_aliases.keys())  # noqa: PYI056  # pyright: ignore[reportUnsupportedDunderAll]


def __getattr__(name: str) -> Any:  # pyright: ignore[reportAny]
    if name in _deprecated_aliases:
        new_name = _deprecated_aliases[name]
        warnings.warn(
            f"{name} is deprecated, use {new_name} instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return globals()[new_name]  # pyright: ignore[reportAny]

    raise AttributeError(name)
