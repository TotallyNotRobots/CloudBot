from __future__ import annotations

import weakref
from collections import defaultdict
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, cast, overload

from typing_extensions import Protocol, TypeVar, override, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ("KeyFoldDict", "KeyFoldWeakValueDict", "DefaultKeyFoldDict")


_K = TypeVar("_K")

_V = TypeVar("_V")
_V_co = TypeVar("_V_co", covariant=True)

_T = TypeVar("_T")


@runtime_checkable
class SupportsKeysAndGetItem(Protocol[_K, _V_co]):  # pragma: no cover
    def keys(self) -> Iterable[_K]: ...
    def __getitem__(self, key: _K, /) -> _V_co: ...


class KeyFoldDict(dict[str, _V]):
    """
    KeyFolded dict type
    """

    @override
    def __contains__(self, item: object) -> bool:
        if isinstance(item, str):
            item = item.casefold()

        return super().__contains__(item)

    @override
    def __getitem__(self, item: str) -> _V:
        return super().__getitem__(item.casefold())

    @override
    def __setitem__(self, key: str, value: _V) -> None:
        return super().__setitem__(key.casefold(), value)

    @override
    def __delitem__(self, key: str) -> None:
        return super().__delitem__(key.casefold())

    @overload
    def pop(self, key: str, /) -> _V: ...

    @overload
    def pop(self, key: str, default: _V, /) -> _V: ...

    @overload
    def pop(self, key: str, default: _T, /) -> _V | _T: ...

    @override
    def pop(self, key: str, /, *args: _T | _V) -> _V | _T:
        """
        Wraps `dict.pop`
        """
        return super().pop(key.casefold(), *args)

    @overload
    def get(self, key: str, default: None = None) -> _V | None: ...

    @overload
    def get(self, key: str, default: _V) -> _V: ...

    @overload
    def get(self, key: str, default: _T) -> _V | _T: ...

    @override
    def get(self, key: str, default: _V | _T | None = None) -> _V | _T | None:
        """
        Wrap `dict.get`
        """
        return super().get(key.casefold(), default)

    @override
    def setdefault(self, key: str, /, *args: _V | None) -> _V:
        """
        Wrap `dict.setdefault`
        """
        return super().setdefault(key.casefold(), *cast("Iterable[_V]", args))

    @override
    def update(
        self,
        m: SupportsKeysAndGetItem[str, _V] | Iterable[tuple[str, _V]] = (),
        /,
        **kwargs: _V,
    ) -> None:
        """
        Wrap `dict.update`
        """
        if isinstance(m, SupportsKeysAndGetItem):
            for k in m.keys():  # noqa: SIM118 # Protocol only supports .keys
                self[k] = m[k]
        else:
            for k, v in m:
                self[k] = v

        for k, v in kwargs.items():
            self[k] = v


class DefaultKeyFoldDict(defaultdict[str, _V]):
    """
    KeyFolded defaultdict
    """

    @override
    def __contains__(self, item: object) -> bool:
        if isinstance(item, str):
            item = item.casefold()

        return super().__contains__(item)

    @override
    def __getitem__(self, item: str) -> _V:
        return super().__getitem__(item.casefold())

    @override
    def __setitem__(self, key: str, value: _V) -> None:
        return super().__setitem__(key.casefold(), value)

    @override
    def __delitem__(self, key: str) -> None:
        return super().__delitem__(key.casefold())

    @overload
    def pop(self, key: str, /) -> _V: ...

    @overload
    def pop(self, key: str, default: _V, /) -> _V: ...

    @overload
    def pop(self, key: str, default: _T, /) -> _V | _T: ...

    @override
    def pop(self, key: str, /, *args: _T | _V) -> _V | _T:
        """
        Wraps `dict.pop`
        """
        return super().pop(key.casefold(), *args)

    @overload
    def get(self, key: str, default: None = None) -> _V | None: ...

    @overload
    def get(self, key: str, default: _V) -> _V: ...

    @overload
    def get(self, key: str, default: _T) -> _V | _T: ...

    @override
    def get(self, key: str, default: _V | _T | None = None) -> _V | _T | None:
        """
        Wrap `dict.get`
        """
        return super().get(key.casefold(), default)

    @override
    def setdefault(self, key: str, /, *args: _V | None) -> _V:
        """
        Wrap `dict.setdefault`
        """
        return super().setdefault(key.casefold(), *cast("Iterable[_V]", args))

    @override
    def update(
        self,
        m: SupportsKeysAndGetItem[str, _V] | Iterable[tuple[str, _V]] = (),
        /,
        **kwargs: _V,
    ) -> None:
        """
        Wrap `dict.update`
        """
        if isinstance(m, SupportsKeysAndGetItem):
            for k in m.keys():  # noqa: SIM118 # Protocol only supports .keys
                self[k] = m[k]
        else:
            for k, v in m:
                self[k] = v

        for k, v in kwargs.items():
            self[k] = v


class KeyFoldWeakValueDict(weakref.WeakValueDictionary[str, _V]):
    """
    KeyFolded WeakValueDictionary
    """

    @override
    def __contains__(self, item: object) -> bool:
        if isinstance(item, str):
            item = item.casefold()

        return super().__contains__(item)

    @override
    def __getitem__(self, item: str) -> _V:
        return super().__getitem__(item.casefold())

    @override
    def __setitem__(self, key: str, value: _V) -> None:
        return super().__setitem__(key.casefold(), value)

    @override
    def __delitem__(self, key: str) -> None:
        return super().__delitem__(key.casefold())

    @overload
    def pop(self, key: str, /) -> _V: ...

    @overload
    def pop(self, key: str, default: _V, /) -> _V: ...

    @overload
    def pop(self, key: str, default: _T, /) -> _V | _T: ...

    @override
    def pop(self, key: str, /, *args: _T | _V) -> _V | _T:
        """
        Wraps `dict.pop`
        """
        return super().pop(key.casefold(), *args)

    @overload
    def get(self, key: str, default: None = None) -> _V | None: ...

    @overload
    def get(self, key: str, default: _V) -> _V: ...

    @overload
    def get(self, key: str, default: _T) -> _V | _T: ...

    @override
    def get(self, key: str, default: _V | _T | None = None) -> _V | _T | None:
        """
        Wrap `dict.get`
        """
        return super().get(key.casefold(), default)

    @override
    def setdefault(self, key: str, default: _V) -> _V:
        """
        Wrap `dict.setdefault`
        """
        return super().setdefault(key.casefold(), default)

    @override
    def update(
        self,
        other: SupportsKeysAndGetItem[str, _V]
        | Iterable[tuple[str, _V]]
        | None = None,
        /,
        **kwargs: _V,
    ) -> None:
        """
        Wrap `dict.update`
        """
        if other is not None:
            if isinstance(other, SupportsKeysAndGetItem):
                for k in other.keys():  # noqa: SIM118 # Protocol only supports .keys
                    self[k] = other[k]
            else:
                for k, v in other:
                    self[k] = v

        for k, v in kwargs.items():
            self[k] = v


class MapView(Mapping[_K, _V]):
    """Wraps a mapping in a read-only container."""

    def __init__(self, mapping: Mapping[_K, _V], /) -> None:
        self._data = mapping

    def __getitem__(self, key: _K, /) -> _V:
        return self._data[key]

    def __iter__(self) -> Iterator[_K]:
        return self._data.__iter__()

    def __len__(self) -> int:
        return self._data.__len__()
