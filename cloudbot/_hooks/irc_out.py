from __future__ import annotations

from typing import TYPE_CHECKING, ParamSpec, TypeVar, overload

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

__all__ = ["IrcOutFuncHook", "irc_out"]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class IrcOutFuncHook(FuncHook[HookKwargs]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.IRC_OUT

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


class _IrcOutDecorator(HookDecorator[HookKwargs]):
    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
        hook = IrcOutFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


@overload
def irc_out(**kwargs: Unpack[HookKwargs]) -> _IrcOutDecorator: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @irc_out() instead of @irc_out",
    category=DeprecationWarning,
)
def irc_out(param: Callable[_P, _T], /) -> Callable[_P, _T]: ...


def irc_out(
    param: Callable[_P, _T] | None = None, /, **kwargs: Unpack[HookKwargs]
) -> Callable[_P, _T] | _IrcOutDecorator:
    if callable(param):
        hook_warn()
        return _IrcOutDecorator(kwargs=kwargs)(param)

    return _IrcOutDecorator(kwargs=kwargs)
