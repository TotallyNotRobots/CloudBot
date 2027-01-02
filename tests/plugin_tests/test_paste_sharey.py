from __future__ import annotations

import json
from collections.abc import Generator, Iterable, Mapping
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError
from typing_extensions import Protocol, TypeVar, runtime_checkable

from cloudbot.util import web
from cloudbot.util.web import Syntax
from plugins.pastebins import sharey

if TYPE_CHECKING:
    from requests import PreparedRequest
    from responses import RequestsMock

_T_co = TypeVar("_T_co", covariant=True)


@runtime_checkable
class SupportsRead(Protocol[_T_co]):
    def read(self, length: int = ..., /) -> _T_co: ...


_BodyType = (
    Iterable[bytes | str] | SupportsRead[bytes | str] | bytes | str | None
)


def _get_body(body: _BodyType) -> str | bytes | None:
    if body is None:
        return body

    if isinstance(body, bytes | str):
        return body

    if isinstance(body, SupportsRead):
        return _get_body(body.read())

    return next(iter(body))


@pytest.fixture(autouse=True)
def unregister() -> Generator[None]:
    yield
    sharey.unregister()


@pytest.fixture
def paster() -> Generator[sharey.Sharey]:
    sharey.register()
    paster = web.pastebins["sharey"]
    assert isinstance(paster, sharey.Sharey)
    yield paster
    sharey.unregister()


def test_register() -> None:
    sharey.register()

    assert web.pastebins.get("sharey") is not None

    sharey.unregister()

    assert web.pastebins.get("sharey") is None


def test_paste(mock_requests: RequestsMock, paster: sharey.Sharey) -> None:
    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        json={"url": "https://sharey.org/foobar"},
    )
    assert paster.paste("test data", Syntax.TEXT) == "https://sharey.org/foobar"


def test_paste_returns_url_and_urls(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        json={
            "url": "https://sharey.org/foobar",
            "urls": [
                "https://sharey.org/foobar1",
                "https://sharey.org/foobar2",
            ],
        },
    )
    assert paster.paste("test data", Syntax.TEXT) == "https://sharey.org/foobar"


def test_paste_returns_urls(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        json={
            "urls": ["https://sharey.org/foobar1", "https://sharey.org/foobar2"]
        },
    )
    assert (
        paster.paste("test data", Syntax.TEXT) == "https://sharey.org/foobar1"
    )


def test_paste_returns_no_url(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add("POST", "https://sharey.org/api/paste", json={})

    with pytest.raises(sharey.ShareyApiError, match="no URL"):
        paster.paste("test data", Syntax.TEXT)


def test_data_params(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    body: str | bytes | None = None

    def req_cb(req: PreparedRequest) -> tuple[int, Mapping[str, str], str]:
        nonlocal body
        body = _get_body(req.body)
        return 200, {}, json.dumps({"url": "https://sharey.org/foobar"})

    mock_requests.add_callback(
        "POST", "https://sharey.org/api/paste", callback=req_cb
    )

    assert paster.paste("test data", Syntax.TEXT) == "https://sharey.org/foobar"
    assert body is not None
    assert json.loads(body) == {"content": "test data"}


@pytest.mark.parametrize(
    ("data", "char", "truncated"),
    [
        ("a" * 1_000_000, "a", False),
        ("a" * 1_000_001, "a", True),
        # The limit is in characters, not bytes
        (("\u2603" * 1_000_000).encode(), "\u2603", False),
        (("\u2603" * 1_000_001).encode(), "\u2603", True),
    ],
    ids=["at_limit", "too_long", "at_limit_bytes", "too_long_bytes"],
)
def test_long_paste(
    mock_requests: RequestsMock,
    paster: sharey.Sharey,
    data: str | bytes,
    char: str,
    truncated: bool,
) -> None:
    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        json={"url": "https://sharey.org/foobar"},
    )
    assert paster.paste(data, Syntax.TEXT) == "https://sharey.org/foobar"
    body = _get_body(mock_requests.calls[0].request.body)
    assert body is not None
    content = json.loads(body)["content"]
    # The message has to fit in the limit too
    assert len(content) == 1_000_000
    message = content.lstrip(char)
    assert message == (
        "\n[Truncated, the limit is 1,000,000 characters]" if truncated else ""
    )


def test_paste_error(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    with pytest.raises(web.ServiceError):
        paster.paste("test data", Syntax.TEXT)

    mock_requests.add("POST", "https://sharey.org/api/paste", status=500)

    with pytest.raises(web.ServiceHTTPError):
        paster.paste("test data", Syntax.TEXT)


def test_paste_error_response_is_preserved(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        status=400,
        json={"error": "There was an error beep boop"},
    )

    with pytest.raises(
        sharey.ShareyApiError, match="There was an error beep boop"
    ):
        paster.paste("test data", Syntax.TEXT)


def test_paste_error_bad_format_raises_status(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add(
        "POST", "https://sharey.org/api/paste", status=400, json={"url": [{}]}
    )

    with pytest.raises(web.ServiceHTTPError, match="400"):
        paster.paste("test data", Syntax.TEXT)


def test_paste_error_bad_format_no_status_raises_validation_error(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add(
        "POST", "https://sharey.org/api/paste", status=200, json={"url": [{}]}
    )

    with pytest.raises(web.ServiceError) as exc:
        paster.paste("test data", Syntax.TEXT)

    assert isinstance(exc.value.__cause__, ValidationError)


def test_paste_error_on_success_status_still_raises(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        status=200,
        json={"error": "foobar 1 2 3"},
    )

    with pytest.raises(sharey.ShareyApiError, match="foobar 1 2 3"):
        paster.paste("test data", Syntax.TEXT)


def test_paste_error_success_response_with_error_status_still_raises(
    mock_requests: RequestsMock, paster: sharey.Sharey
) -> None:
    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        status=400,
        json={"url": "https://my.invalid/foobar"},
    )

    with pytest.raises(web.ServiceHTTPError, match="400"):
        paster.paste("test data", Syntax.TEXT)
