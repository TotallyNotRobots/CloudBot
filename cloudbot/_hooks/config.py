from __future__ import annotations

from typing import TYPE_CHECKING, ParamSpec, TypeVar

from typing_extensions import Unpack, override

from cloudbot._hooks.base import FuncHook, HookDecorator, HookKwargs, HookType

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["ConfigFuncHook", "config"]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class ConfigFuncHook(FuncHook[HookKwargs]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.CONFIG

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


class _ConfigDecorator(HookDecorator[HookKwargs]):
    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
        hook = ConfigFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


def config(**kwargs: Unpack[HookKwargs]) -> _ConfigDecorator:
    return _ConfigDecorator(kwargs=kwargs)
