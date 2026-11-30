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

__all__ = ["PostHookFuncHook", "post_hook"]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class PostHookFuncHook(FuncHook[HookKwargs]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.POST_HOOK

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


@dataclass
class _PostHookDecorator(HookDecorator[HookKwargs]):
    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
        hook = PostHookFuncHook.get_or_add_hook(func)
        hook.add_hook(self.kwargs)
        return func


@overload
def post_hook(**kwargs: Unpack[HookKwargs]) -> _PostHookDecorator: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @post_hook() instead of @post_hook",
    category=DeprecationWarning,
)
def post_hook(param: Callable[_P, _T], /) -> Callable[_P, _T]: ...


def post_hook(
    param: Callable[_P, _T] | None = None, /, **kwargs: Unpack[HookKwargs]
) -> Callable[_P, _T] | _PostHookDecorator:
    """
    This hook will be fired just after a hook finishes executing
    """

    if callable(param):
        hook_warn()
        return _PostHookDecorator(kwargs=kwargs)(param)

    return _PostHookDecorator(kwargs=kwargs)
