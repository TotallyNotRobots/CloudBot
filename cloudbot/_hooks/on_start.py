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

__all__ = ["OnStartFuncHook", "on_start"]

_P = ParamSpec("_P")

Return: TypeAlias = None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class OnStartFuncHook(FuncHook[HookKwargs, Return]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.ON_START

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


@dataclass
class _OnStartDecorator(HookDecorator[HookKwargs, Return]):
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
        hook = OnStartFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


@overload
def on_start(**kwargs: Unpack[HookKwargs]) -> _OnStartDecorator: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @on_start() instead of @on_start",
    category=DeprecationWarning,
)
def on_start(
    param: AsyncCallable[_P, _ReturnT], /
) -> AsyncCallable[_P, _ReturnT]: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @on_start() instead of @on_start",
    category=DeprecationWarning,
)
def on_start(param: Callable[_P, _ReturnT], /) -> Callable[_P, _ReturnT]: ...


def on_start(
    param: AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | None = None,
    /,
    **kwargs: Unpack[HookKwargs],
) -> AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | _OnStartDecorator:
    """External on_start decorator. Can be used directly as a decorator, or with args to return a decorator"""

    if callable(param):
        hook_warn()
        return _OnStartDecorator(kwargs=kwargs)(param)

    return _OnStartDecorator(kwargs=kwargs)
