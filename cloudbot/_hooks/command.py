from __future__ import annotations

import inspect
import re
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    NotRequired,
    ParamSpec,
    TypeAlias,
    TypeVar,
    Unpack,
    overload,
)

from typing_extensions import deprecated, override

from cloudbot._hooks.base import (
    FuncHook,
    HookDecorator,
    HookFunc,
    HookKwargs,
    HookType,
    hook_warn,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from cloudbot.typedefs import AsyncCallable

__all__ = [
    "valid_command_re",
    "CommandHookKwargs",
    "CommandFuncHook",
    "command",
]

valid_command_re = re.compile(r"^\w+$")

_P = ParamSpec("_P")


class CommandHookKwargs(HookKwargs):
    autohelp: NotRequired[bool]


Return: TypeAlias = str | list[str] | tuple[str, ...] | None
_ReturnT = TypeVar("_ReturnT", bound=Return)


class CommandFuncHook(FuncHook[CommandHookKwargs, Return]):
    def __init__(self, function: HookFunc[Return]) -> None:
        super().__init__(function)
        self.aliases = set[str]()
        self.main_alias: str | None = None

        if function.__doc__:
            # Split on the first entirely blank line
            self.doc: str | None = " ".join(
                inspect.cleandoc(function.__doc__)
                .split("\n\n", 1)[0]
                .strip("\n")
                .split("\n")
            ).strip()
        else:
            self.doc = None

    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.COMMAND

    def add_hook(
        self, alias_param: Sequence[str] | None, kwargs: CommandHookKwargs
    ) -> None:
        self._add_hook(kwargs)

        if not alias_param:
            alias_param = self.function.__name__
        if isinstance(alias_param, str):
            alias_param = [alias_param]
        if not self.main_alias:
            self.main_alias = alias_param[0]
        for alias in alias_param:
            if not valid_command_re.match(alias):
                raise ValueError(f"Invalid command name {alias}")
        self.aliases.update(alias_param)


@dataclass
class _CommandDecorator(HookDecorator[CommandHookKwargs, Return]):
    alias_param: Sequence[str] | None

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
        hook = CommandFuncHook.get_or_add_hook(func)
        hook.add_hook(self.alias_param, self.kwargs)
        return func


@overload
@deprecated(
    "Bare decorators are deprecated, use @command() instead of @command",
    category=DeprecationWarning,
)
def command(
    arg: AsyncCallable[_P, _ReturnT], /
) -> AsyncCallable[_P, _ReturnT]: ...


@overload
@deprecated(
    "Bare decorators are deprecated, use @command() instead of @command",
    category=DeprecationWarning,
)
def command(arg: Callable[_P, _ReturnT], /) -> Callable[_P, _ReturnT]: ...


@overload
def command(
    arg: str | Sequence[str] | None = None,
    /,
    *args: str,
    **kwargs: Unpack[CommandHookKwargs],
) -> _CommandDecorator: ...


def command(
    arg: AsyncCallable[_P, _ReturnT]
    | Callable[_P, _ReturnT]
    | str
    | Sequence[str]
    | None = None,
    /,
    *args: str | Sequence[str],
    **kwargs: Unpack[CommandHookKwargs],
) -> AsyncCallable[_P, _ReturnT] | Callable[_P, _ReturnT] | _CommandDecorator:
    """External command decorator. Can be used directly as a decorator, or with args to return a decorator."""

    if callable(arg):
        # this decorator is being used directly
        hook_warn()
        return _CommandDecorator(alias_param=None, kwargs=kwargs)(arg)

    arg_list: list[str] = []
    if arg:
        args = (arg, *args)

    for item in args:
        if isinstance(item, str):
            arg_list.append(item)
        else:
            arg_list.extend(item)

    # this decorator is being used indirectly, so return a decorator function
    return _CommandDecorator(alias_param=arg_list, kwargs=kwargs)
