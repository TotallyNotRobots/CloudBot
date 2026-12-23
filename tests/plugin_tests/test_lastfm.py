from __future__ import annotations

from json import JSONDecodeError
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
import requests
from requests import HTTPError
from responses import RequestsMock
from responses.matchers import query_param_matcher

from cloudbot.event import CommandEvent, Event
from plugins import lastfm
from tests.util import with_frozen_time, wrap_hook_response
from tests.util.mock_db import MockDB, with_mock_db

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot, MockBotFactory


def test_get_account(mock_db: MockDB) -> None:
    mock_db.create_table(lastfm.LastfmAccount)
    mock_db.add_row(lastfm.LastfmAccount, nick="foo", acc="bar")
    lastfm.load_cache(mock_db.session())

    assert lastfm.get_account("foo", "baz") == "bar"
    assert lastfm.get_account("FOO", "baz") == "bar"
    assert lastfm.get_account("foo1", "baz") == "baz"
    assert lastfm.get_account("foo1", "baa") == "baa"


@pytest.mark.asyncio
async def test_api(mock_bot_factory: MockBotFactory) -> None:
    _ = mock_bot_factory(config={"api_keys": {"lastfm": "hunter20"}})

    with RequestsMock() as reqs:
        with pytest.raises(requests.ConnectionError):
            lastfm.api_request("hunter20", "track.getTopTags")

        reqs.add(
            "GET", "http://ws.audioscrobbler.com/2.0/", json={"data": "thing"}
        )

        res, _ = lastfm.api_request("hunter20", "track.getTopTags")

        assert res["data"] == "thing"

    with RequestsMock() as reqs:
        reqs.add(
            "GET", "http://ws.audioscrobbler.com/2.0/", body="<html></html>"
        )

        with pytest.raises(JSONDecodeError):
            lastfm.api_request("hunter20", "track.getTopTags")

    with RequestsMock() as reqs:
        reqs.add(
            "GET",
            "http://ws.audioscrobbler.com/2.0/",
            body="<html></html>",
            status=403,
        )

        with pytest.raises(HTTPError):
            lastfm.api_request("hunter20", "track.getTopTags")


def test_api_error_message(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        "http://ws.audioscrobbler.com/2.0/",
        json={"error": 10, "message": "Invalid API Key"},
    )

    _, error = lastfm.api_request("hunter20", "track.getTopTags")

    assert error == "Error: Invalid API Key."


def test_getartisttags(mock_requests: RequestsMock) -> None:
    url = "http://ws.audioscrobbler.com/2.0/"
    mock_requests.add(
        "GET",
        url,
        json={"toptags": {}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": "foobar",
                    "autocorrect": 1,
                    "method": "artist.getTopTags",
                    "api_key": "APIKEY",
                }
            )
        ],
    )
    res = lastfm.getartisttags("APIKEY", "foobar")
    assert res == "no tags"


class TestGetArtistTags:
    url = "http://ws.audioscrobbler.com/2.0/"

    def get_params(self) -> dict[str, str]:
        return {
            "format": "json",
            "artist": "foobar",
            "autocorrect": "1",
            "method": "artist.getTopTags",
            "api_key": "APIKEY",
        }

    def get_tags(self) -> str:
        return lastfm.getartisttags("APIKEY", "foobar")

    def test_missing_tags(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET",
            self.url,
            json={"toptags": {}},
            match=[query_param_matcher(self.get_params())],
        )
        res = self.get_tags()
        assert res == "no tags"

    def test_no_tags(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET",
            self.url,
            json={"toptags": {"tags": []}},
            match=[query_param_matcher(self.get_params())],
        )
        res = self.get_tags()
        assert res == "no tags"

    def test_non_existent_artist(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET",
            self.url,
            json={"error": 6, "message": "Missing artist."},
            match=[query_param_matcher(self.get_params())],
        )
        res = self.get_tags()
        assert res == "no tags"

    def test_tags(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET",
            self.url,
            json={
                "toptags": {
                    "tag": [
                        {"name": name}
                        for name in [
                            "foobar",
                            "tag2",
                            "seen live",
                            "tag4",
                            "tag5",
                            "tag6",
                            "tag7",
                        ]
                    ]
                }
            },
            match=[query_param_matcher(self.get_params())],
        )
        res = self.get_tags()
        assert res == "tag2, tag4, tag5, tag6"


def test_gettracktags(mock_requests: RequestsMock) -> None:
    url = "http://ws.audioscrobbler.com/2.0/"
    mock_requests.add(
        "GET",
        url,
        json={"toptags": {}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": "foobar",
                    "autocorrect": 1,
                    "track": "foobaz",
                    "method": "track.getTopTags",
                    "api_key": "APIKEY",
                }
            )
        ],
    )
    res = lastfm.gettracktags("APIKEY", "foobar", "foobaz")
    assert res == "no tags"


class TestCheckKeyAndUser:
    def test_text(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        mock_db.create_table(lastfm.LastfmAccount)
        mock_db.add_row(lastfm.LastfmAccount, nick="foo", acc="bar")
        mock_bot.config_manager.update({"api_keys": {"lastfm": "APIKEY"}})
        lastfm.load_cache(mock_db.session())

        res, err = lastfm.check_key_and_user(mock_bot, "foo", "baz")
        assert err is None
        assert res == ("baz", "APIKEY")

    def test_db_lookup(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        mock_db.create_table(lastfm.LastfmAccount)
        mock_db.add_row(lastfm.LastfmAccount, nick="foo", acc="bar")
        mock_bot.config_manager.update({"api_keys": {"lastfm": "APIKEY"}})
        lastfm.load_cache(mock_db.session())

        res, err = lastfm.check_key_and_user(mock_bot, "foo", "")
        assert err is None
        assert res == ("bar", "APIKEY")

    def test_missing_user(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        mock_db.create_table(lastfm.LastfmAccount)
        mock_db.add_row(lastfm.LastfmAccount, nick="foo", acc="bar")
        mock_bot.config_manager.update({"api_keys": {"lastfm": "APIKEY"}})
        lastfm.load_cache(mock_db.session())

        res, err = lastfm.check_key_and_user(mock_bot, "foo1", "")
        assert res == (None, None)
        expected = "No last.fm username specified and no last.fm username is set in the database."
        assert err == expected

    @with_mock_db()
    def test_no_key(self, mock_bot: MockBot) -> None:
        res, err = lastfm.check_key_and_user(mock_bot, "foo", "baz")
        assert res == (None, None)
        assert err == "Error: No API key set."


class TestTopArtists:
    def test_topweek_self(
        self, mock_requests: RequestsMock, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.create_table(lastfm.LastfmAccount)
        mock_db.add_row(lastfm.LastfmAccount, nick="foo", acc="bar")
        mock_bot.config_manager.update({"api_keys": {"lastfm": "APIKEY"}})

        lastfm.load_cache(mock_db.session())

        mock_requests.add(
            "GET",
            "http://ws.audioscrobbler.com/2.0/",
            match=[
                query_param_matcher(
                    {
                        "format": "json",
                        "user": "bar",
                        "limit": "10",
                        "period": "7day",
                        "method": "user.gettopartists",
                        "api_key": "APIKEY",
                    }
                )
            ],
            json={
                "topartists": {
                    "artist": [
                        {"name": "foo", "playcount": 5},
                        {"name": "bar", "playcount": 2},
                    ]
                }
            },
        )

        out = lastfm.topweek("", "foo", mock_bot)

        assert out == "b\u200bar's favorite artists: foo [5] bar [2] "


class TestTopTrack:
    def test_toptrack_self(
        self, mock_requests: RequestsMock, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.create_table(lastfm.LastfmAccount)
        mock_db.add_row(lastfm.LastfmAccount, nick="foo", acc="bar")
        mock_bot.config_manager.update({"api_keys": {"lastfm": "APIKEY"}})
        lastfm.load_cache(mock_db.session())

        mock_requests.add(
            "GET",
            "http://ws.audioscrobbler.com/2.0/",
            match=[
                query_param_matcher(
                    {
                        "format": "json",
                        "user": "bar",
                        "limit": "5",
                        "method": "user.gettoptracks",
                        "api_key": "APIKEY",
                    }
                )
            ],
            json={
                "toptracks": {
                    "track": [
                        {
                            "name": "some song",
                            "artist": {"name": "some artist"},
                            "playcount": 10,
                        }
                    ]
                }
            },
        )

        out = lastfm.toptrack("", "foo", mock_bot)

        expected = "b\u200bar's favorite songs: some song by some artist listened to 10 times. "

        assert out == expected


@pytest.mark.asyncio
@with_frozen_time()
async def test_save_account(
    mock_db: MockDB,
    mock_requests: RequestsMock,
    mock_bot_factory: MockBotFactory,
) -> None:
    mock_db.create_table(lastfm.LastfmAccount)
    lastfm.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={"api_keys": {"lastfm": "APIKEY"}})
    hook = MagicMock()
    event = CommandEvent(
        hook=hook,
        text="myaccount",
        triggered_command="np",
        cmd_prefix=".",
        base_event=Event(
            nick="foo", conn=MagicMock(), bot=mock_bot, hook=MagicMock()
        ),
    )

    event.db = mock_db.session()

    track_name = "some track"
    artist_name = "bar"
    mock_requests.add(
        "GET",
        "http://ws.audioscrobbler.com/2.0/",
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "user": "myaccount",
                    "limit": "1",
                    "method": "user.getrecenttracks",
                    "api_key": "APIKEY",
                }
            )
        ],
        json={
            "recenttracks": {
                "track": [
                    {
                        "name": track_name,
                        "album": {"#text": "foo"},
                        "artist": {"#text": artist_name},
                        "date": {"uts": 156432453},
                        "url": "https://example.com",
                    }
                ]
            }
        },
    )

    mock_requests.add(
        "GET",
        "http://ws.audioscrobbler.com/2.0/",
        json={"toptags": {"tag": [{"name": "thing"}]}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": artist_name,
                    "autocorrect": "1",
                    "track": track_name,
                    "method": "track.getTopTags",
                    "api_key": "APIKEY",
                }
            )
        ],
    )

    mock_requests.add(
        "GET",
        "http://ws.audioscrobbler.com/2.0/",
        json={"track": {"userplaycount": 3}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": artist_name,
                    "track": track_name,
                    "method": "track.getInfo",
                    "api_key": "APIKEY",
                    "username": "myaccount",
                }
            )
        ],
    )

    results = wrap_hook_response(lastfm.lastfm, event)
    assert mock_db.get_data(lastfm.LastfmAccount) == [("foo", "myaccount")]
    assert results == [
        (
            "return",
            'm\u200byaccount last listened to "some track" by \x02bar\x0f from the album \x02foo\x0f [playcount: 3] https://example.com (thing) (44 years and 8 months ago)',
        )
    ]


@pytest.mark.asyncio
@with_frozen_time()
async def test_update_account(
    mock_db: MockDB,
    mock_requests: RequestsMock,
    mock_bot_factory: MockBotFactory,
) -> None:
    mock_db.create_table(lastfm.LastfmAccount)
    mock_db.add_row(lastfm.LastfmAccount, nick="foo", acc="oldaccount")
    lastfm.load_cache(mock_db.session())
    mock_bot = mock_bot_factory(config={"api_keys": {"lastfm": "APIKEY"}})
    hook = MagicMock()
    event = CommandEvent(
        hook=hook,
        text="myaccount",
        triggered_command="np",
        cmd_prefix=".",
        base_event=Event(
            nick="foo", conn=MagicMock(), bot=mock_bot, hook=MagicMock()
        ),
    )

    event.db = mock_db.session()

    track_name = "some track"
    artist_name = "bar"
    mock_requests.add(
        "GET",
        "http://ws.audioscrobbler.com/2.0/",
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "user": "myaccount",
                    "limit": "1",
                    "method": "user.getrecenttracks",
                    "api_key": "APIKEY",
                }
            )
        ],
        json={
            "recenttracks": {
                "track": [
                    {
                        "name": track_name,
                        "album": {"#text": "foo"},
                        "artist": {"#text": artist_name},
                        "date": {"uts": 156432453},
                        "url": "https://example.com",
                    }
                ]
            }
        },
    )

    mock_requests.add(
        "GET",
        "http://ws.audioscrobbler.com/2.0/",
        json={"toptags": {"tag": [{"name": "thing"}]}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": artist_name,
                    "autocorrect": "1",
                    "track": track_name,
                    "method": "track.getTopTags",
                    "api_key": "APIKEY",
                }
            )
        ],
    )

    mock_requests.add(
        "GET",
        "http://ws.audioscrobbler.com/2.0/",
        json={"track": {"userplaycount": 3}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": artist_name,
                    "track": track_name,
                    "method": "track.getInfo",
                    "api_key": "APIKEY",
                    "username": "myaccount",
                }
            )
        ],
    )

    results = wrap_hook_response(lastfm.lastfm, event)
    assert mock_db.get_data(lastfm.LastfmAccount) == [("foo", "myaccount")]
    assert results == [
        (
            "return",
            'm\u200byaccount last listened to "some track" by \x02bar\x0f from the album \x02foo\x0f [playcount: 3] https://example.com (thing) (44 years and 8 months ago)',
        )
    ]
