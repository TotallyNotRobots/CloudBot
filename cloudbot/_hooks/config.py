from __future__ import annotations

from typing import TYPE_CHECKING, TypeAlias, overload

from typing_extensions import ParamSpec, TypeVar, Unpack, override

from cloudbot._hooks.base import FuncHook, HookDecorator, HookKwargs, HookType

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable

__all__ = ["ConfigFuncHook", "config"]

_P = ParamSpec("_P")

Return: TypeAlias = None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class ConfigFuncHook(FuncHook[HookKwargs, Return]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.CONFIG

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


class _ConfigDecorator(HookDecorator[HookKwargs, Return]):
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
        hook = ConfigFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


def config(**kwargs: Unpack[HookKwargs]) -> _ConfigDecorator:
    return _ConfigDecorator(kwargs=kwargs)
