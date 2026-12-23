from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from responses.matchers import query_param_matcher

from cloudbot.event import CommandEvent, Event
from plugins import librefm
from tests.util import with_frozen_time, wrap_hook_response

if TYPE_CHECKING:
    from responses import RequestsMock

    from tests.util.mock_bot import MockBot, MockBotFactory
    from tests.util.mock_db import MockDB


def test_get_account(mock_db: MockDB) -> None:
    mock_db.create_table(librefm.LibrefmAccount)
    mock_db.add_row(librefm.LibrefmAccount, nick="foo", acc="bar")
    librefm.load_cache(mock_db.session())

    assert librefm.get_account("foo") == "bar"
    assert librefm.get_account("FOO") == "bar"
    assert librefm.get_account("foo1") is None
    assert librefm.get_account("foo1") is None


def test_getartisttags(mock_requests: RequestsMock) -> None:
    url = "https://libre.fm/2.0/"
    mock_requests.add(
        "GET",
        url,
        json={"toptags": {}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": "foobar",
                    "method": "artist.getTopTags",
                }
            )
        ],
    )
    res = librefm.getartisttags("foobar")
    assert res == "no tags"


class TestGetArtistTags:
    url = "https://libre.fm/2.0/"

    def get_params(self) -> dict[str, str]:
        return {
            "format": "json",
            "artist": "foobar",
            "method": "artist.getTopTags",
        }

    def get_tags(self) -> str:
        return librefm.getartisttags("foobar")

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
        assert res == "foobar, tag2, seen live, tag4"


class TestTopArtists:
    def test_topweek_self(
        self, mock_requests: RequestsMock, mock_db: MockDB
    ) -> None:
        mock_db.create_table(librefm.LibrefmAccount)
        mock_db.add_row(librefm.LibrefmAccount, nick="foo", acc="bar")
        librefm.load_cache(mock_db.session())

        mock_requests.add(
            "GET",
            "https://libre.fm/2.0/",
            match=[
                query_param_matcher(
                    {
                        "format": "json",
                        "user": "bar",
                        "limit": "10",
                        "period": "7day",
                        "method": "user.gettopartists",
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

        out = librefm.topweek("", "foo")

        assert out == "bar's favorite artists: foo [5] bar [2] "

    def test_self(self, mock_requests: RequestsMock, mock_db: MockDB) -> None:
        mock_db.create_table(librefm.LibrefmAccount)
        mock_db.add_row(librefm.LibrefmAccount, nick="foo", acc="bar")
        librefm.load_cache(mock_db.session())

        mock_requests.add(
            "GET",
            "https://libre.fm/2.0/",
            match=[
                query_param_matcher(
                    {
                        "format": "json",
                        "user": "bar",
                        "limit": "5",
                        "method": "user.gettopartists",
                    }
                )
            ],
            json={
                "topartists": {
                    "artist": [
                        {"name": "artist1", "playcount": 10},
                        {"name": "artist2", "playcount": 7},
                        {"name": "artist3", "playcount": 5},
                        {"name": "artist4", "playcount": 5},
                        {"name": "artist5", "playcount": 4},
                    ]
                }
            },
        )

        out = librefm.libretopartists("", "foo")

        expected = (
            "bar's favorite artists: artist1 listened to 10 times. "
            "artist2 listened to 7 times. artist3 listened to 5 times. "
            "artist4 listened to 5 times. artist5 listened to 4 times. "
        )

        assert out == expected

    def test_error(self, mock_requests: RequestsMock, mock_db: MockDB) -> None:
        mock_db.create_table(librefm.LibrefmAccount)
        mock_db.add_row(librefm.LibrefmAccount, nick="foo", acc="bar")
        librefm.load_cache(mock_db.session())

        mock_requests.add(
            "GET",
            "https://libre.fm/2.0/",
            match=[
                query_param_matcher(
                    {
                        "format": "json",
                        "user": "bar",
                        "limit": "5",
                        "method": "user.gettopartists",
                    }
                )
            ],
            json={"error": 2, "message": "Missing top tracks"},
        )

        out = librefm.libretopartists("", "foo")

        expected = "Error: Missing top tracks."

        assert out == expected


class TestTopTrack:
    def test_toptrack_self(
        self, mock_requests: RequestsMock, mock_db: MockDB
    ) -> None:
        mock_db.create_table(librefm.LibrefmAccount)
        mock_db.add_row(librefm.LibrefmAccount, nick="foo", acc="bar")
        librefm.load_cache(mock_db.session())

        mock_requests.add(
            "GET",
            "https://libre.fm/2.0/",
            match=[
                query_param_matcher(
                    {
                        "format": "json",
                        "user": "bar",
                        "limit": "5",
                        "method": "user.gettoptracks",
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

        out = librefm.toptrack("", "foo")

        expected = "bar's favorite songs: some song by some artist listened to 10 times. "

        assert out == expected

    def test_toptrack_error(
        self, mock_requests: RequestsMock, mock_db: MockDB
    ) -> None:
        mock_db.create_table(librefm.LibrefmAccount)
        mock_db.add_row(librefm.LibrefmAccount, nick="foo", acc="bar")
        librefm.load_cache(mock_db.session())

        mock_requests.add(
            "GET",
            "https://libre.fm/2.0/",
            match=[
                query_param_matcher(
                    {
                        "format": "json",
                        "user": "bar",
                        "limit": "5",
                        "method": "user.gettoptracks",
                    }
                )
            ],
            json={"error": 2, "message": "Missing top tracks"},
        )

        out = librefm.toptrack("", "foo")

        expected = "Error: Missing top tracks."

        assert out == expected


@with_frozen_time()
def test_now_playing_no_plays(
    mock_db: MockDB, mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_db.create_table(librefm.LibrefmAccount)
    librefm.load_cache(mock_db.session())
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

    mock_requests.add(
        "GET",
        "https://libre.fm/2.0/",
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "user": "myaccount",
                    "limit": "1",
                    "method": "user.getrecenttracks",
                }
            )
        ],
        json={"error": {"#text": "Invalid resource specified", "code": "7"}},
    )

    results = wrap_hook_response(librefm.librefm, event)
    assert results == [
        ("return", "libre.fm Error: Invalid resource specified Code: 7.")
    ]
    assert mock_db.get_data(librefm.LibrefmAccount) == []


@with_frozen_time()
def test_save_account(
    mock_db: MockDB, mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_db.create_table(librefm.LibrefmAccount)
    librefm.load_cache(mock_db.session())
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
        "https://libre.fm/2.0/",
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "user": "myaccount",
                    "limit": "1",
                    "method": "user.getrecenttracks",
                }
            )
        ],
        json={
            "recenttracks": {
                "track": {
                    "name": track_name,
                    "album": {"#text": "foo"},
                    "artist": {"#text": artist_name},
                    "date": {"uts": 156432453},
                    "url": "https://example.com",
                }
            }
        },
    )

    mock_requests.add(
        "GET",
        "https://libre.fm/2.0/",
        json={"toptags": {"tag": [{"name": "thing"}]}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": artist_name,
                    "method": "artist.getTopTags",
                }
            )
        ],
    )

    results = wrap_hook_response(librefm.librefm, event)
    assert results == [
        (
            "return",
            'myaccount last listened to "some track" by \x02bar\x0f from the album \x02foo\x0f https://example.com (thing) (44 years and 8 months ago)',
        )
    ]
    assert mock_db.get_data(librefm.LibrefmAccount) == [("foo", "myaccount")]


@with_frozen_time()
def test_update_account(
    mock_db: MockDB, mock_bot: MockBot, mock_requests: RequestsMock
) -> None:
    mock_db.create_table(librefm.LibrefmAccount)
    mock_db.add_row(librefm.LibrefmAccount, nick="foo", acc="oldaccount")
    librefm.load_cache(mock_db.session())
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
        "https://libre.fm/2.0/",
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "user": "myaccount",
                    "limit": "1",
                    "method": "user.getrecenttracks",
                }
            )
        ],
        json={
            "recenttracks": {
                "track": {
                    "name": track_name,
                    "album": {"#text": "foo"},
                    "artist": {"#text": artist_name},
                    "date": {"uts": 156432453},
                    "url": "https://example.com",
                }
            }
        },
    )

    mock_requests.add(
        "GET",
        "https://libre.fm/2.0/",
        json={"toptags": {"tag": [{"name": "thing"}]}},
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": artist_name,
                    "method": "artist.getTopTags",
                }
            )
        ],
    )

    results = wrap_hook_response(librefm.librefm, event)
    assert results == [
        (
            "return",
            'myaccount last listened to "some track" by \x02bar\x0f from the album \x02foo\x0f https://example.com (thing) (44 years and 8 months ago)',
        )
    ]

    assert mock_db.get_data(librefm.LibrefmAccount) == [("foo", "myaccount")]


@pytest.mark.asyncio
@with_frozen_time()
@pytest.mark.usefixtures("patch_try_shorten")
async def test_displaybandinfo_no_tags(
    mock_db: MockDB,
    mock_requests: RequestsMock,
    mock_bot_factory: MockBotFactory,
) -> None:
    mock_bot = mock_bot_factory(db=mock_db)

    mock_db.create_table(librefm.LibrefmAccount)
    librefm.load_cache(mock_db.session())
    hook = MagicMock()
    event = CommandEvent(
        hook=hook,
        text="foobar",
        triggered_command="libreband",
        cmd_prefix=".",
        base_event=Event(
            nick="foo", conn=MagicMock(), bot=mock_bot, hook=MagicMock()
        ),
    )

    event.db = mock_db.session()

    mock_requests.add(
        "GET",
        "https://libre.fm/2.0/",
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": "foobar",
                    "autocorrect": "1",
                    "method": "artist.getInfo",
                }
            )
        ],
        json={
            "artist": {
                "bio": {"summary": "my summary"},
                "name": "foo BAR!",
                "url": "https://foo.invalid",
            }
        },
    )

    mock_requests.add(
        "GET",
        "https://libre.fm/2.0/",
        match=[
            query_param_matcher(
                {
                    "format": "json",
                    "artist": "foo BAR!",
                    "method": "artist.getTopTags",
                }
            )
        ],
        json={},
    )

    results = wrap_hook_response(librefm.displaybandinfo, event)
    assert results == [
        ("return", "foo BAR!: my summary https://foo.invalid (no tags)")
    ]
    assert mock_db.get_data(librefm.LibrefmAccount) == []
