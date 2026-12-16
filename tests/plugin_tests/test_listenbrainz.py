"""listenbrainz plugin tests."""

from __future__ import annotations

from json import JSONDecodeError
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
import requests
from responses import RequestsMock
from responses.matchers import query_param_matcher

from cloudbot.event import CommandEvent, Event
from plugins import listenbrainz
from tests.util import with_frozen_time, wrap_hook_response

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot, MockBotFactory
    from tests.util.mock_db import MockDB


API_URL = "https://api.listenbrainz.org/1"

DOC = (
    "[user] [dontsave] - displays the now playing (or last played) track "
    "of ListenBrainz user [user]"
)


def test_get_account(mock_db: MockDB) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    mock_db.add_row(listenbrainz.ListenbrainzAccount, nick="foo", acc="bar")
    listenbrainz.load_cache(mock_db.session())

    assert listenbrainz.get_account("foo", "baz") == "bar"
    assert listenbrainz.get_account("FOO", "baz") == "bar"
    assert listenbrainz.get_account("foo1", "baz") == "baz"
    assert listenbrainz.get_account("foo1", "baa") == "baa"


@pytest.mark.asyncio
async def test_api(mock_bot_factory: MockBotFactory) -> None:
    _ = mock_bot_factory(config={})

    with RequestsMock() as reqs:
        with pytest.raises(requests.ConnectionError):
            listenbrainz.api_request("/user/foobar/listens")

        reqs.add(
            "GET",
            f"{API_URL}/user/foobar/listens",
            json={"payload": {"listens": []}},
        )
        res, err = listenbrainz.api_request("/user/foobar/listens")
        assert err is None
        assert res == {"payload": {"listens": []}}

    with RequestsMock() as reqs:
        reqs.add("GET", f"{API_URL}/user/foobar/listens", body="<html></html>")
        with pytest.raises(JSONDecodeError):
            listenbrainz.api_request("/user/foobar/listens")

    with RequestsMock() as reqs:
        reqs.add(
            "GET",
            f"{API_URL}/user/foobar/listens",
            body="<html></html>",
            status=403,
        )
        with pytest.raises(requests.HTTPError):
            listenbrainz.api_request("/user/foobar/listens")


def test_api_error_message(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        f"{API_URL}/user/foobar/listens",
        json={"code": 404, "error": "Cannot find user: foobar"},
    )
    _, err = listenbrainz.api_request("/user/foobar/listens")
    assert err == "ListenBrainz error: Cannot find user: foobar."


def _make_event(bot: MockBot, text: str, nick: str = "foo") -> CommandEvent:
    hook = MagicMock()
    hook.doc = DOC
    return CommandEvent(
        bot=bot,
        hook=hook,
        text=text,
        triggered_command="listenbrainz",
        cmd_prefix=".",
        base_event=Event(
            nick=nick, conn=MagicMock(), bot=bot, hook=MagicMock()
        ),
    )


def _add_now_playing_playback(
    reqs: RequestsMock, user: str, playing_now: bool, listened_at: int
) -> None:
    reqs.add(
        "GET",
        f"{API_URL}/user/{user}/playing-now",
        match=[query_param_matcher({"limit": "1"})],
        json={
            "payload": {
                "count": 1,
                "listens": [
                    {
                        "playing_now": playing_now,
                        "listened_at": listened_at,
                        "track_metadata": {
                            "artist_name": "some artist",
                            "release_name": "some album",
                            "track_name": "some track",
                        },
                        "user_name": user,
                    }
                ],
                "playing_now": playing_now,
                "user_id": user,
            }
        },
    )


def _add_empty_now_playing(
    reqs: RequestsMock, user: str, playing_now: bool = False
) -> None:
    """Mock playing-now for a user with no now-playing event."""
    reqs.add(
        "GET",
        f"{API_URL}/user/{user}/playing-now",
        match=[query_param_matcher({"limit": "1"})],
        json={
            "payload": {
                "count": 0,
                "listens": [],
                "playing_now": playing_now,
                "user_id": user,
            }
        },
    )


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_now_playing(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})
    _add_now_playing_playback(mock_requests, "mockuser", True, 156432453)

    event = _make_event(mock_bot, "mockuser")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [
        (
            "return",
            (
                "m\u200bockuser is listening to "
                '"some track" by \x02some artist\x0f '
                "from the album \x02some album\x0f."
            ),
        )
    ]
    assert mock_db.get_data(listenbrainz.ListenbrainzAccount) == [
        ("foo", "mockuser")
    ]


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_last_listened(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})
    _add_empty_now_playing(mock_requests, "mockuser")
    mock_requests.add(
        "GET",
        f"{API_URL}/user/mockuser/listens",
        match=[query_param_matcher({"limit": "1"})],
        json={
            "payload": {
                "count": 1,
                "listens": [
                    {
                        "listened_at": 156432453,
                        "track_metadata": {
                            "artist_name": "some artist",
                            "release_name": "some album",
                            "track_name": "some track",
                        },
                        "user_name": "mockuser",
                    }
                ],
                "user_id": "mockuser",
            }
        },
    )

    event = _make_event(mock_bot, "mockuser")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [
        (
            "return",
            (
                "m\u200bockuser last listened to "
                '"some track" by \x02some artist\x0f '
                "from the album \x02some album\x0f "
                "(44 years and 8 months ago)"
            ),
        )
    ]
    assert mock_db.get_data(listenbrainz.ListenbrainzAccount) == [
        ("foo", "mockuser")
    ]


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_stale_now_playing(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
) -> None:
    # LB can report playing_now=true with an empty listens array (e.g. a
    # now-playing state with no event details); that must fall back to the
    # history endpoint instead of claiming there are no recent tracks.
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})
    mock_requests.add(
        "GET",
        f"{API_URL}/user/mockuser/playing-now",
        match=[query_param_matcher({"limit": "1"})],
        json={
            "payload": {
                "count": 0,
                "listens": [],
                "playing_now": True,
                "user_id": "mockuser",
            }
        },
    )
    mock_requests.add(
        "GET",
        f"{API_URL}/user/mockuser/listens",
        match=[query_param_matcher({"limit": "1"})],
        json={
            "payload": {
                "count": 1,
                "listens": [
                    {
                        "listened_at": 156432453,
                        "track_metadata": {
                            "artist_name": "some artist",
                            "release_name": "some album",
                            "track_name": "some track",
                        },
                        "user_name": "mockuser",
                    }
                ],
                "user_id": "mockuser",
            }
        },
    )

    event = _make_event(mock_bot, "mockuser")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [
        (
            "return",
            (
                "m\u200bockuser last listened to "
                '"some track" by \x02some artist\x0f '
                "from the album \x02some album\x0f "
                "(44 years and 8 months ago)"
            ),
        )
    ]
    assert mock_db.get_data(listenbrainz.ListenbrainzAccount) == [
        ("foo", "mockuser")
    ]


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_update_account(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    mock_db.add_row(
        listenbrainz.ListenbrainzAccount, nick="foo", acc="oldaccount"
    )
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})
    _add_now_playing_playback(mock_requests, "mockuser", True, 156432453)

    event = _make_event(mock_bot, "mockuser")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [
        (
            "return",
            (
                "m\u200bockuser is listening to "
                '"some track" by \x02some artist\x0f '
                "from the album \x02some album\x0f."
            ),
        )
    ]
    assert mock_db.get_data(listenbrainz.ListenbrainzAccount) == [
        ("foo", "mockuser")
    ]


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_no_recent_tracks(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})
    mock_requests.add(
        "GET",
        f"{API_URL}/user/mockuser/playing-now",
        match=[query_param_matcher({"limit": "1"})],
        json={
            "payload": {
                "count": 0,
                "listens": [],
                "playing_now": False,
                "user_id": "mockuser",
            }
        },
    )
    mock_requests.add(
        "GET",
        f"{API_URL}/user/mockuser/listens",
        match=[query_param_matcher({"limit": "1"})],
        json={"payload": {"count": 0, "listens": [], "user_id": "mockuser"}},
    )

    event = _make_event(mock_bot, "mockuser")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [
        ("return", 'No recent tracks for user "m\u200bockuser" found.')
    ]
    assert mock_db.get_data(listenbrainz.ListenbrainzAccount) == []


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_unknown_user(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})

    mock_requests.add(
        "GET",
        f"{API_URL}/user/unknown/playing-now",
        json={"code": 404, "error": "Cannot find user: unknown"},
        status=404,
    )

    event = _make_event(mock_bot, "unknown")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [
        ("return", "ListenBrainz error: Cannot find user: unknown.")
    ]


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_no_account(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})

    event = _make_event(mock_bot, "")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [("notice_or_pm", ("foo", f".listenbrainz {DOC}"))]
    assert mock_db.get_data(listenbrainz.ListenbrainzAccount) == []


@pytest.mark.asyncio
@with_frozen_time()
async def test_listenbrainz_dontsave(
    mock_db: MockDB,
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
) -> None:
    mock_db.create_table(listenbrainz.ListenbrainzAccount)
    listenbrainz.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={})
    _add_now_playing_playback(mock_requests, "mockuser", True, 156432453)

    event = _make_event(mock_bot, "mockuser dontsave")
    event.db = mock_db.session()

    results = wrap_hook_response(listenbrainz.listenbrainz, event)
    assert results == [
        (
            "return",
            (
                "m\u200bockuser is listening to "
                '"some track" by \x02some artist\x0f '
                "from the album \x02some album\x0f."
            ),
        )
    ]
    assert mock_db.get_data(listenbrainz.ListenbrainzAccount) == []
