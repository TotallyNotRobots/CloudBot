from __future__ import annotations

import asyncio
import json
from asyncio import AbstractEventLoop
from copy import deepcopy
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from googlemaps.exceptions import ApiError

from cloudbot.event import CommandEvent, Event
from cloudbot.util.func_utils import call_with_args
from plugins import weather
from tests.util import HookResult, get_data_file, wrap_hook_response_async
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Generator

    from responses import RequestsMock

    from tests.util.mock_bot import MockBot, MockBotFactory
    from tests.util.mock_db import MockDB


@pytest.mark.parametrize(
    ("bearing", "direction"),
    [
        (360, "N"),
        (0, "N"),
        (1, "N"),
        (15, "NNE"),
        (30, "NNE"),
        (45, "NE"),
        (60, "ENE"),
        (75, "ENE"),
        (90, "E"),
        (105, "ESE"),
        (120, "ESE"),
        (135, "SE"),
        (150, "SSE"),
        (165, "SSE"),
        (180, "S"),
        (348.75, "N"),
        (348.74, "NNW"),
    ],
)
def test_wind_direction(bearing, direction) -> None:
    assert weather.bearing_to_card(bearing) == direction


def test_wind_dir_error() -> None:
    with pytest.raises(ValueError, match="Invalid wind bearing"):
        weather.bearing_to_card(400)


@pytest.mark.parametrize(
    ("temp_f", "temp_c"), [(32, 0), (212, 100), (-40, -40)]
)
def test_temp_convert(temp_f, temp_c) -> None:
    assert weather.convert_f2c(temp_f) == temp_c


@pytest.mark.parametrize(
    ("mph", "kph"), [(0, 0), (20, 32.18688), (43, 69.201792)]
)
def test_mph_to_kph(mph, kph) -> None:
    assert weather.mph_to_kph(mph) == kph


def get_test_data() -> Any:
    return json.loads(get_data_file("owm.json").read_text(encoding="utf-8"))


def setup_api(
    mock_requests: RequestsMock,
    mock_db: MockDB,
    loop: AbstractEventLoop,
    mock_bot_factory: MockBotFactory,
) -> MockBot:
    mock_bot = mock_bot_factory(
        loop=loop,
        config={
            "api_keys": {
                "google_dev_key": "AIzatestapikey",
                "openweathermap": "abc12345" * 4,
            }
        },
        db=mock_db,
    )

    return_value = {
        "status": "OK",
        "results": [
            {
                "geometry": {"location": {"lat": 30.123, "lng": 123.456}},
                "formatted_address": "123 Test St, Example City, CA",
            }
        ],
    }
    mock_requests.add(
        "GET",
        "https://maps.googleapis.com/maps/api/geocode/json",
        json=return_value,
    )
    weather.create_maps_api(mock_bot)
    weather.create_owm_api(mock_bot)
    weather.location_cache.clear()

    return mock_bot


pytestmark = pytest.mark.usefixtures("patch_try_shorten")


async def test_rounding(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_bot = setup_api(
        mock_requests, mock_db, asyncio.get_running_loop(), mock_bot_factory
    )

    conn = await mock_bot.build_client(MockClient, name="foo")
    conn_name = conn.name

    cmd_event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(required_args=["db"]),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )

    weather.location_cache[(conn_name, "foobar")] = "test location"

    new_data = deepcopy(get_test_data())  # pyrefly: ignore[explicit-any-use]

    new_data["current"]["temp"] = 273.0944

    mock_requests.add(
        "GET",
        "https://api.openweathermap.org/data/3.0/onecall?"
        "APPID=abc12345abc12345abc12345abc12345&lang=en&lon=123.456&lat=30.123&exclude=minutely%2Chourly",
        json=new_data,
    )

    out_text = (
        "(foobar) \x02Current\x02: Clouds, 32F/0C\x0f; \x02High\x02: 80F/26C\x0f; "
        "\x02Low\x02: 78F/26C\x0f; \x02Humidity\x02: 77%\x0f; "
        "\x02Wind\x02: 17MPH/27KPH N\x0f "
        "-- 123 Test St, Example City, CA - "
        "(\x1dTo get a forecast, use .fc\x1d)"
    )

    calls: list[HookResult] = [HookResult("message", ("#foo", out_text))]

    assert await wrap_hook_response_async(weather.weather, cmd_event) == calls


async def test_no_keys(mock_bot: MockBot) -> None:
    weather.create_maps_api(mock_bot)
    weather.create_owm_api(mock_bot)
    weather.location_cache.clear()
    assert weather.data.maps_api is None
    assert weather.data.owm_api is None


async def test_weather_no_args(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_bot = setup_api(
        mock_requests, mock_db, asyncio.get_running_loop(), mock_bot_factory
    )

    assert weather.find_location("Foo Bar") == {
        "lat": 30.123,
        "lng": 123.456,
        "address": "123 Test St, Example City, CA",
    }

    conn = await mock_bot.build_client(MockClient)
    cmd_event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )

    cmd_event.hook.required_args = ["db"]
    cmd_event.hook.doc = "- foobar"

    assert await wrap_hook_response_async(weather.weather, cmd_event) == [
        ("notice_or_pm", ("foobar", ".we - foobar"), {})
    ]


async def test_find_location(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_bot = setup_api(
        mock_requests, mock_db, asyncio.get_running_loop(), mock_bot_factory
    )

    assert weather.find_location("Foo Bar") == {
        "lat": 30.123,
        "lng": 123.456,
        "address": "123 Test St, Example City, CA",
    }

    conn = await mock_bot.build_client(MockClient, name="foo")
    cmd_event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )

    cmd_event.hook.required_args = ["db"]
    cmd_event.hook.doc = "- foobar"

    weather.location_cache[(conn.name, "foobar")] = "test location"

    mock_requests.add(
        "GET",
        "https://api.openweathermap.org/data/3.0/onecall?"
        "APPID=abc12345abc12345abc12345abc12345&lang=en&lon=123.456&lat=30.123&exclude=minutely%2Chourly",
        json=get_test_data(),
    )
    assert await wrap_hook_response_async(weather.weather, cmd_event) == [
        (
            "message",
            (
                "#foo",
                "(foobar) \x02Current\x02: Clouds, 78F/26C\x0f; \x02High\x02: 80F/26C\x0f; "
                "\x02Low\x02: 78F/26C\x0f; \x02Humidity\x02: 77%\x0f; "
                "\x02Wind\x02: 17MPH/27KPH N\x0f "
                "-- 123 Test St, Example City, CA - "
                "(\x1dTo get a forecast, use .fc\x1d)",
            ),
            {},
        )
    ]
    assert await wrap_hook_response_async(weather.forecast, cmd_event) == [
        (
            "message",
            (
                "#foo",
                "(foobar) \x02Today\x02: Clouds; High: 80F/26C; Low: 78F/26C; "
                "Humidity: 77%; Wind: 19MPH/31KPH NNE | "
                "\x02Tomorrow\x02: Rain; High: 82F/28C; "
                "Low: 78F/26C; Humidity: 73%; Wind: 22MPH/35KPH ENE "
                "-- 123 Test St, Example City, CA",
            ),
            {},
        )
    ]


async def test_api_error(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_bot = setup_api(
        mock_requests, mock_db, asyncio.get_running_loop(), mock_bot_factory
    )

    conn = await mock_bot.build_client(MockClient, name="foo")
    conn_name = conn.name

    cmd_event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )

    cmd_event.hook.required_args = ["db"]
    cmd_event.hook.doc = "- foobar"

    weather.location_cache[(conn_name, "foobar")] = "test location"

    mock_requests.reset()
    mock_requests.add(
        "GET",
        "https://maps.googleapis.com/maps/api/geocode/json",
        json={"status": "foobar"},
    )

    response: list[HookResult] = []
    with pytest.raises(ApiError):
        await wrap_hook_response_async(weather.weather, cmd_event, response)

    assert response == [
        ("message", ("#foo", "(foobar) API Error occurred."), {})
    ]


async def test_no_owm_key(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_bot = setup_api(
        mock_requests, mock_db, asyncio.get_running_loop(), mock_bot_factory
    )

    conn = await mock_bot.build_client(MockClient, name="foo")
    conn_name = conn.name

    cmd_event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )

    cmd_event.hook.required_args = ["db"]
    cmd_event.hook.doc = "- foobar"

    weather.location_cache[(conn_name, "foobar")] = "test location"

    mock_bot.settings.api_keys["openweathermap"] = None
    mock_bot.config_manager.load_config_sync()
    weather.create_maps_api(mock_bot)
    weather.create_owm_api(mock_bot)
    assert await wrap_hook_response_async(weather.weather, cmd_event) == [
        ("return", "This command requires a OpenWeatherMap API key.")
    ]
    assert await wrap_hook_response_async(weather.forecast, cmd_event) == [
        ("return", "This command requires a OpenWeatherMap API key.")
    ]


async def test_no_google_key(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_bot = setup_api(
        mock_requests, mock_db, asyncio.get_running_loop(), mock_bot_factory
    )

    conn = await mock_bot.build_client(MockClient, name="foo")
    conn_name = conn.name

    cmd_event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )

    cmd_event.hook.required_args = ["db"]
    cmd_event.hook.doc = "- foobar"

    weather.location_cache[(conn_name, "foobar")] = "test location"

    mock_bot.settings.api_keys["google_dev_key"] = None
    mock_bot.config_manager.load_config_sync()
    weather.create_maps_api(mock_bot)
    weather.create_owm_api(mock_bot)
    mock_requests.reset()
    assert await wrap_hook_response_async(weather.weather, cmd_event) == [
        ("return", "This command requires a Google Developers Console API key.")
    ]
    assert await wrap_hook_response_async(weather.forecast, cmd_event) == [
        ("return", "This command requires a Google Developers Console API key.")
    ]


async def test_db_save(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_bot = setup_api(
        mock_requests, mock_db, asyncio.get_running_loop(), mock_bot_factory
    )

    conn = await mock_bot.build_client(MockClient, name="foo")
    conn_name = conn.name

    cmd_event = CommandEvent(
        text="my location",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )

    mock_db.create_table(weather.WeatherLocation)
    cmd_event.db = mock_db.session()

    mock_requests.add(
        "GET",
        "https://api.openweathermap.org/data/3.0/onecall?"
        "APPID=abc12345abc12345abc12345abc12345&lang=en&lon=123.456&lat=30.123&exclude=minutely%2Chourly",
        json=get_test_data(),
    )

    (loc, data), err = call_with_args(weather.check_and_parse, cmd_event)
    assert loc == {
        "address": "123 Test St, Example City, CA",
        "lat": 30.123,
        "lng": 123.456,
    }
    assert data is not None
    assert err is None

    assert weather.location_cache == {
        (conn_name, cmd_event.nick): cmd_event.text
    }

    assert mock_db.get_data(weather.WeatherLocation) == [
        (cmd_event.nick, cmd_event.text, conn_name)
    ]


async def test_update_location(mock_db: MockDB, mock_bot: MockBot) -> None:
    mock_db.create_table(weather.WeatherLocation)

    db = mock_db.session()

    nick = "testuser"
    loc = "testloc"
    conn = await mock_bot.build_client(MockClient)
    mock_db.add_row(weather.WeatherLocation, nick=nick, loc=loc, conn=conn.name)
    weather.load_cache(db)

    weather.add_location(nick, "newloc", conn.name, db)

    assert mock_db.get_data(weather.WeatherLocation) == [
        (nick, "newloc", conn.name)
    ]


async def test_parse_no_results(
    mock_bot_factory: MockBotFactory,
    mock_requests: RequestsMock,
    mock_db: MockDB,
) -> None:
    mock_requests.add(
        "GET",
        "https://maps.googleapis.com/maps/api/geocode/json",
        json={"status": "OK", "results": []},
    )

    mock_db.create_table(weather.WeatherLocation)

    mock_bot = mock_bot_factory(
        config={
            "api_keys": {
                "google_dev_key": "AIzatestapikey",
                "openweathermap": "abc12345" * 4,
            }
        },
        db=mock_db,
    )

    weather.create_maps_api(mock_bot)
    weather.create_owm_api(mock_bot)

    conn = await mock_bot.build_client(MockClient)

    cmd_event = CommandEvent(
        text="myloc",
        cmd_prefix=".",
        triggered_command="we",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )

    cmd_event.hook.required_args = ["event", "db"]
    cmd_event.hook.doc = "- foobar"

    res = await wrap_hook_response_async(weather.check_and_parse, cmd_event)
    assert res == [("return", (None, "Unable to find location 'myloc'"))]


class TestGetLocation:
    """Rows from before connections were stored have an empty connection"""

    @pytest.fixture(autouse=True)
    def locations(self, mock_db: MockDB) -> Generator[None]:
        mock_db.create_table(weather.WeatherLocation)
        mock_db.load_data(
            weather.WeatherLocation,
            [
                {"conn": "", "nick": "foo", "loc": "old"},
                {"conn": "", "nick": "bar", "loc": "old"},
                {"conn": "net", "nick": "bar", "loc": "new"},
            ],
        )
        weather.load_cache(mock_db.session())
        yield
        weather.location_cache.clear()

    @pytest.mark.parametrize(
        ("nick", "conn", "location"),
        [
            ("Foo", "Net", "old"),
            ("foo", "other", "old"),
            ("Bar", "Net", "new"),
            ("bar", "other", "old"),
            ("baz", "net", None),
        ],
    )
    def test_lookup(self, nick: str, conn: str, location: str | None) -> None:
        assert weather.get_location(nick, conn) == location

    def test_new_location(self, mock_db: MockDB) -> None:
        """Saving a location only changes it for that connection"""
        weather.add_location("foo", "paris", "net", mock_db.session())
        assert weather.get_location("foo", "net") == "paris"
        assert weather.get_location("foo", "other") == "old"
