from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

from cloudbot.util import web
from plugins import shorten

if TYPE_CHECKING:
    from responses import RequestsMock


def test_shorten(mock_requests: RequestsMock) -> None:
    reply = MagicMock()
    with pytest.raises(web.ServiceError):
        shorten.shorten("https://example.com", reply)

    assert reply.called

    mock_requests.add(
        "GET",
        "https://is.gd/create.php",
        json={"shorturl": "https://is.gd/foobar"},
    )
    assert (
        shorten.shorten("https://example.com", reply) == "https://is.gd/foobar"
    )


def test_expand(mock_requests: RequestsMock) -> None:
    reply = MagicMock()

    with pytest.raises(web.ServiceError):
        shorten.expand("https://is.gd/foobar", reply)

    mock_requests.add(
        "GET",
        "https://is.gd/forward.php?shorturl=https%3A%2F%2Fis.gd%2Ffoobar&format=json",
        json={"url": "https://example.com"},
    )
    assert (
        shorten.expand("https://is.gd/foobar", reply) == "https://example.com"
    )


def test_isgd(mock_requests: RequestsMock) -> None:
    reply = MagicMock()

    with pytest.raises(web.ServiceError):
        shorten.isgd("https://is.gd/foobar", reply)

    with pytest.raises(web.ServiceError):
        shorten.isgd("https://example.com/page", reply)

    mock_requests.add(
        "GET",
        "https://is.gd/forward.php?shorturl=https%3A%2F%2Fis.gd%2Ffoobar&format=json",
        json={"url": "https://example.com"},
    )
    assert shorten.isgd("https://is.gd/foobar", reply) == "https://example.com"

    mock_requests.add(
        "GET",
        "https://is.gd/create.php?url=https%3A%2F%2Fexample.com&format=json",
        json={"shorturl": "https://is.gd/foobar"},
    )
    assert shorten.isgd("https://example.com", reply) == "https://is.gd/foobar"
