from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from requests import HTTPError

from plugins import spotify

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from responses import RequestsMock

    from tests.util.mock_bot import MockBotFactory


@pytest.mark.parametrize(
    ("text", "item_type", "item_id"),
    [("open.spotify.com/user/foobar", "user", "foobar")],
)
def test_http_re(text: str, item_type, item_id) -> None:
    match = spotify.http_re.search(text)
    assert match
    assert match.group(1) == item_type
    assert match.group(2) == item_id


@pytest.mark.parametrize(
    ("text", "item_type", "item_id"),
    [("spotify:user:foobar", "user", "foobar")],
)
def test_spotify_re(text: str, item_type, item_id) -> None:
    match = spotify.spotify_re.search(text)
    assert match
    assert match.group(1) == item_type
    assert match.group(2) == item_id


@pytest.mark.parametrize(
    ("data", "item_type", "output"),
    [
        (
            {
                "display_name": "linuxdaemon",
                "external_urls": {
                    "spotify": "https://open.spotify.com/user/7777"
                },
                "followers": {"total": 2500},
                "uri": "spotify:user:7777",
            },
            "user",
            "\x02linuxdaemon\x02, Followers: \x022,500\x02",
        ),
        (
            {
                "name": "foobar",
                "artists": [{"name": "FooBar"}],
                "album": {"name": "Baz"},
            },
            "track",
            "\x02foobar\x02 by \x02FooBar\x02 from the album \x02Baz\x02",
        ),
    ],
)
def test_format_response(data, item_type, output) -> None:
    assert spotify._format_response(data, item_type) == output


@pytest.fixture
async def setup_api(
    mock_bot_factory: MockBotFactory, mock_requests: RequestsMock
) -> AsyncGenerator[None]:
    mock_bot = mock_bot_factory(
        config={
            "api_keys": {
                "spotify_client_id": "APIKEY",
                "spotify_client_secret": "APIKEY",
            }
        }
    )

    mock_requests.add(
        "POST",
        "https://accounts.spotify.com/api/token",
        json={"access_token": "foo", "expires_in": 3600},
    )

    spotify.api = spotify.SpotifyAPI()
    spotify.set_keys(mock_bot)

    yield
    spotify.api = spotify.SpotifyAPI()


@pytest.mark.usefixtures("setup_api")
def test_api_active() -> None:
    assert spotify.api


def test_api_inactive() -> None:
    spotify.api = spotify.SpotifyAPI()

    assert not spotify.api


@pytest.mark.usefixtures("setup_api")
def test_search_no_results(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        "https://api.spotify.com/v1/search",
        json={"users": {"items": []}},
    )

    reply = MagicMock()
    assert spotify._search("foo", "user", reply) is None

    reply.assert_not_called()

    no_user = "Unable to find matching user"

    assert spotify._format_search("foo", "user", reply) == no_user

    reply.assert_not_called()


@pytest.mark.parametrize(
    ("data", "output"),
    [
        (
            {
                "tracks": {
                    "items": [
                        {
                            "name": "foobar",
                            "artists": [{"name": "FooBar"}],
                            "album": {"name": "Baz"},
                            "external_urls": {
                                "spotify": "https://example.com/foo"
                            },
                            "uri": "spotify:track:6rqhFgbbKwnb9MLmUQDhG6",
                            "genres": ["Testing", "Bots", "Foo"],
                        }
                    ]
                }
            },
            "\x02foobar\x02 by \x02FooBar\x02 from the album \x02Baz\x02 - "
            "https://example.com/foo [spotify:track:6rqhFgbbKwnb9MLmUQDhG6]",
        )
    ],
)
@pytest.mark.usefixtures("setup_api")
def test_format_search_track(data, output, mock_requests: RequestsMock) -> None:
    mock_requests.add("GET", "https://api.spotify.com/v1/search", json=data)

    reply = MagicMock()

    assert spotify.spotify("foo", reply) == output

    reply.assert_not_called()


@pytest.mark.usefixtures("setup_api")
class TestSearchErrors:
    def test_status(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET", "https://api.spotify.com/v1/search", status=500
        )
        reply = MagicMock()
        with pytest.raises(HTTPError):
            spotify._search("foo", "track", reply)

        reply.assert_called_once_with("Could not get track information: 500")

    def test_no_response(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET", "https://api.spotify.com/v1/search", body=HTTPError("Failed")
        )
        reply = MagicMock()
        with pytest.raises(HTTPError, match="Failed"):
            spotify._search("foo", "track", reply)

        reply.assert_called_once_with(
            "Unknown HTTP error fetching track information"
        )


class TestHTTPRegex:
    @pytest.mark.parametrize(
        ("text", "value"),
        [
            ("https://open.spotify.com/track/abc123", ("track", "abc123")),
            ("open.spotify.com/track/abc123", ("track", "abc123")),
            (
                "look at https://open.spotify.com/track/abc123?si=1 it is good",
                ("track", "abc123"),
            ),
            (
                "https://open.spotify.com/track/abc123 https://open.spotify.com/album/5",
                ("track", "abc123"),
            ),
            ("open.spotify.com/album/5", ("album", "5")),
        ],
    )
    def test_match(self, text: str, value: tuple[str, str]) -> None:
        match = spotify.http_re.search(text)
        assert match is not None
        assert match.group(1, 2) == value

    @pytest.mark.parametrize(
        "text",
        [
            "https://fakeopen.spotify.com/track/abc",
            "fakeopen.spotify.com/track/abc",
            "https://openxspotify.com/track/abc",
            "https://example.com/open.spotify.com/track/abc",
            "https://open.spotify.com/playlist/abc",
        ],
    )
    def test_no_match(self, text: str) -> None:
        assert spotify.http_re.search(text) is None
