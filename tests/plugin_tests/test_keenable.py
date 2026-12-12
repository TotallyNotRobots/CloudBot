from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from plugins import google_cse, keenable

if TYPE_CHECKING:
    from responses import RequestsMock

    from tests.util.mock_bot import MockBot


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
    assert keenable.keenable("foo", mock_bot) == keenable.NO_KEY
    assert len(mock_requests.calls) == 0


def test_keyed_from_config(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    _add_result(mock_requests, keenable.API_SEARCH)

    res = keenable.keenable("foo", mock_bot)

    assert res == 'https://example.com/foo -- \x02Foo title\x02: "A foosnippet"'
    request = mock_requests.calls[0].request
    assert request.headers["X-API-Key"] == "k"
    assert "X-Keenable-Title" not in request.headers


def test_env_key_ignored(
    mock_bot: MockBot,
    mock_requests: RequestsMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KEENABLE_API_KEY", "env-key")

    assert keenable.keenable("foo", mock_bot) == keenable.NO_KEY
    assert len(mock_requests.calls) == 0


def test_keyless_requires_explicit_opt_in(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update(
        {"plugins": {"keenable": {"keyless": False}}}
    )
    assert keenable.keenable("foo", mock_bot) == keenable.NO_KEY
    assert len(mock_requests.calls) == 0


def test_keyless_opt_in(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"plugins": {"keenable": {"keyless": True}}})
    _add_result(mock_requests, keenable.API_SEARCH_PUBLIC)

    res = keenable.keenable("foo", mock_bot)

    assert res.startswith("https://example.com/foo -- ")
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

    keenable.keenable("foo", mock_bot)

    assert mock_requests.calls[0].request.url == keenable.API_SEARCH


def test_no_results(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add("POST", keenable.API_SEARCH, json={"results": []})

    assert keenable.keenable("foo", mock_bot) == "No results found."


def test_http_error(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add("POST", keenable.API_SEARCH, status=500)

    assert keenable.keenable("foo", mock_bot) == "Error performing search."


def test_missing_snippet(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add(
        "POST",
        keenable.API_SEARCH,
        json={"results": [{"title": "T", "url": "https://example.com"}]},
    )

    assert (
        keenable.keenable("foo", mock_bot)
        == 'https://example.com -- \x02T\x02: "No description available."'
    )


def test_keyless_api_key_entry_ignored(
    mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable_keyless": "true"}})

    assert keenable.keenable("foo", mock_bot) == keenable.NO_KEY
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
    mock_bot: MockBot, mock_requests: RequestsMock, body: object
) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add("POST", keenable.API_SEARCH, json=body)

    assert keenable.keenable("foo", mock_bot) == "Error performing search."


def test_invalid_json(mock_bot: MockBot, mock_requests: RequestsMock) -> None:
    mock_bot.config_manager.update({"api_keys": {"keenable": "k"}})
    mock_requests.add("POST", keenable.API_SEARCH, body="<html>")

    assert keenable.keenable("foo", mock_bot) == "Error performing search."


def test_google_cse_unchanged() -> None:

    assert google_cse.API_CS == "https://www.googleapis.com/customsearch/v1"
