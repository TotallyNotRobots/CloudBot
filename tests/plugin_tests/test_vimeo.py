from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock

import pytest

from cloudbot.util import http
from plugins import vimeo


@pytest.fixture
def patch_get_json(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock(spec=http.get_json)
    monkeypatch.setattr(http, "get_json", mock)
    return mock


DATA = [
    {
        "id": 11235,
        "title": "A video title",
        "description": "Some video description",
        "url": "https://vimeo.com/112345",
        "upload_date": "2006-10-24 22:56:45",
        "user_id": 554,
        "user_name": "AUser",
        "user_url": "https://vimeo.com/user554",
        "stats_number_of_plays": 106,
        "stats_number_of_comments": 6,
        "duration": 44,
        "width": 320,
        "height": 240,
        "tags": "foo, bar",
        "embed_privacy": "anywhere",
    }
]


def test_no_data(patch_get_json: MagicMock) -> None:
    patch_get_json.return_value = list[Any]()

    result = vimeo.vimeo_url(vimeo.url_re.search("https://vimeo.com/1125483"))

    assert result is None


def test_no_likes(patch_get_json) -> None:
    patch_get_json.return_value = deepcopy(DATA)

    result = vimeo.vimeo_url(vimeo.url_re.search("https://vimeo.com/11235"))

    expected_parts = [
        "\x02A video title\x02",
        "length \x0244 seconds\x02",
        "\x020\x02 likes",
        "\x02106\x02 plays",
        "\x02AUser\x02 on \x022006-10-24 22:56:45\x02",
    ]

    expected = " - ".join(expected_parts)

    assert result == expected


def test_with_likes(patch_get_json) -> None:
    data = deepcopy(DATA)

    data[0]["stats_number_of_likes"] = 54

    patch_get_json.return_value = data

    result = vimeo.vimeo_url(vimeo.url_re.search("https://vimeo.com/11235"))

    expected_parts = [
        "\x02A video title\x02",
        "length \x0244 seconds\x02",
        "\x0254\x02 likes",
        "\x02106\x02 plays",
        "\x02AUser\x02 on \x022006-10-24 22:56:45\x02",
    ]

    expected = " - ".join(expected_parts)

    assert result == expected


class TestURLRegex:
    @pytest.mark.parametrize(
        ("text", "value"),
        [
            ("https://vimeo.com/2345", "2345"),
            ("http://vimeo.com/2345", "2345"),
            ("://vimeo.com/2345", "2345"),
            ("vimeo.com/2345", "2345"),
            ("look at https://vimeo.com/2345 it is good", "2345"),
            ("look at vimeo.com/2345 it is good", "2345"),
            ("(vimeo.com/2345)", "2345"),
            ("https://www.vimeo.com/11225", "11225"),
            ("www.vimeo.com/11225", "11225"),
            ("https://vimeo.com/1 https://vimeo.com/2", "1"),
        ],
    )
    def test_match(self, text: str, value: str) -> None:
        match = vimeo.url_re.search(text)
        assert match is not None
        assert match.group(1) == value

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "https://fakevimeo.com/2345",
            "fakevimeo.com/2345",
            "fake-vimeo.com/2345",
            "https://vimeoxcom/2345",
            "https://vimeo.com.example.com/2345",
            "https://vimeo.com/about",
        ],
    )
    def test_no_match(self, text: str) -> None:
        assert vimeo.url_re.search(text) is None
