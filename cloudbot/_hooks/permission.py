from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, TypeAlias, overload

from typing_extensions import ParamSpec, TypeVar, Unpack, override

from cloudbot._hooks.base import (
    FuncHook,
    HookDecorator,
    HookFunc,
    HookKwargs,
    HookType,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from cloudbot.typedefs import AsyncCallable

__all__ = ["PermissionFuncHook", "permission"]

_P = ParamSpec("_P")

Return: TypeAlias = bool
_ReturnT = TypeVar("_ReturnT", bound=Return)


class PermissionFuncHook(FuncHook[HookKwargs, Return]):
    def __init__(self, func: HookFunc[Return]) -> None:
        super().__init__(func)
        self.perms: set[str] = set()

    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.PERMISSION

    def add_hook(self, perms: Sequence[str], kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)
        self.perms.update(perms)


@dataclass
class _PermissionDecorator(HookDecorator[HookKwargs, Return]):
    perms: tuple[str, ...]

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
        hook = PermissionFuncHook.get_or_add_hook(func)
        hook.add_hook(self.perms, self.kwargs)
        return func


def permission(
    *perms: str, **kwargs: Unpack[HookKwargs]
) -> _PermissionDecorator:
    return _PermissionDecorator(kwargs=kwargs, perms=perms)
