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
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable

__all__ = ["RawFuncHook", "irc_raw"]

_P = ParamSpec("_P")

Return: TypeAlias = None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class RawFuncHook(FuncHook[HookKwargs, Return]):
    def __init__(self, function: HookFunc[Return]) -> None:
        super().__init__(function)
        self.triggers: set[str] = set()

    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.IRC_RAW

    def add_hook(
        self, trigger_param: list[str] | str, kwargs: HookKwargs
    ) -> None:
        self._add_hook(kwargs)

        if isinstance(trigger_param, str):
            self.triggers.add(trigger_param)
        else:
            # it's a list
            self.triggers.update(trigger_param)


@dataclass
class _RawDecorator(HookDecorator[HookKwargs, Return]):
    triggers_param: list[str] | str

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
        hook = RawFuncHook.get_or_add_hook(func)
        hook.add_hook(self.triggers_param, self.kwargs)
        return func


def irc_raw(
    triggers_param: str | list[str], **kwargs: Unpack[HookKwargs]
) -> _RawDecorator:
    """External raw decorator. Must be used as a function to return a decorator"""

    if callable(triggers_param):
        # this decorator is being used directly, which isn't good
        raise TypeError(
            "@irc_raw() must be used as a function that returns a decorator"
        )

    # this decorator is being used as a function, so return a decorator
    return _RawDecorator(triggers_param=triggers_param, kwargs=kwargs)
