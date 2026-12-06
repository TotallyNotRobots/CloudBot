"""
web.py

Contains functions for interacting with web services.

Created by:
    - Bjorn Neergaard <https://github.com/neersighted>

Maintainer:
    - Luke Rogers <https://github.com/lukeroge>

License:
    GPL v3
"""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from enum import Enum, auto, unique
from operator import attrgetter
from typing import TYPE_CHECKING, Generic, TypeVar

import requests
from requests import HTTPError, RequestException
from typing_extensions import override

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from requests import PreparedRequest, Request, Response

# Constants
DEFAULT_SHORTENER = "is.gd"
DEFAULT_PASTEBIN = "sharey"

HASTEBIN_SERVER = "https://hastebin.com"

logger = logging.getLogger("cloudbot")


# Shortening / pasting

# Public API

_T = TypeVar("_T")


@unique
class Syntax(Enum):
    PYTHON = auto()
    TEXT = auto()
    MARKDOWN = auto()


class RegistryItem(Generic[_T]):
    def __init__(self, item: _T) -> None:
        self.item = item
        self.working = True
        self.last_check = 0.0
        self.uses = 0

    def failed(self) -> None:
        self.working = False
        self.last_check = time.time()

    @property
    def should_use(self) -> bool:
        if self.working:
            return True

        if (time.time() - self.last_check) > (5 * 60):
            # It's been 5 minutes, try again
            self.working = True
            return True

        return False


class Registry(Generic[_T]):
    def __init__(self) -> None:
        self._items: dict[str, RegistryItem[_T]] = {}

    def register(self, name: str, item: _T) -> None:
        if name in self._items:
            raise ValueError("Attempt to register duplicate item")

        self._items[name] = RegistryItem(item)

    def get(self, name: str) -> _T | None:
        if val := self._items.get(name):
            return val.item

        return None

    def get_item(self, name: str) -> RegistryItem[_T] | None:
        return self._items.get(name)

    def get_working(self) -> RegistryItem[_T] | None:
        working = [item for item in self._items.values() if item.should_use]

        if not working:
            return None

        return min(working, key=attrgetter("uses"))

    def remove(self, name: str) -> None:
        del self._items[name]

    def items(self) -> Iterable[tuple[str, RegistryItem[_T]]]:
        return self._items.items()

    def __iter__(self) -> Iterator[str]:
        return iter(self._items)

    def __getitem__(self, item: str) -> _T:
        return self._items[item].item

    def set_working(self) -> None:
        for item in self._items.values():
            item.working = True


def shorten(
    url: str,
    custom: str | None = None,
    key: str | None = None,
    service: str = DEFAULT_SHORTENER,
) -> str:
    impl = shorteners[service]
    return impl.shorten(url, custom, key)


def try_shorten(
    url: str,
    custom: str | None = None,
    key: str | None = None,
    service: str = DEFAULT_SHORTENER,
) -> str:
    impl = shorteners[service]
    return impl.try_shorten(url, custom, key)


def expand(url: str, service: str | None = None) -> str:
    if service:
        impl = shorteners[service]
    else:
        _impl = None
        for name in shorteners:
            if name in url:
                _impl = shorteners[name]
                break

        if _impl is None:
            impl = Shortener()
        else:
            impl = _impl

    return impl.expand(url)


class NoPasteException(Exception):
    """No pastebins succeeded"""


def paste(
    data: str,
    syntax: Syntax = Syntax.TEXT,
    service: str = DEFAULT_PASTEBIN,
    raise_on_no_paste: bool = False,
) -> str:
    if service:
        impl = pastebins.get_item(service)
    else:
        impl = pastebins.get_working()

        if not impl:
            pastebins.set_working()
            impl = pastebins.get_working()

    while impl:
        try:
            out = impl.item.paste(data, syntax)
            impl.uses += 1
            return out
        except ServiceError:
            impl.failed()
            logger.exception("Paste failed")

        impl = pastebins.get_working()

    if raise_on_no_paste:
        raise NoPasteException("Unable to paste data")

    return "Unable to paste data"


class ServiceError(Exception):
    def __init__(
        self, request: Request | PreparedRequest | None, message: str
    ) -> None:
        super().__init__(message)
        self.request = request


class ServiceHTTPError(ServiceError):
    def __init__(self, message: str, response: Response) -> None:
        super().__init__(
            response.request, f"[HTTP {response.status_code}] {message}"
        )
        self.message = message
        self.response = response


class Shortener:
    def __init__(self) -> None:
        pass

    def shorten(
        self,
        url: str,
        custom: str | None = None,  # pyright: ignore[reportUnusedParameter]  # noqa: ARG002
        key: str | None = None,  # pyright: ignore[reportUnusedParameter]  # noqa: ARG002
    ) -> str:
        return url

    def try_shorten(
        self, url: str, custom: str | None = None, key: str | None = None
    ) -> str:
        try:
            return self.shorten(url, custom, key)
        except ServiceError:
            return url

    def expand(self, url: str) -> str:
        try:
            r = requests.get(url, allow_redirects=False)
            r.raise_for_status()
        except HTTPError as e:
            r = e.response
            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e

        if "location" in r.headers:
            return r.headers["location"]

        raise ServiceHTTPError("That URL does not exist", r)


class Pastebin(ABC):
    def __init__(self) -> None:
        pass

    @abstractmethod
    def paste(self, data: str, syntax: Syntax) -> str:
        raise NotImplementedError


shorteners = Registry[Shortener]()
pastebins = Registry[Pastebin]()

# Internal Implementations


class Isgd(Shortener):
    @override
    def shorten(
        self, url: str, custom: str | None = None, key: str | None = None
    ) -> str:
        p = {"url": url, "format": "json"}
        if custom:
            p["shorturl"] = custom

        try:
            r = requests.get("https://is.gd/create.php", params=p)
            r.raise_for_status()
        except HTTPError as e:
            r = e.response
            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e

        try:
            j = r.json()
        except requests.exceptions.JSONDecodeError as e:
            raise ServiceError(r.request, str(e)) from e

        if "shorturl" in j:
            return str(j["shorturl"])

        raise ServiceHTTPError(j["errormessage"], r)

    @override
    def expand(self, url: str) -> str:
        p = {"shorturl": url, "format": "json"}
        try:
            r = requests.get("https://is.gd/forward.php", params=p)
            r.raise_for_status()
        except HTTPError as e:
            r = e.response
            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e

        j = r.json()

        if "url" in j:
            return str(j["url"])

        raise ServiceHTTPError(j["errormessage"], r)


class Googl(Shortener):
    @override
    def shorten(
        self, url: str, custom: str | None = None, key: str | None = None
    ) -> str:
        h = {"content-type": "application/json"}
        k = {"key": key}
        p = {"longUrl": url}
        try:
            r = requests.post(
                "https://www.googleapis.com/urlshortener/v1/url",
                params=k,
                data=json.dumps(p),
                headers=h,
            )
            r.raise_for_status()
        except HTTPError as e:
            r = e.response
            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e

        j = r.json()

        if "error" not in j:
            return str(j["id"])

        raise ServiceHTTPError(j["error"]["message"], r)

    @override
    def expand(self, url: str) -> str:
        p = {"shortUrl": url}
        try:
            r = requests.get(
                "https://www.googleapis.com/urlshortener/v1/url", params=p
            )
            r.raise_for_status()
        except HTTPError as e:
            r = e.response
            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e

        j = r.json()

        if "error" not in j:
            return str(j["longUrl"])

        raise ServiceHTTPError(j["error"]["message"], r)


class Gitio(Shortener):
    @override
    def shorten(
        self, url: str, custom: str | None = None, key: str | None = None
    ) -> str:
        p = {"url": url, "code": custom}
        try:
            r = requests.post("https://git.io", data=p)
            r.raise_for_status()
        except HTTPError as e:
            r = e.response
            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e

        if r.status_code == requests.codes.created:
            s = r.headers["location"]
            if custom and custom not in s:
                raise ServiceHTTPError("That URL is already in use", r)

            return s

        raise ServiceHTTPError(r.text, r)


_hastebin_syntax_to_ext: dict[Syntax, str] = {
    Syntax.PYTHON: "py",
    Syntax.TEXT: "txt",
    Syntax.MARKDOWN: "md",
}


class Hastebin(Pastebin):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.url = base_url

    @override
    def paste(self, data: str | bytes, syntax: Syntax) -> str:
        if isinstance(data, str):
            encoded = data.encode()
        else:
            encoded = data

        try:
            r = requests.post(f"{self.url}/documents", data=encoded)
            r.raise_for_status()
        except HTTPError as e:
            r = e.response
            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e
        else:
            j = r.json()

            if r.status_code is requests.codes.ok:
                ext = _hastebin_syntax_to_ext.get(syntax, "txt")
                return f"{self.url}/{j['key']}.{ext}"

            raise ServiceHTTPError(j["message"], r)


pastebins.register("hastebin", Hastebin(HASTEBIN_SERVER))

shorteners.register("git.io", Gitio())
shorteners.register("goo.gl", Googl())
shorteners.register("is.gd", Isgd())
