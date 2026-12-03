from __future__ import annotations

import warnings
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from copy import copy, deepcopy
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum, unique
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    Literal,
    NotRequired,
    Self,
    TypedDict,
    cast,
    overload,
)

from typing_extensions import ParamSpec, TypeVar

from cloudbot.typedefs import AsyncCallable
from cloudbot.util import HOOK_ATTR

if TYPE_CHECKING:
    import asyncio

__all__ = ["HookFunc", "Priority", "Action", "HookKwargs"]

_HookReturnT = TypeVar("_HookReturnT")

HookFunc = AsyncCallable[..., _HookReturnT] | Callable[..., _HookReturnT]


@unique
class Priority(IntEnum):
    # Reversed to maintain compatibility with sieve hooks numeric priority
    LOWEST = 127
    LOW = 63
    NORMAL = 0
    HIGH = -64
    HIGHEST = -128


@unique
class Action(Enum):
    """Defines the action to take after executing a hook"""

    # Once this hook executes, no other hook of that type should run
    HALTTYPE = 0
    # Once this hook executes, No other hook should run
    HALTALL = 1
    # Normal execution of all hooks
    CONTINUE = 2


class HookKwargs(TypedDict):
    permissions: NotRequired[list[str]]
    singlethread: NotRequired[bool]
    action: NotRequired[Action]
    priority: NotRequired[Priority | int]
    do_sieve: NotRequired[bool]
    lock: NotRequired[asyncio.Lock]
    clients: NotRequired[list[str] | str]


_KwargsT = TypeVar("_KwargsT", bound=HookKwargs)


class HookType(StrEnum):
    COMMAND = "command"
    REGEX = "regex"
    SIEVE = "sieve"
    IRC_RAW = "irc_raw"
    PERIODIC = "periodic"
    CONFIG = "config"
    ON_START = "on_start"
    ON_STOP = "on_stop"
    EVENT = "event"
    PERMISSION = "perm_check"
    POST_HOOK = "post_hook"
    CONNECT = "on_connect"
    IRC_OUT = "irc_out"
    CAP_AVAILABLE = "on_cap_available"
    CAP_ACK = "on_cap_ack"


_HookT = TypeVar("_HookT", bound="FuncHook[Any, Any]")


@dataclass
class Hooks:
    _hooks: dict[HookType, FuncHook[Any, Any]] = field(default_factory=dict)

    def get_types(self) -> list[HookType]:
        return list(self._hooks.keys())

    def get(self, hook_cls: type[_HookT]) -> _HookT | None:
        return cast("_HookT", self._hooks.get(hook_cls.get_type()))

    def set(self, hook: FuncHook[Any, Any]) -> None:
        self._hooks[hook.type] = hook

    @classmethod
    def ensure_present(cls, func: HookFunc[Any]) -> Self:
        try:
            out = getattr(func, HOOK_ATTR)  # pyright: ignore[reportAny]
        except AttributeError:
            out = cls()
            setattr(func, HOOK_ATTR, out)
            return out
        else:
            if not isinstance(out, cls):
                raise TypeError(
                    f"Found unexpected type in {HOOK_ATTR}: {type(out)}"  # pyright: ignore[reportAny]
                )

            return out

    def items(self) -> Iterable[tuple[HookType, FuncHook[Any, Any]]]:
        return self._hooks.items()

    @classmethod
    def get_from_func(cls, func: HookFunc[Any]) -> Self | None:
        try:
            out = getattr(func, HOOK_ATTR)  # pyright: ignore[reportAny]
        except AttributeError:
            return None

        if hasattr(func, f"_not_{HOOK_ATTR}"):
            # Found a weird object that always returns true for hasattr(), ignore it
            return None

        if not isinstance(out, cls):
            raise TypeError(
                f"Found unexpected type in {HOOK_ATTR}: {type(out)}"  # pyright: ignore[reportAny]
            )

        return out

    @classmethod
    def pop_from_func(cls, func: HookFunc[Any]) -> Self | None:
        out = cls.get_from_func(func)
        if out is not None:
            delattr(func, HOOK_ATTR)

        return out


class FuncHook(ABC, Generic[_KwargsT, _HookReturnT]):
    def __init__(self, function: HookFunc[_HookReturnT]) -> None:
        self.function: HookFunc[_HookReturnT] = function
        self.kwargs: _KwargsT | None = None

    def copy(self) -> Self:
        out = copy(self)
        out.kwargs = deepcopy(self.kwargs)
        return out

    @classmethod
    @abstractmethod
    def get_type(cls) -> HookType:
        raise NotImplementedError

    @classmethod
    @overload
    def get_hook(
        cls, func: HookFunc[_HookReturnT], *, raise_on_missing: Literal[True]
    ) -> Self: ...

    @classmethod
    @overload
    def get_hook(
        cls,
        func: HookFunc[_HookReturnT],
        *,
        raise_on_missing: Literal[False] = False,
    ) -> Self | None: ...

    @classmethod
    def get_hook(
        cls, func: HookFunc[_HookReturnT], *, raise_on_missing: bool = False
    ) -> Self | None:
        if (hooks := Hooks.get_from_func(func)) is not None:
            hook = hooks.get(cls)
            if hook is not None:
                return hook

        if raise_on_missing:
            raise ValueError(f"Missing hook for {cls.get_type()}")

        return None

    @classmethod
    def get_or_add_hook(cls, func: HookFunc[_HookReturnT]) -> Self:
        hooks = Hooks.ensure_present(func)
        hook: Self | None = hooks.get(cls)
        if hook is not None:
            return hook

        new_hook: Self = cls(func)
        hooks.set(new_hook)
        return new_hook

    @property
    def type(self) -> HookType:
        return self.get_type()

    def _add_hook(self, kwargs: _KwargsT) -> None:
        # update kwargs, overwriting duplicates
        if self.kwargs is None:
            self.kwargs = copy(kwargs)
        else:
            self.kwargs.update(kwargs)


_P = ParamSpec("_P")
_T = TypeVar("_T")


@dataclass
class HookDecorator(ABC, Generic[_KwargsT, _T]):
    kwargs: _KwargsT

    @overload
    def __call__(
        self, func: AsyncCallable[_P, _T], /
    ) -> AsyncCallable[_P, _T]: ...
    @overload
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]: ...

    @abstractmethod
    def __call__(
        self, func: AsyncCallable[_P, _T] | Callable[_P, _T], /
    ) -> AsyncCallable[_P, _T] | Callable[_P, _T]:
        raise NotImplementedError


def hook_warn() -> None:
    warnings.warn(
        "Direct decorators are deprecated", DeprecationWarning, stacklevel=3
    )
