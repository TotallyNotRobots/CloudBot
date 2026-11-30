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

__all__ = ["OnStartFuncHook", "on_start"]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class OnStartFuncHook(FuncHook[HookKwargs]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.ON_START

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


@dataclass
class _OnStartDecorator(HookDecorator[HookKwargs]):
    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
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
def on_start(param: Callable[_P, _T], /) -> Callable[_P, _T]: ...


def on_start(
    param: Callable[_P, _T] | None = None, /, **kwargs: Unpack[HookKwargs]
) -> Callable[_P, _T] | _OnStartDecorator:
    """External on_start decorator. Can be used directly as a decorator, or with args to return a decorator"""

    if callable(param):
        hook_warn()
        return _OnStartDecorator(kwargs=kwargs)(param)

    return _OnStartDecorator(kwargs=kwargs)
