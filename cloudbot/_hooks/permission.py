from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ParamSpec, TypeVar

from typing_extensions import Unpack, override

from cloudbot._hooks.base import (
    FuncHook,
    HookDecorator,
    HookFunc,
    HookKwargs,
    HookType,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

__all__ = ["PermissionFuncHook", "permission"]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class PermissionFuncHook(FuncHook[HookKwargs]):
    def __init__(self, func: HookFunc) -> None:
        super().__init__(func)
        self.perms = set[str]()

    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.PERMISSION

    def add_hook(self, perms: Sequence[str], kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)
        self.perms.update(perms)


@dataclass
class _PermissionDecorator(HookDecorator[HookKwargs]):
    perms: tuple[str, ...]

    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
        hook = PermissionFuncHook.get_or_add_hook(func)
        hook.add_hook(self.perms, self.kwargs)
        return func


def permission(
    *perms: str, **kwargs: Unpack[HookKwargs]
) -> _PermissionDecorator:
    return _PermissionDecorator(kwargs=kwargs, perms=perms)
