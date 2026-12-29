from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from requests import RequestException

from cloudbot.event import CommandEvent, Event
from plugins import wikipedia
from tests.util import HookResult, wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from responses import RequestsMock

    from tests.util.mock_bot import MockBot


async def do_search(
    query: str, mock_bot: MockBot, results: list[HookResult] | None = None
) -> list[HookResult]:
    conn = await mock_bot.build_client(MockClient)

    cmd_event = CommandEvent(
        text=query,
        cmd_prefix=".",
        triggered_command="wiki",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )

    return wrap_hook_response(wikipedia.wiki, cmd_event, results=results)


def make_search_url(query) -> str:
    query = query.replace(" ", "+")
    return f"http://en.wikipedia.org/w/api.php?action=query&format=json&list=search&redirect=1&srsearch={query}"


async def test_search(mock_requests: RequestsMock, mock_bot: MockBot) -> None:
    err_results: list[HookResult] = []
    with pytest.raises(RequestException):
        await do_search(
            "some failed query", mock_bot=mock_bot, results=err_results
        )

    assert err_results == [
        ("message", ("#foo", "(foobaruser) Could not get Wikipedia page"))
    ]

    mock_requests.add(
        "GET", make_search_url("some search"), json={"query": {"search": []}}
    )

    results = await do_search("some search", mock_bot=mock_bot)

    assert results == [("return", "No results found.")]

    mock_requests.add(
        "GET",
        make_search_url("a search"),
        json={
            "query": {
                "search": [{"title": "Other title"}, {"title": "A title"}]
            }
        },
    )

    mock_requests.add(
        "GET",
        wikipedia.make_summary_url("Other title"),
        json={"type": "nonstandard"},
    )

    mock_requests.add(
        "GET",
        wikipedia.make_summary_url("A title"),
        json={
            "type": "standard",
            "extract": "Some description",
            "content_urls": {"desktop": {"page": "Some url"}},
        },
    )

    results = await do_search("a search", mock_bot=mock_bot)

    assert results == [("return", "A title :: Some description :: Some url")]

    mock_requests.replace(
        "GET",
        wikipedia.make_summary_url("A title"),
        json={
            "type": "standard",
            "extract": "",
            "content_urls": {"desktop": {"page": "Some url"}},
        },
    )

    results = await do_search("a search", mock_bot=mock_bot)

    assert results == [("return", "A title :: (No Summary) :: Some url")]
