from __future__ import annotations

from dataclasses import dataclass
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

__all__ = ["ConnectFuncHook", "on_connect"]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class ConnectFuncHook(FuncHook[HookKwargs]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.CONNECT

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


@dataclass
class _ConnectDecorator(HookDecorator[HookKwargs]):
    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
        hook = ConnectFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


@overload
def on_connect(**kwargs: Unpack[HookKwargs]) -> _ConnectDecorator: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @on_connect() instead of @on_connect",
    category=DeprecationWarning,
)
def on_connect(param: Callable[_P, _T], /) -> Callable[_P, _T]: ...


def on_connect(
    param: Callable[_P, _T] | None = None, /, **kwargs: Unpack[HookKwargs]
) -> Callable[_P, _T] | _ConnectDecorator:
    if callable(param):
        hook_warn()
        return _ConnectDecorator(kwargs)(param)

    return _ConnectDecorator(kwargs)
