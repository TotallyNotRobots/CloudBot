"""
Wraps various asyncio functions
"""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING

from typing_extensions import ParamSpec, TypeIs, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable

_P = ParamSpec("_P")
_T = TypeVar("_T")


def iscoroutinefunction(
    func: AsyncCallable[_P, _T] | Callable[_P, _T],
) -> TypeIs[AsyncCallable[_P, _T]]:
    return inspect.iscoroutinefunction(func)
