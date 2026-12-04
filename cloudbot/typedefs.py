from collections.abc import Callable, Coroutine
from os import PathLike
from types import TracebackType
from typing import Any, TypeAlias

from typing_extensions import ParamSpec, TypeVar

_P = ParamSpec("_P")
_T = TypeVar("_T")

AsyncCallable: TypeAlias = Callable[_P, Coroutine[Any, Any, _T]]

ExcInfo: TypeAlias = tuple[type[BaseException], BaseException, TracebackType]
OptExcInfo: TypeAlias = ExcInfo | tuple[None, None, None]
StrPath: TypeAlias = str | PathLike[str]
