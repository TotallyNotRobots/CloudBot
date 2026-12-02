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

__all__ = ["PostHookFuncHook", "post_hook"]

_P = ParamSpec("_P")

Return: TypeAlias = bool | None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class PostHookFuncHook(FuncHook[HookKwargs, Return]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.POST_HOOK

    def add_hook(self, kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)


@dataclass
class _PostHookDecorator(HookDecorator[HookKwargs, Return]):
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
def post_hook(
    param: AsyncCallable[_P, _ReturnT], /
) -> AsyncCallable[_P, _ReturnT]: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @post_hook() instead of @post_hook",
    category=DeprecationWarning,
)
def post_hook(param: Callable[_P, _ReturnT], /) -> Callable[_P, _ReturnT]: ...


def post_hook(
    param: AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | None = None,
    /,
    **kwargs: Unpack[HookKwargs],
) -> AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | _PostHookDecorator:
    """
    This hook will be fired just after a hook finishes executing
    """

    if callable(param):
        hook_warn()
        return _PostHookDecorator(kwargs=kwargs)(param)

    return _PostHookDecorator(kwargs=kwargs)
