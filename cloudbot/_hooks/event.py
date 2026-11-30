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
from cloudbot.event import EventType

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["EventFuncHook", "event"]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class EventFuncHook(FuncHook[HookKwargs]):
    def __init__(self, function: HookFunc) -> None:
        super().__init__(function)
        self.types = set[EventType]()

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
class _EventDecorator(HookDecorator[HookKwargs]):
    types_param: list[EventType] | EventType

    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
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
