"""
Validates all hook registrations in all plugins
"""

from __future__ import annotations

import importlib
import inspect
import re
import typing
from asyncio import AbstractEventLoop
from enum import Enum, auto
from functools import wraps
from numbers import Number
from pathlib import Path
from re import Match
from types import GenericAlias, NoneType, UnionType
from typing import Any, assert_never, get_type_hints
from unittest.mock import patch

import pytest
import typing_extensions
from irclib.parser import Message, ParamList, TagList
from sqlalchemy.orm import Session
from typing_extensions import ParamSpec, TypeVar

import cloudbot.bot
from cloudbot.bot import AbstractBot, CloudBot
from cloudbot.client import Client
from cloudbot.clients.irc import IrcClient
from cloudbot.event import (
    CapEvent,
    CommandEvent,
    Event,
    EventType,
    IrcOutEvent,
    PostHookEvent,
    RegexEvent,
)
from cloudbot.event_functions import (
    EventAction,
    EventAdminLog,
    EventAsyncCall,
    EventCheckPermission,
    EventCheckPermissions,
    EventCtcp,
    EventHasPermission,
    EventIsNickValid,
    EventMessage,
    EventNotice,
    EventNoticeDoc,
    EventReply,
)
from cloudbot.hook import (
    Action,
    CapAckFuncHook,
    CapAckReturn,
    CapAvailableFuncHook,
    CapAvailableReturn,
    CommandFuncHook,
    CommandReturn,
    ConfigFuncHook,
    ConfigReturn,
    ConnectFuncHook,
    ConnectReturn,
    EventFuncHook,
    EventReturn,
    FuncHook,
    HookKwargs,
    Hooks,
    HookType,
    IrcOutFuncHook,
    IrcOutReturn,
    OnStartFuncHook,
    OnStartReturn,
    OnStopFuncHook,
    OnStopReturn,
    PeriodicFuncHook,
    PeriodicReturn,
    PermissionFuncHook,
    PermissionReturn,
    PostHookFuncHook,
    PostHookReturn,
    RawFuncHook,
    RawReturn,
    RegexFuncHook,
    RegexReturn,
    SieveFuncHook,
    SieveReturn,
    command,
    config,
    event,
    irc_out,
    irc_raw,
    on_cap_ack,
    on_cap_available,
    on_connect,
    on_start,
    on_stop,
    periodic,
    permission,
    post_hook,
    regex,
    sieve,
)
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import (
    CapHook,
    CommandHook,
    ConfigHook,
    EventHook,
    Hook,
    IrcOutHook,
    OnCapAckHook,
    OnCapAvailableHook,
    OnConnectHook,
    OnStartHook,
    OnStopHook,
    PeriodicHook,
    PermHook,
    PostHookHook,
    RawHook,
    RegexHook,
    SieveHook,
    hook_name_to_plugin,
)
from cloudbot.typedefs import OptExcInfo
from tests.util.mock_bot import MockBot
from tests.util.mock_db import MockDB
from tests.util.mock_module import MockModule

if typing.TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from typing_extensions import TypeForm


DOC_RE = re.compile(r"^(?:[<{\[][^-]+?[>}\]][^-]+?)*?-\s.+$")
PLUGINS: list[Plugin] = []

_P = ParamSpec("_P")
_T = TypeVar("_T")


def patch_hook(wrapped: Callable[_P, _T]) -> Callable[_P, _T]:
    @wraps(wrapped)
    def _func(*args: _P.args, **kwargs: _P.kwargs) -> _T:
        _original_init = Hook.__init__

        def patch_hook_init(
            self: Hook[Any, Any],
            plugin: Plugin,
            func_hook: FuncHook[Any, Any],
            kwargs: HookKwargs,
        ) -> None:
            _original_init(self, plugin, func_hook, kwargs)
            self.func_hook = func_hook

        with patch.object(Hook, "__init__", new=patch_hook_init):
            return wrapped(*args, **kwargs)

    return _func


def gather_plugins() -> Generator[Path]:
    plugin_dir = Path("plugins")
    return plugin_dir.rglob("[!_]*.py")


@patch_hook
def load_plugin(plugin_path: Path) -> Plugin:
    path = plugin_path
    file_path = path.resolve()
    file_name = file_path.name
    # Resolve the path relative to the current directory
    plugin_path = file_path.relative_to(Path.cwd())
    title = ".".join(plugin_path.parts[1:]).rsplit(".", 1)[0]

    module_name = f"plugins.{title}"

    plugin_module = importlib.import_module(module_name)

    return Plugin(str(file_path), file_name, title, plugin_module)


def get_plugins() -> list[Plugin]:
    if not PLUGINS:
        with MockDB() as db:
            bot = MockBot(base_dir=Path.cwd(), db=db)
            cloudbot.bot.bot_instance.set(bot)
            PLUGINS.extend(map(load_plugin, gather_plugins()))
            cloudbot.bot.bot_instance.set(None)
            bot.close()

    return PLUGINS


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "hook" in metafunc.fixturenames:
        plugins = get_plugins()
        hooks = [hook for plugin in plugins for hook in plugin.hooks.get_all()]
        metafunc.parametrize(
            "hook",
            hooks,
            ids=[f"{hook.plugin.title}.{hook.function_name}" for hook in hooks],
        )


HOOK_ATTR_TYPES: dict[str, type | tuple[type, ...]] = {
    "permissions": (list, set, frozenset, tuple),
    "single_thread": bool,
    "action": Action,
    "priority": int,
    "auto_help": bool,
    "run_on_cmd": bool,
    "only_no_match": bool,
    "interval": Number,
    "initial_interval": Number,
}


@pytest.mark.parametrize(
    "text", ["- Foo", "<text> - Uses <text>", "[text] - Thing with [text]"]
)
def test_doc_re_matches(text: str) -> None:
    assert DOC_RE.match(text)


@pytest.mark.parametrize(
    "text",
    ["-- Foo", "<text> -- Uses <text>", "<text - Uses text>", "Foobar", "-Baz"],
)
def test_doc_re_no_match(text: str) -> None:
    assert not DOC_RE.match(text)


def test_hook_kwargs(hook: Hook[Any, Any]) -> None:
    assert not hook.func_hook.kwargs, (
        f"Unknown arguments '{hook.func_hook.kwargs}' "
        f"passed during registration of hook '{hook.function_name}'"
    )

    for name, types in HOOK_ATTR_TYPES.items():
        try:
            attr = getattr(hook, name)
        except AttributeError:
            continue
        else:
            assert isinstance(attr, types), (
                f"Unexpected type '{type(attr).__name__}' "
                f"for hook attribute '{name}'"
            )


def test_hook_doc(hook: Hook[Any, Any]) -> None:
    if not isinstance(hook, CommandHook):
        return

    assert hook.doc
    assert DOC_RE.match(hook.doc)
    found_blank = False
    doc = inspect.getdoc(hook.function)
    assert doc is not None
    for line in doc.strip().splitlines():
        stripped = line.strip()
        if stripped.startswith(":"):
            assert found_blank
        elif not stripped:
            found_blank = True


def test_hook_args(hook: Hook[Any, Any], mock_bot: MockBot) -> None:
    re_match = re.match(".", "a")
    assert re_match is not None
    bot = mock_bot
    base_event = Event(bot=bot, hook=hook)
    if hook.type in (
        HookType.IRC_RAW,
        HookType.PERMISSION,
        HookType.PERIODIC,
        HookType.ON_START,
        HookType.ON_STOP,
        HookType.EVENT,
        HookType.CONNECT,
    ):
        event = base_event
    elif hook.type == HookType.COMMAND:
        assert isinstance(hook, CommandHook)
        event = CommandEvent(
            base_event=base_event,
            hook=hook,
            text="",
            triggered_command="",
            cmd_prefix=".",
        )
    elif hook.type == HookType.REGEX:
        assert isinstance(hook, RegexHook)
        event = RegexEvent(base_event=base_event, hook=hook, match=re_match)
    elif hook.type.startswith("on_cap"):
        assert isinstance(hook, CapHook)
        event = CapEvent(base_event=base_event, hook=hook, cap="")
    elif hook.type == HookType.POST_HOOK:
        assert isinstance(hook, PostHookHook)
        event = PostHookEvent(base_event=base_event, hook=hook)
    elif hook.type == HookType.IRC_OUT:
        assert isinstance(hook, IrcOutHook)
        event = IrcOutEvent(base_event=base_event, line="foo", hook=hook)
    elif hook.type == HookType.SIEVE:
        return
    else:  # pragma: no cover
        assert False, f"Unhandled hook type '{hook.type}' in tests"  # noqa: PT015

    assert isinstance(event, _hook_type_to_event_type(hook.type))
    event.prepare_threaded()
    try:
        for arg in hook.required_args:
            has = hasattr(event, arg)
            assert has, f"Undefined parameter '{arg}' for hook function"
    finally:
        event.close_threaded()


EXPECTED_ANNOTATIONS: dict[str, TypeForm[Any]] = {
    "async_call": EventAsyncCall,
    "text": str,
    "is_nick_valid": EventIsNickValid,
    "notice": EventNotice,
    "admin_log": EventAdminLog,
    "check_permission": EventCheckPermission,
    "check_permissions": EventCheckPermissions,
    "has_permission": EventHasPermission,
    "launched_hook": Hook[Any, Any],
    "launched_event": Event,
    "error": OptExcInfo | None,
    "result": Any,
    "ctcp": EventCtcp,
    "notice_doc": EventNoticeDoc,
    "nick": str,
    "chan": str,
    "bot": AbstractBot,
    "match": Match[str],
    "parsed_line": Message,
    "db": Session,
    "irc_paramlist": ParamList,
    "irc_tags": TagList,
    "action": EventAction,
    "message": EventMessage,
    "reply": EventReply,
    "triggered_prefix": str,
    "target": str,
    "line": str | bytes,
    "loop": AbstractEventLoop,
    "content": str,
    "mask": str,
    "irc_command": str,
}


class AnnotationType(Enum):
    PARAM = auto()
    RETURN = auto()


def _check_type_match(
    type_: TypeForm[Any] | UnionType | None,
    spec_: TypeForm[Any] | UnionType | None,
) -> bool:
    if type_ is None:
        type_ = NoneType

    if spec_ is None:
        spec_ = NoneType

    if type_ == spec_:
        return True

    type_origin = type_
    type_args = None
    if isinstance(type_, GenericAlias):
        type_origin = typing_extensions.get_origin(type_)
        type_args = typing_extensions.get_args(type_)

    spec_origin = spec_
    spec_args: tuple[Any, ...] | None = None
    if isinstance(spec_, GenericAlias):
        spec_origin = typing_extensions.get_origin(spec_)
        spec_args = typing.get_args(spec_)

    if (
        isinstance(type_origin, type)
        and isinstance(spec_origin, type | UnionType)
        and issubclass(type_origin, spec_origin)
        and type_args == spec_args
    ):
        return True

    return False


def _is_union_subset(sub: UnionType, union: UnionType) -> bool:
    return all(
        any(_check_type_match(s, u) for u in typing.get_args(union))
        for s in typing.get_args(sub)
    )


def _match_annotation(
    actual: TypeForm[Any] | UnionType,
    expected: TypeForm[Any] | UnionType,
    annotation_type: AnnotationType,
) -> bool:
    if annotation_type is AnnotationType.PARAM:
        if isinstance(actual, UnionType):
            if any(
                _match_annotation(item, expected, annotation_type)
                for item in typing.get_args(actual)
            ):
                return True

        if _check_type_match(expected, actual):
            return True
    elif annotation_type is AnnotationType.RETURN:
        if isinstance(expected, UnionType):
            if isinstance(actual, UnionType) and _is_union_subset(
                actual, expected
            ):
                return True

            if any(
                _match_annotation(actual, item, annotation_type)
                for item in typing.get_args(expected)
            ):
                return True

        if _check_type_match(actual, expected):
            return True
    else:
        assert_never(annotation_type)

    return False


_hook_type_to_return_type = {
    HookType.CAP_ACK: CapAckReturn,
    HookType.CAP_AVAILABLE: CapAvailableReturn,
    HookType.COMMAND: CommandReturn,
    HookType.CONFIG: ConfigReturn,
    HookType.CONNECT: ConnectReturn,
    HookType.EVENT: EventReturn,
    HookType.IRC_OUT: IrcOutReturn,
    HookType.IRC_RAW: RawReturn,
    HookType.ON_START: OnStartReturn,
    HookType.ON_STOP: OnStopReturn,
    HookType.PERIODIC: PeriodicReturn,
    HookType.PERMISSION: PermissionReturn,
    HookType.POST_HOOK: PostHookReturn,
    HookType.REGEX: RegexReturn,
    HookType.SIEVE: SieveReturn,
}.__getitem__

_hook_type_to_event_type = {
    HookType.CAP_ACK: CapEvent,
    HookType.CAP_AVAILABLE: CapEvent,
    HookType.COMMAND: CommandEvent,
    HookType.CONFIG: Event,
    HookType.CONNECT: Event,
    HookType.EVENT: Event,
    HookType.IRC_OUT: IrcOutEvent,
    HookType.IRC_RAW: Event,
    HookType.ON_START: Event,
    HookType.ON_STOP: Event,
    HookType.PERIODIC: Event,
    HookType.PERMISSION: Event,
    HookType.POST_HOOK: PostHookEvent,
    HookType.REGEX: RegexEvent,
    HookType.SIEVE: Event,
}.__getitem__


def _get_return_type(hook: Hook[Any, Any]) -> TypeForm[Any] | UnionType | None:
    return _hook_type_to_return_type(hook.type)


def _get_event_type(hook: Hook[Any, Any]) -> TypeForm[Event]:
    if hook.type == HookType.COMMAND:
        return CommandEvent

    if hook.type == HookType.CAP_ACK:
        return CapEvent[CapAckReturn]

    if hook.type == HookType.CAP_AVAILABLE:
        return CapEvent[CapAvailableReturn]

    return Event


def _get_client_type(hook: Hook[Any, Any]):
    if hook.type in (
        HookType.IRC_RAW,
        HookType.IRC_OUT,
        HookType.CAP_AVAILABLE,
        HookType.CAP_ACK,
    ):
        return IrcClient

    if hook.clients and "irc" in hook.clients:
        return IrcClient

    return Client


def build_resolution_map(*targets: type) -> dict[str, type]:
    return {t.__name__: t for t in targets}


_forward_refs = build_resolution_map(
    Any,
    AbstractBot,
    AbstractEventLoop,
    Client,
    CloudBot,
    CommandEvent,
    Event,
    EventAction,
    EventAdminLog,
    EventAsyncCall,
    EventCtcp,
    EventHasPermission,
    EventIsNickValid,
    EventMessage,
    EventNotice,
    EventNoticeDoc,
    EventReply,
    Hook,
    IrcClient,
    Match,
    Message,
    ParamList,
    Session,
    TagList,
) | {"OptExcInfo": OptExcInfo}


def test_hook_annotations(hook: Hook[Any, Any]) -> None:
    if hook.type == HookType.SIEVE:
        return

    event_type = _get_event_type(hook)
    client_type = _get_client_type(hook)
    return_type = _get_return_type(hook)
    annotations = get_type_hints(hook.function, _forward_refs, _forward_refs)
    expected: dict[str, TypeForm[Any] | UnionType | None] = {
        "return": return_type,
        "conn": client_type,
        "event": event_type,
    } | EXPECTED_ANNOTATIONS

    # sig = inspect.signature(hook.function)
    # for param in sig.parameters:
    #     if param in expected:
    #         assert param in annotations, (
    #             f"Missing annotation for {param}, should match {expected[param]}"
    #         )
    func_code = hook.function.__code__

    hook_loc = f"{func_code.co_filename}:{func_code.co_firstlineno}"
    assert "return" in annotations, (
        f"Missing return type annotation ({hook_loc})"
    )
    for k, v in annotations.items():
        # if k == 'return':
        # continue
        # if k not in expected:
        #     continue
        assert k in expected, f"Unexpected parameter {k} ({hook_loc})"
        assert _match_annotation(
            v,
            expected[k],
            AnnotationType.RETURN if k == "return" else AnnotationType.PARAM,
        ), (
            f"Unexpected annotation {v} ({type(v)}) for {k}, expected {expected[k]} {type(expected[k])} ({hook_loc})"
        )


def test_coroutine_hooks(hook: Hook[Any, Any]) -> None:
    if inspect.isgeneratorfunction(hook.function):  # pragma: no cover
        assert inspect.iscoroutinefunction(hook.function), (
            "Non-coroutine generator function used for a hook. This is most likely due to incorrect ordering of the "
            "hook/coroutine decorators."
        )


def make_plugin() -> Plugin:
    plugin_dir = Path("plugins").resolve()
    file_path = plugin_dir / "test.py"
    file_name = file_path.name
    return Plugin(str(file_path), file_name, "test", MockModule(name="test"))


def get_and_wrap_hook(
    func: Callable[..., Any], hook_cls: type[FuncHook[Any, Any]]
) -> (
    CommandHook
    | ConfigHook
    | EventHook
    | IrcOutHook
    | OnCapAckHook
    | OnCapAvailableHook
    | OnConnectHook
    | OnStartHook
    | OnStopHook
    | PeriodicHook
    | PermHook
    | PostHookHook
    | RawHook
    | RegexHook
    | SieveHook
):
    func_hook = Hooks.get_from_func(func)
    assert func_hook
    c = func_hook.get(hook_cls)
    assert c
    plugin = make_plugin()

    return hook_name_to_plugin(c.type)(plugin, c)  # pyrefly: ignore[bad-argument-type]


def test_hook_kwargs_warning() -> None:
    @irc_raw("*", a=1)  # pyrefly: ignore[unexpected-keyword] # Intentionally messed up call
    def hook_func() -> None:
        pass  # pragma: no cover

    with patch("cloudbot.plugin_hooks.logger") as mocked_logger:
        get_and_wrap_hook(hook_func, RawFuncHook)
        mocked_logger.warning.assert_called_once_with(
            "Ignoring extra args %s from %s", {"a": 1}, "test:hook_func"
        )


def test_hook_catch_all() -> None:
    @irc_raw("*")
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, RawFuncHook)
    assert _hook.is_catch_all()


def test_cmd_hook_str() -> None:
    @command("test")
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, CommandFuncHook)

    assert str(_hook) == "command test from test.py"


def test_re_hook_str() -> None:
    @regex("test")
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, RegexFuncHook)

    assert str(_hook) == "regex hook_func from test.py"


def test_periodic_hook_str() -> None:
    @periodic(5)
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, PeriodicFuncHook)

    assert str(_hook) == "periodic hook (5 seconds) hook_func from test.py"


def test_raw_hook_str() -> None:
    @irc_raw("PRIVMSG")
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, RawFuncHook)

    assert str(_hook) == "irc raw hook_func (PRIVMSG) from test.py"


def test_sieve_hook_str() -> None:
    @sieve()
    def hook_func(a: Any, b: Any, c: Any) -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, SieveFuncHook)

    assert str(_hook) == "sieve hook_func from test.py"


def test_event_hook_str() -> None:
    @event(EventType.message)
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, EventFuncHook)

    assert str(_hook) == "event hook_func (EventType.message) from test.py"


def test_config_hook() -> None:
    @config()
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, ConfigFuncHook)

    assert str(_hook) == "Config hook hook_func from test.py"


def test_on_start_hook_str() -> None:
    @on_start()
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, OnStartFuncHook)

    assert str(_hook) == "on_start hook_func from test.py"


def test_on_stop_hook_str() -> None:
    @on_stop()
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, OnStopFuncHook)

    assert str(_hook) == "on_stop hook_func from test.py"


def test_cap_avail_hook_str() -> None:
    @on_cap_available("test-cap")
    def hook_func() -> bool:
        raise NotImplementedError

    _hook = get_and_wrap_hook(hook_func, CapAvailableFuncHook)

    assert str(_hook) == "on_cap_available hook_func from test.py"


def test_cap_ack_hook_str() -> None:
    @on_cap_ack("test-cap")
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, CapAckFuncHook)

    assert str(_hook) == "on_cap_ack hook_func from test.py"


def test_connect_hook_str() -> None:
    @on_connect()
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, ConnectFuncHook)

    assert str(_hook) == "on_connect hook_func from test.py"


def test_irc_out_hook_str() -> None:
    @irc_out()
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, IrcOutFuncHook)

    assert str(_hook) == "irc_out hook_func from test.py"


def test_post_hook_hook_str() -> None:
    @post_hook()
    def hook_func() -> None:
        pass  # pragma: no cover

    _hook = get_and_wrap_hook(hook_func, PostHookFuncHook)

    assert str(_hook) == "post_hook hook_func from test.py"


def test_perm_hook_str() -> None:
    @permission()
    def hook_func() -> bool:
        raise NotImplementedError

    _hook = get_and_wrap_hook(hook_func, PermissionFuncHook)

    assert str(_hook) == "perm hook hook_func from test.py"
