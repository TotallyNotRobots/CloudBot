from __future__ import annotations

import json
from collections.abc import Iterable
from typing import TYPE_CHECKING

import pytest
from typing_extensions import Protocol, TypeVar, runtime_checkable

from cloudbot.util import web
from cloudbot.util.web import Syntax
from plugins.pastebins import sharey

if TYPE_CHECKING:
    from collections.abc import Mapping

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


def test_register() -> None:
    sharey.register()

    assert web.pastebins.get("sharey") is not None

    sharey.unregister()

    assert web.pastebins.get("sharey") is None


def test_paste(mock_requests: RequestsMock) -> None:
    sharey.register()

    paster = web.pastebins["sharey"]

    mock_requests.add(
        "POST",
        "https://sharey.org/api/paste",
        json={"url": "https://sharey.org/foobar"},
    )
    assert paster.paste("test data", Syntax.TEXT) == "https://sharey.org/foobar"
    sharey.unregister()


def test_data_params(mock_requests: RequestsMock) -> None:
    sharey.register()

    body: str | bytes | None = None

    def req_cb(req: PreparedRequest) -> tuple[int, Mapping[str, str], str]:
        nonlocal body
        body = _get_body(req.body)
        return 200, {}, json.dumps({"url": "https://sharey.org/foobar"})

    paster = web.pastebins["sharey"]
    mock_requests.add_callback(
        "POST", "https://sharey.org/api/paste", callback=req_cb
    )
    assert paster.paste("test data", Syntax.TEXT) == "https://sharey.org/foobar"
    assert body is not None
    assert json.loads(body) == {"content": "test data"}
    sharey.unregister()


def test_paste_error(mock_requests: RequestsMock) -> None:
    sharey.register()

    paster = web.pastebins["sharey"]

    with pytest.raises(web.ServiceError):
        paster.paste("test data", Syntax.TEXT)

    mock_requests.add("POST", "https://sharey.org/api/paste", status=500)

    with pytest.raises(web.ServiceHTTPError):
        paster.paste("test data", Syntax.TEXT)

    sharey.unregister()
