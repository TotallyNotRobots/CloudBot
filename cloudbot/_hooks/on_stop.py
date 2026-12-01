from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ParamSpec, TypeAlias, TypeVar, overload

from typing_extensions import Unpack, deprecated, override

from cloudbot._hooks.base import (
    FuncHook,
    HookDecorator,
    HookKwargs,
    HookType,
    hook_warn,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable

__all__ = ["OnStopFuncHook", "on_stop"]

_P = ParamSpec("_P")

Return: TypeAlias = None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class OnStopFuncHook(FuncHook[HookKwargs, Return]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.ON_STOP

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


@dataclass
class _OnStopDecorator(HookDecorator[HookKwargs, Return]):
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
        hook = OnStopFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


@overload
def on_stop(**kwargs: Unpack[HookKwargs]) -> _OnStopDecorator: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @on_stop() instead of @on_stop",
    category=DeprecationWarning,
)
def on_stop(
    param: AsyncCallable[_P, _ReturnT], /
) -> AsyncCallable[_P, _ReturnT]: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @on_stop() instead of @on_stop",
    category=DeprecationWarning,
)
def on_stop(param: Callable[_P, _ReturnT], /) -> Callable[_P, _ReturnT]: ...


def on_stop(
    param: AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | None = None,
    /,
    **kwargs: Unpack[HookKwargs],
) -> AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | _OnStopDecorator:
    """External on_stop decorator. Can be used directly as a decorator, or with args to return a decorator"""

    if callable(param):
        hook_warn()
        return _OnStopDecorator(kwargs=kwargs)(param)

    return _OnStopDecorator(kwargs=kwargs)
