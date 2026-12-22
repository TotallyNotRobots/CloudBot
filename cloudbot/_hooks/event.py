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
from cloudbot.event import EventType

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable

__all__ = ["EventFuncHook", "event"]

_P = ParamSpec("_P")

Return: TypeAlias = str | list[str] | tuple[str, ...] | None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class EventFuncHook(FuncHook[HookKwargs, Return]):
    def __init__(self, function: HookFunc[Return]) -> None:
        super().__init__(function)
        self.types: set[EventType] = set()

    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.EVENT

    def add_hook(
        self, trigger_param: EventType | list[EventType], kwargs: HookKwargs
    ) -> None:
        self._add_hook(kwargs)

        if isinstance(trigger_param, EventType):
            self.types.add(trigger_param)
        else:
            # it's a list
            self.types.update(trigger_param)


@dataclass
class _EventDecorator(HookDecorator[HookKwargs, Return]):
    types_param: list[EventType] | EventType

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
        hook = EventFuncHook.get_or_add_hook(func)
        hook.add_hook(self.types_param, self.kwargs)
        return func


def event(
    types_param: EventType | list[EventType], **kwargs: Unpack[HookKwargs]
) -> _EventDecorator:
    """External event decorator. Must be used as a function to return a decorator"""

    if callable(types_param):
        # this decorator is being used directly, which isn't good
        raise TypeError(
            "@irc_raw() must be used as a function that returns a decorator"
        )

    # this decorator is being used as a function, so return a decorator
    return _EventDecorator(types_param=types_param, kwargs=kwargs)
