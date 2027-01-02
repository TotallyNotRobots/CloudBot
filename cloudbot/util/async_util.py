"""
Wraps various asyncio functions
"""

from __future__ import annotations

import asyncio
import inspect
from typing import TYPE_CHECKING, Any

from typing_extensions import ParamSpec, TypeIs, TypeVar

from cloudbot.util.func_utils import call_with_args

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from cloudbot.bot import AbstractBot
    from cloudbot.typedefs import AsyncCallable

_P = ParamSpec("_P")
_T = TypeVar("_T")


def iscoroutinefunction(
    func: AsyncCallable[_P, _T] | Callable[_P, _T],
) -> TypeIs[AsyncCallable[_P, _T]]:
    return inspect.iscoroutinefunction(func)


async def run_func_with_args(
    bot: AbstractBot,
    func: AsyncCallable[..., _T] | Callable[..., _T],
    arg_data: Mapping[str, Any],
) -> _T:
    if asyncio.iscoroutine(func):
        raise TypeError(
            "A coroutine function or a normal, non-async callable are required"
        )

    if iscoroutinefunction(func):
        return await call_with_args(func, arg_data)

    return await bot.run_in_worker_thread(call_with_args, func, arg_data)
