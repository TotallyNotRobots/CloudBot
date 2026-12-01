from __future__ import annotations

import inspect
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
from cloudbot.event import Event

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable

__all__ = ["SieveFuncHook", "sieve"]

_P = ParamSpec("_P")

Return: TypeAlias = Event | None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class SieveFuncHook(FuncHook[HookKwargs, Return]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.SIEVE

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


@dataclass
class _SieveDecorator(HookDecorator[HookKwargs, Return]):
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
        if len(inspect.signature(func).parameters) != 3:
            raise ValueError(
                "Sieve hook has incorrect argument count. Needs params: bot, input, plugin"
            )

        hook = SieveFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


@overload
@deprecated(
    "Bare decorators are deprecated, use @sieve() instead of @sieve",
    category=DeprecationWarning,
)
def sieve(
    param: AsyncCallable[_P, _ReturnT], /
) -> AsyncCallable[_P, _ReturnT]: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @sieve() instead of @sieve",
    category=DeprecationWarning,
)
def sieve(param: Callable[_P, _ReturnT], /) -> Callable[_P, _ReturnT]: ...


@overload
def sieve(**kwargs: Unpack[HookKwargs]) -> _SieveDecorator: ...


def sieve(
    param: AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | None = None,
    /,
    **kwargs: Unpack[HookKwargs],
) -> _SieveDecorator | AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT]:
    """External sieve decorator. Can be used directly as a decorator, or with args to return a decorator"""

    if callable(param):
        hook_warn()
        return _SieveDecorator(kwargs=kwargs)(param)

    return _SieveDecorator(kwargs=kwargs)
