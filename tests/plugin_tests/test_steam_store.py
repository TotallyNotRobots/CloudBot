from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from plugins import steam_store

if TYPE_CHECKING:
    from pydantic import JsonValue
    from responses import RequestsMock


@pytest.mark.parametrize(
    ("is_free", "price_now", "price_original", "price_str"),
    [
        (True, None, None, "\2free\2"),
        (False, 500, 500, "\x02$5.00\x02"),
        (False, 100, 500, "\x02$1.00\x02 (was \x02$5.00\x02)"),
    ],
)
def test_format_game(
    mock_requests: RequestsMock,
    is_free: bool,
    price_now: int | None,
    price_original: int | None,
    price_str: str,
) -> None:
    appid = "appid"
    data: dict[str, JsonValue] = {
        "name": "foo",
        "about_the_game": "<h1>foo</h1>bar",
        "genres": [{"description": "foobar"}, {"description": "foobar1"}],
        "release_date": {"coming_soon": False, "date": "10/24/16"},
        "is_free": is_free,
        "steam_appid": "foobar",
    }
    if price_now:
        data["price_overview"] = {"final": price_now, "initial": price_original}

    mock_requests.add(
        "GET",
        "http://store.steampowered.com/api/appdetails/?appids=appid",
        json={appid: {"data": data}},
    )
    res = steam_store.format_game(appid)

    parts = [
        "\x02foo\x02",
        "foobar",
        "\x02foobar, foobar1\x02",
        "released \x0210/24/16\x02",
        price_str,
        "http://store.steampowered.com/app/foobar/",
    ]
    assert res == " - ".join(filter(None, parts))


class TestURLRegex:
    @pytest.mark.parametrize(
        ("text", "value"),
        [
            ("https://store.steampowered.com/app/440", "440"),
            ("http://store.steampowered.com/app/440", "440"),
            ("://store.steampowered.com/app/440", "440"),
            ("store.steampowered.com/app/440", "440"),
            (
                "look at https://store.steampowered.com/app/440 it is good",
                "440",
            ),
            ("look at store.steampowered.com/app/440 it is good", "440"),
            ("(store.steampowered.com/app/440)", "440"),
            ("https://store.steampowered.com/app/440/Team_Fortress_2/", "440"),
            (
                "https://store.steampowered.com/app/1 https://store.steampowered.com/app/2",
                "2",
            ),
            (
                "https://store.steampowered.com/app/1 store.steampowered.com/app/2",
                "1",
            ),
        ],
    )
    def test_match(self, text: str, value: str) -> None:
        match = steam_store.steam_re.search(text)
        assert match is not None
        assert match.group(1) == value

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "https://fakestore.steampowered.com/app/440",
            "fakestore.steampowered.com/app/440",
            "fake-store.steampowered.com/app/440",
            "https://storexsteampowered.com/app/440",
            "https://store.steampowered.com.example.com/app/440",
            "https://example.com/store.steampowered.com/app/440",
            "https://example.com/?u=store.steampowered.com/app/440",
            "foo@store.steampowered.com/app/440",
        ],
    )
    def test_no_match(self, text: str) -> None:
        assert steam_store.steam_re.search(text) is None
