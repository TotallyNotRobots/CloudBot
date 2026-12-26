from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from requests import RequestException

from cloudbot.event import CommandEvent, Event
from plugins import google_cse, keenable
from tests.util import HookResult, wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from responses import RequestsMock

    from tests.util.mock_bot import MockBot


def do_keenable(
    query: str, mock_bot: MockBot, results: list[HookResult] | None = None
) -> list[HookResult]:
    conn = MockClient(bot=mock_bot)
    event = CommandEvent(
        text=query,
        cmd_prefix=".",
        triggered_command="ks",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    return wrap_hook_response(keenable.keenable, event, results=results)


def _add_result(mock_requests: RequestsMock, url: str) -> None:
    mock_requests.add(
        "POST",
        url,
        json={
            "query": "foo",
            "results": [
                {
                    "title": "Foo title",
                    "url": "https://example.com/foo",
                    "snippet": "A foo\nsnippet",
                }
            ],
        },
    )


def test_not_configured(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    assert do_keenable("foo", mock_bot) == [("return", keenable.NO_KEY)]
    assert len(mock_requests.calls) == 0


def test_keyed_from_config(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    _add_result(mock_requests, keenable.API_SEARCH)

    res = do_keenable("foo", mock_bot)

    assert res == [
        (
            "return",
            'https://example.com/foo -- \x02Foo title\x02: "A foosnippet"',
        )
    ]
    request = mock_requests.calls[0].request
    assert request.headers["X-API-Key"] == "k"
    assert "X-Keenable-Title" not in request.headers


def test_env_key_ignored(
    mock_bot: MockBot,
    mock_requests: RequestsMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KEENABLE_API_KEY", "env-key")

    assert do_keenable("foo", mock_bot) == [("return", keenable.NO_KEY)]
    assert len(mock_requests.calls) == 0


def test_keyless_requires_explicit_opt_in(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update(
        {"plugins": {"keenable": {"keyless": False}}}
    )
    assert do_keenable("foo", mock_bot) == [("return", keenable.NO_KEY)]
    assert len(mock_requests.calls) == 0


def test_keyless_opt_in(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"plugins": {"keenable": {"keyless": True}}})
    _add_result(mock_requests, keenable.API_SEARCH_PUBLIC)

    res = do_keenable("foo", mock_bot)

    assert res == [
        (
            "return",
            'https://example.com/foo -- \x02Foo title\x02: "A foosnippet"',
        )
    ]
    request = mock_requests.calls[0].request
    assert request.headers["X-Keenable-Title"] == "CloudBot"
    assert "X-API-Key" not in request.headers


def test_key_preferred_over_keyless(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update(
        {
            "api_keys": {"keenable": "k"},
            "plugins": {"keenable": {"keyless": True}},
        }
    )
    _add_result(mock_requests, keenable.API_SEARCH)

    do_keenable("foo", mock_bot)

    assert mock_requests.calls[0].request.url == keenable.API_SEARCH


def test_no_results(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add("POST", keenable.API_SEARCH, json={"results": []})

    assert do_keenable("foo", mock_bot) == [("return", keenable.NO_RESULTS)]


def test_http_error(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add("POST", keenable.API_SEARCH, status=500)

    err_results: list[HookResult] = []
    with pytest.raises(RequestException):
        do_keenable("foo", mock_bot, results=err_results)

    assert err_results == [
        ("message", ("#foo", "(foobaruser) Error performing search."))
    ]


def test_missing_snippet(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add(
        "POST",
        keenable.API_SEARCH,
        json={"results": [{"title": "T", "url": "https://example.com"}]},
    )

    assert do_keenable("foo", mock_bot) == [
        (
            "return",
            'https://example.com -- \x02T\x02: "No description available."',
        )
    ]


def test_keyless_api_key_entry_ignored(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable_keyless": "true"}})

    assert do_keenable("foo", mock_bot) == [("return", keenable.NO_KEY)]
    assert len(mock_requests.calls) == 0


@pytest.mark.parametrize(
    "body",
    [
        {"results": "nope"},
        {"results": [{"title": "no url"}]},
        {"results": ["not an object"]},
        ["not", "an", "object"],
    ],
)
def test_response_schema_drift(
    mock_bot: MockBot, mock_requests: RequestsMock, body: Any
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add(
        "POST",
        keenable.API_SEARCH,
        json=body,  # pyrefly: ignore[explicit-any-use]
    )

    err_results: list[HookResult] = []
    with pytest.raises(ValidationError):
        do_keenable("foo", mock_bot, results=err_results)

    assert err_results == [
        ("message", ("#foo", "(foobaruser) Error performing search."))
    ]


def test_invalid_json(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add("POST", keenable.API_SEARCH, body="<html>")

    err_results: list[HookResult] = []
    with pytest.raises(ValidationError):
        do_keenable("foo", mock_bot, results=err_results)

    assert err_results == [
        ("message", ("#foo", "(foobaruser) Error performing search."))
    ]


def test_google_cse_unchanged() -> None:
    assert google_cse.API_CS == "https://www.googleapis.com/customsearch/v1"
