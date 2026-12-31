from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from requests import HTTPError

from cloudbot.util import web

if TYPE_CHECKING:
    from collections.abc import Generator

    from freezegun.api import FrozenDateTimeFactory
    from responses import RequestsMock


@pytest.fixture
def my_paster() -> Generator[MagicMock]:
    paster = MagicMock(spec=web.Pastebin)
    paster.paste.return_value = "https://foobar"
    web.pastebins.register("my_paster", paster)
    yield paster
    web.pastebins.remove("my_paster")


def test_paste(my_paster: MagicMock) -> None:
    web.pastebins.set_working()

    assert web.paste("test data") == "https://foobar"

    assert my_paster.mock_calls == [("paste", ("test data", web.Syntax.TEXT))]


def test_paste_try(my_paster: MagicMock) -> None:
    web.pastebins.set_working()

    assert web.paste("test data") == "https://foobar"
    assert my_paster.mock_calls == [("paste", ("test data", web.Syntax.TEXT))]


def test_paste_error(my_paster: MagicMock) -> None:
    web.pastebins.set_working()

    my_paster.paste.side_effect = web.ServiceError(MagicMock(), "my error")
    assert web.paste("test data") == "Unable to paste data"

    assert my_paster.mock_calls == [("paste", ("test data", web.Syntax.TEXT))]


def test_registry_items() -> None:
    registry = web.Registry[object]()
    obj = object()
    registry.register("test", obj)
    item = registry.get_item("test")

    assert list(registry.items()) == [("test", item)]


def test_registry_item_working(freeze_time: FrozenDateTimeFactory) -> None:
    registry = web.Registry[object]()
    registry.register("test", object())
    item = registry.get_item("test")
    assert item is not None
    assert item.should_use

    item.failed()
    assert not item.should_use

    freeze_time.tick(dt.timedelta(minutes=6))

    assert item.should_use


def test_shorten(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        "https://is.gd/create.php",
        json={"shorturl": "https://is.gd/foobar"},
    )

    assert (
        web.shorten("https://example.com", service="is.gd")
        == "https://is.gd/foobar"
    )

    assert (
        web.Shortener().shorten("https://example.com") == "https://example.com"
    )


def test_isgd_errors(mock_requests: RequestsMock) -> None:
    mock_requests.add("GET", "https://is.gd/create.php", status=429)

    with pytest.raises(web.ServiceHTTPError):
        web.shorten("https://example.com", service="is.gd")

    mock_requests.reset()
    with pytest.raises(web.ServiceError):
        web.shorten("https://example.com", service="is.gd")


def test_try_shorten(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        "https://is.gd/create.php",
        json={"shorturl": "https://is.gd/foobar"},
    )

    assert (
        web.try_shorten("https://example.com", service="is.gd")
        == "https://is.gd/foobar"
    )

    mock_requests.replace(
        "GET",
        "https://is.gd/create.php",
        json={"errormessage": "Error occurred"},
    )
    assert (
        web.try_shorten("https://example.com", service="is.gd")
        == "https://example.com"
    )


def test_expand(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        "https://is.gd/forward.php?shorturl=https%3A%2F%2Fis.gd%2Ffoobar&format=json",
        json={"url": "https://example.com"},
    )

    assert (
        web.expand("https://is.gd/foobar", service="is.gd")
        == "https://example.com"
    )
    assert web.expand("https://is.gd/foobar") == "https://example.com"

    mock_requests.replace(
        "GET",
        "https://is.gd/forward.php?shorturl=https%3A%2F%2Fis.gd%2Ffoobar&format=json",
        status=404,
    )

    with pytest.raises(web.ServiceHTTPError):
        web.expand("https://is.gd/foobar")

    mock_requests.replace(
        "GET",
        "https://is.gd/forward.php?shorturl=https%3A%2F%2Fis.gd%2Ffoobar&format=json",
        json={"errormessage": "Error"},
    )

    with pytest.raises(web.ServiceHTTPError):
        web.expand("https://is.gd/foobar")

    mock_requests.reset()

    with pytest.raises(web.ServiceError):
        web.expand("https://is.gd/foobar")

    with pytest.raises(web.ServiceError):
        web.expand("http://my.shortener/foobar")

    mock_requests.add(
        "GET",
        "http://my.shortener/foobar",
        headers={"Location": "https://example.com"},
    )
    assert web.expand("http://my.shortener/foobar") == "https://example.com"

    mock_requests.replace("GET", "http://my.shortener/foobar", status=404)
    with pytest.raises(web.ServiceHTTPError):
        web.expand("http://my.shortener/foobar")

    mock_requests.replace("GET", "http://my.shortener/foobar")
    with pytest.raises(web.ServiceHTTPError):
        web.expand("http://my.shortener/foobar")


def test_register_duplicate_paste() -> None:
    obj = object()
    obj1 = object()
    registry = web.Registry[object]()

    registry.register("test", obj)
    with pytest.raises(ValueError, match="Attempt to register duplicate item"):
        registry.register("test", obj1)

    registry.remove("test")


def test_remove_paste() -> None:
    obj = object()
    registry = web.Registry[object]()

    registry.register("test", obj)
    assert registry.get("test") is obj
    registry.remove("test")
    assert registry.get("test") is None


class TestHTTPErrorWithoutResponse:
    """`HTTPError.response` is optional, so it can't be relied on in handlers"""

    def test_shortener_expand(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET", "http://my.shortener/foobar", body=HTTPError("Failed")
        )

        with pytest.raises(
            web.ServiceError, match="Unknown HTTP error occurred"
        ) as exc:
            web.expand("http://my.shortener/foobar")

        assert not isinstance(exc.value, web.ServiceHTTPError)
        assert isinstance(exc.value.__cause__, HTTPError)

    def test_isgd_shorten(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET", "https://is.gd/create.php", body=HTTPError("Failed")
        )

        with pytest.raises(
            web.ServiceError, match="Unknown HTTP error occurred"
        ) as exc:
            web.shorten("https://example.com", service="is.gd")

        assert not isinstance(exc.value, web.ServiceHTTPError)
        assert isinstance(exc.value.__cause__, HTTPError)

    def test_isgd_expand(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET", "https://is.gd/forward.php", body=HTTPError("Failed")
        )

        with pytest.raises(
            web.ServiceError, match="Unknown HTTP error occurred"
        ) as exc:
            web.expand("https://is.gd/foobar", service="is.gd")

        assert not isinstance(exc.value, web.ServiceHTTPError)
        assert isinstance(exc.value.__cause__, HTTPError)

    def test_try_shorten_returns_original(
        self, mock_requests: RequestsMock
    ) -> None:
        mock_requests.add(
            "GET", "https://is.gd/create.php", body=HTTPError("Failed")
        )

        assert (
            web.try_shorten("https://example.com", service="is.gd")
            == "https://example.com"
        )
