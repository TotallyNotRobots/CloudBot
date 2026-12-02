from __future__ import annotations

import re
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    NotRequired,
    ParamSpec,
    TypeAlias,
    TypeVar,
    overload,
)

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

    from cloudbot.typedefs import AsyncCallable

__all__ = ["RegexHookKwargs", "RegexFuncHook", "regex"]

_P = ParamSpec("_P")

Return: TypeAlias = str | list[str] | tuple[str, ...] | None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class RegexHookKwargs(HookKwargs):
    only_no_match: NotRequired[bool]
    run_on_cmd: NotRequired[bool]


class RegexFuncHook(FuncHook[RegexHookKwargs, Return]):
    def __init__(self, function: HookFunc[Return]) -> None:
        super().__init__(function)
        self.regexes: list[re.Pattern[str]] = []

    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.REGEX

    def add_hook(
        self,
        regex_param: list[re.Pattern[str] | str] | re.Pattern[str] | str,
        kwargs: RegexHookKwargs,
    ) -> None:
        self._add_hook(kwargs)
        # add all regex_parameters to valid regexes
        if isinstance(regex_param, str):
            # if the parameter is a string, compile and add
            self.regexes.append(re.compile(regex_param))
        elif isinstance(regex_param, re.Pattern):
            self.regexes.append(regex_param)
        else:
            # if the parameter is a list, add each one
            for re_to_match in regex_param:
                if isinstance(re_to_match, str):
                    re_to_match = re.compile(re_to_match)

                self.regexes.append(re_to_match)


@dataclass
class _RegexDecorator(HookDecorator[RegexHookKwargs, Return]):
    regex_param: list[re.Pattern[str] | str] | re.Pattern[str] | str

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
        hook = RegexFuncHook.get_or_add_hook(func)
        hook.add_hook(self.regex_param, self.kwargs)
        return func


def regex(
    regex_param: list[re.Pattern[str] | str] | re.Pattern[str] | str,
    **kwargs: Unpack[RegexHookKwargs],
) -> _RegexDecorator:
    """External regex decorator. Must be used as a function to return a decorator."""

    if callable(regex_param):
        # this decorator is being used directly, which isn't good
        raise TypeError(
            "@regex() hook must be used as a function that returns a decorator"
        )

    # this decorator is being used as a function, so return a decorator
    return _RegexDecorator(kwargs=kwargs, regex_param=regex_param)
