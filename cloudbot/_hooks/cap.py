from __future__ import annotations

from abc import ABC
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

__all__ = [
    "CapFuncHook",
    "CapAvailableFuncHook",
    "CapAckFuncHook",
    "on_cap_available",
    "on_cap_ack",
]

_T = TypeVar("_T")
_P = ParamSpec("_P")


class CapFuncHook(FuncHook[HookKwargs], ABC):
    def __init__(self, func: HookFunc) -> None:
        super().__init__(func)
        self.caps = set[str]()

    def add_hook(self, caps: tuple[str, ...], kwargs: HookKwargs) -> None:
        self._add_hook(kwargs)
        self.caps.update(caps)


class CapAvailableFuncHook(CapFuncHook):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.CAP_AVAILABLE


class CapAckFuncHook(CapFuncHook):
    @classmethod
    @override
    def get_type(cls) -> HookType:
        return HookType.CAP_ACK


@dataclass
class _CapDecorator(HookDecorator[HookKwargs], ABC):
    caps: tuple[str, ...]


@dataclass
class _CapAvailableDecorator(_CapDecorator):
    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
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
class _CapAckDecorator(_CapDecorator):
    @override
    def __call__(self, func: Callable[_P, _T], /) -> Callable[_P, _T]:
        hook = CapAckFuncHook.get_or_add_hook(func)
        hook.add_hook(self.caps, self.kwargs)
        return func


def on_cap_ack(*caps: str, **kwargs: Unpack[HookKwargs]) -> _CapAckDecorator:
    """External on_cap_ack decorator. Must be used as a function that returns a decorator

    This hook will fire for each capability that is acknowledged from the server with `CAP ACK`
    """

    return _CapAckDecorator(caps=caps, kwargs=kwargs)
