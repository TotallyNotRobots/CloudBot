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
    from collections.abc import Callable

__all__ = ["RawFuncHook", "irc_raw"]

_P = ParamSpec("_P")
_T = TypeVar("_T")


class RawFuncHook(FuncHook[HookKwargs]):
    def __init__(self, function: HookFunc) -> None:
        super().__init__(function)
        self.triggers = set[str]()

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
class _RawDecorator(HookDecorator[HookKwargs]):
    triggers_param: list[str] | str

    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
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
