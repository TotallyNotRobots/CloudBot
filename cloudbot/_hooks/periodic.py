from __future__ import annotations

from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    NotRequired,
    ParamSpec,
    TypeAlias,
    TypeVar,
    overload,
)

from typing_extensions import Unpack, override

from cloudbot._hooks.base import (
    FuncHook,
    HookDecorator,
    HookFunc,
    HookKwargs,
    HookType,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable

__all__ = ["PeriodicHookKwargs", "PeriodicFuncHook", "periodic"]

_P = ParamSpec("_P")

Return: TypeAlias = None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class PeriodicHookKwargs(HookKwargs):
    initial_interval: NotRequired[float]


class PeriodicFuncHook(FuncHook[PeriodicHookKwargs, Return]):
    def __init__(self, function: HookFunc[Return]) -> None:
        super().__init__(function)
        self.interval = 60.0

    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.PERIODIC

    def add_hook(self, interval: float, kwargs: PeriodicHookKwargs) -> None:
        self._add_hook(kwargs)

        if interval:
            self.interval = interval


@dataclass
class _PeriodicDecorator(HookDecorator[PeriodicHookKwargs, Return]):
    interval: float

    @overload
    def __call__(
        self, func: AsyncCallable[_P, _ReturnT], /
    ) -> AsyncCallable[_P, _ReturnT]: ...
    @overload
    def __call__(
        self, func: Callable[_P, _ReturnT], /
    ) -> Callable[_P, _ReturnT]: ...

    @override
    def __call__(
        self, func: AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT], /
    ) -> AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT]:
        hook = PeriodicFuncHook.get_or_add_hook(func)
        hook.add_hook(self.interval, self.kwargs)
        return func


def periodic(
    interval: float, **kwargs: Unpack[PeriodicHookKwargs]
) -> _PeriodicDecorator:
    """External on_start decorator. Can be used directly as a decorator, or with args to return a decorator"""

    if callable(interval):
        # this decorator is being used directly, which isn't good
        raise TypeError(
            "@periodic() hook must be used as a function that returns a decorator"
        )

    # this decorator is being used as a function, so return a decorator
    return _PeriodicDecorator(interval=interval, kwargs=kwargs)
