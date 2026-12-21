from __future__ import annotations

from abc import ABC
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

__all__ = [
    "CapFuncHook",
    "CapAvailableFuncHook",
    "CapAckFuncHook",
    "on_cap_available",
    "on_cap_ack",
]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class CapFuncHook(FuncHook[HookKwargs, _T], ABC):
    def __init__(self, func: HookFunc[_T]) -> None:
        super().__init__(func)
        self.caps: set[str] = set()

    def add_hook(self, caps: tuple[str, ...], kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)
        self.caps.update(caps)


CapAvailableReturn: TypeAlias = bool | None
_CapAvailableReturnT = TypeVar("_CapAvailableReturnT", bound=CapAvailableReturn)


class CapAvailableFuncHook(CapFuncHook[CapAvailableReturn]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.CAP_AVAILABLE


CapAckReturn: TypeAlias = None
_CapAckReturnT = TypeVar("_CapAckReturnT", bound=CapAckReturn)


class CapAckFuncHook(CapFuncHook[CapAckReturn]):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.CAP_ACK


@dataclass
class _CapDecorator(HookDecorator[HookKwargs, _T], ABC):
    caps: tuple[str, ...]


@dataclass
class _CapAvailableDecorator(_CapDecorator[CapAvailableReturn]):
    @overload
    def __call__(
        self, func: AsyncCallable[_P, _CapAvailableReturnT], /
    ) -> AsyncCallable[_P, _CapAvailableReturnT]: ...
    @overload
    def __call__(
        self, func: Callable[_P, _CapAvailableReturnT], /
    ) -> Callable[_P, _CapAvailableReturnT]: ...

    @override
    def __call__(
        self,
        func: AsyncCallable[_P, _CapAvailableReturnT]
        | Callable[_P, _CapAvailableReturnT],
        /,
    ) -> (
        AsyncCallable[_P, _CapAvailableReturnT]
        | Callable[_P, _CapAvailableReturnT]
    ):
        hook = CapAvailableFuncHook.get_or_add_hook(func)
        hook.add_hook(self.caps, self.kwargs)
        return func


def on_cap_available(
    *caps: str, **kwargs: Unpack[HookKwargs]
) -> _CapAvailableDecorator:
    """External on_cap_available decorator. Must be used as a function that returns a decorator

    This hook will fire for each capability in a `CAP LS` response from the server
    """

    return _CapAvailableDecorator(caps=caps, kwargs=kwargs)


@dataclass
class _CapAckDecorator(_CapDecorator[CapAckReturn]):
    @overload
    def __call__(
        self, func: AsyncCallable[_P, _CapAckReturnT], /
    ) -> AsyncCallable[_P, _CapAckReturnT]: ...
    @overload
    def __call__(
        self, func: Callable[_P, _CapAckReturnT], /
    ) -> Callable[_P, _CapAckReturnT]: ...

    @override
    def __call__(
        self,
        func: AsyncCallable[_P, _CapAckReturnT] | Callable[_P, _CapAckReturnT],
        /,
    ) -> AsyncCallable[_P, _CapAckReturnT] | Callable[_P, _CapAckReturnT]:
        hook = CapAckFuncHook.get_or_add_hook(func)
        hook.add_hook(self.caps, self.kwargs)
        return func


def on_cap_ack(*caps: str, **kwargs: Unpack[HookKwargs]) -> _CapAckDecorator:
    """External on_cap_ack decorator. Must be used as a function that returns a decorator

    This hook will fire for each capability that is acknowledged from the server with `CAP ACK`
    """

    return _CapAckDecorator(caps=caps, kwargs=kwargs)
