from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from responses import RequestsMock, Response
from typing_extensions import override

from cloudbot.bot import bot_instance
from cloudbot.event import CommandEvent, Event
from plugins import cryptocurrency
from tests.util import HookResult, wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory

    from tests.util.mock_bot import MockBot


class MatchAPIKey(Response):
    def __init__(self, method, url, api_key=None, **kwargs) -> None:
        super().__init__(method, url, **kwargs)
        self.api_key = api_key

    @override
    def matches(self, request) -> tuple[bool, str]:
        if self.api_key:
            assert request.headers["X-CMC_PRO_API_KEY"] == self.api_key

        return super().matches(request)


def init_response(
    mock_requests: RequestsMock,
    fiat_map=True,
    quote=True,
    error_msg=None,
    check_api_key=False,
    pct_change=18.9,
    show_btc=True,
    price=50000000000.0,
) -> None:
    if check_api_key:
        b = bot_instance.get()
        assert b is not None
        cryptocurrency.init_api(b)

    cryptocurrency.api.cache.clear()
    cryptocurrency.api.show_btc = show_btc
    now = datetime.now()

    iso_fmt = "%Y-%m-%dT%H:%M:%S.%f%z"

    mock_requests.add(
        MatchAPIKey(
            "GET",
            "https://pro-api.coinmarketcap.com/v1/cryptocurrency/map",
            api_key="APIKEY" if check_api_key else None,
            json={
                "status": {
                    "timestamp": now.strftime(iso_fmt),
                    "error_code": 200,
                    "elapsed": 1,
                    "credit_count": 1,
                },
                "data": [
                    {
                        "id": 1,
                        "name": "bitcoin",
                        "symbol": "BTC",
                        "slug": "bitcoin",
                        "is_active": 1,
                    }
                ],
            },
        )
    )

    if fiat_map:
        mock_requests.add(
            MatchAPIKey(
                "GET",
                "https://pro-api.coinmarketcap.com/v1/fiat/map",
                api_key="APIKEY" if check_api_key else None,
                json={
                    "status": {
                        "timestamp": now.strftime(iso_fmt),
                        "error_code": 200,
                        "elapsed": 1,
                        "credit_count": 1,
                    },
                    "data": [
                        {
                            "id": 1,
                            "name": "Dollar",
                            "sign": "$",
                            "symbol": "USD",
                        }
                    ],
                },
            )
        )

    if quote:
        response_data: dict[str, Any] = {
            "1": {
                "id": 1,
                "name": "Bitcoin",
                "slug": "bitcoin",
                "symbol": "BTC",
                "circulating_supply": 100,
                "total_supply": 1000,
                "date_added": (now - timedelta(days=5)).strftime(iso_fmt),
                "num_market_pairs": 1,
                "cmc_rank": 1,
                "last_updated": (now - timedelta(hours=1)).strftime(iso_fmt),
                "tags": [],
                "quote": {
                    "USD": {
                        "price": price,
                        "volume_24h": 20,
                        "market_cap": 92,
                        "percent_change_1h": 14.5,
                        "percent_change_24h": pct_change,
                        "percent_change_7d": 24.5,
                        "last_updated": (now - timedelta(minutes=3)).strftime(
                            iso_fmt
                        ),
                    }
                },
            }
        }
        if show_btc:
            response_data["1"]["quote"]["BTC"] = {
                "price": 2,
                "volume_24h": 5,
                "market_cap": 97,
                "percent_change_1h": 12.5,
                "percent_change_24h": 17.4,
                "percent_change_7d": 54.1,
                "last_updated": (now - timedelta(minutes=6)).strftime(iso_fmt),
            }

        data = {
            "status": {
                "timestamp": now.strftime(iso_fmt),
                "error_code": 400 if error_msg else 200,
                "error_message": error_msg,
                "elapsed": 1,
                "credit_count": 1,
            }
        }
        if not error_msg:
            data["data"] = response_data

        mock_requests.add(
            MatchAPIKey(
                "GET",
                "https://pro-api.coinmarketcap.com/v1/cryptocurrency/quotes/latest?symbol=BTC&convert=USD"
                + ("%2CBTC" if show_btc else ""),
                api_key="APIKEY" if check_api_key else None,
                json=data,
            )
        )


@pytest.mark.usefixtures("mock_api_keys")
def test_api(mock_requests: RequestsMock) -> None:
    init_response(mock_requests, check_api_key=True)

    result = cryptocurrency.api.get_quote("BTC", "USD")

    assert result.name == "Bitcoin"
    assert not result.model_extra
    assert result.total_supply == 1000
    assert result.circulating_supply == 100


def test_cache(freeze_time: FrozenDateTimeFactory) -> None:
    c = cryptocurrency.Cache[str, str]()
    c.put("foo", "bar", 30)

    # Object with a lifespan of 30 seconds should die at 30 seconds
    freeze_time.tick(timedelta(seconds=29))
    entry = c.get("foo")
    assert entry is not None
    assert entry.value == "bar"
    freeze_time.tick()
    assert c.get("foo") is None


@pytest.mark.parametrize(
    ("price", "out"),
    [
        (1, "1.00"),
        (50000, "50,000.00"),
        (10.2548, "10.25"),
        (0.1, "0.10"),
        (0.0241, "0.0241"),
        (0.00241, "0.00241"),
        (0.000241, "0.000241"),
        (0.0000241, "0.0000241"),
        (0.001231549654135151564, "0.0012315497"),
    ],
)
def test_format_price(price, out) -> None:
    assert cryptocurrency.format_price(price) == out


async def test_crypto_cmd(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests)

    conn = await mock_bot.build_client(MockClient)

    event = CommandEvent(
        text="BTC USD",
        cmd_prefix=".",
        triggered_command="crypto",
        hook=MagicMock(),
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    res = wrap_hook_response(cryptocurrency.crypto_command, event)

    assert res == [
        HookResult(
            return_type="return",
            value="BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD - 2.0000000 BTC // \x0303+18.9%\x0f change",
        )
    ]


async def _run_alias(mock_bot: MockBot):
    conn = await mock_bot.build_client(MockClient)

    event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="btc",
        hook=MagicMock(),
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    return wrap_hook_response(cryptocurrency.btc_alias, event)


async def test_xno_alias(
    monkeypatch: pytest.MonkeyPatch, mock_bot: MockBot
) -> None:
    seen: list[str] = []

    def fake_crypto_command(text: str) -> str:
        seen.append(text)
        return "quote"

    monkeypatch.setattr(cryptocurrency, "crypto_command", fake_crypto_command)
    conn = await mock_bot.build_client(MockClient)

    event = CommandEvent(
        text="EUR",
        cmd_prefix=".",
        triggered_command="nano",
        hook=MagicMock(),
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    res = wrap_hook_response(cryptocurrency.xno_alias, event)

    assert res == [HookResult(return_type="return", value="quote")]
    assert seen == ["xno EUR"]


async def test_btc_alias(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        HookResult(
            return_type="return",
            value="BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD - 2.0000000 BTC // \x0303+18.9%\x0f change",
        )
    ]


async def test_btc_alias_neg_change(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests, pct_change=-14.5)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        HookResult(
            return_type="return",
            value="BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD - 2.0000000 BTC // \x0305-14.5%\x0f change",
        )
    ]


async def test_btc_alias_no_change(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests, pct_change=0)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        (
            "return",
            "BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD - 2.0000000 BTC // 0% change",
        )
    ]


async def test_no_show_btc(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests, show_btc=False)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        (
            "return",
            "BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD // \x0303+18.9%\x0f change",
        )
    ]


async def test_crypto_cmd_bad_symbol(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests, fiat_map=False, quote=False)

    conn = await mock_bot.build_client(MockClient)

    event = CommandEvent(
        text="ABC USD",
        cmd_prefix=".",
        triggered_command="crypto",
        hook=MagicMock(),
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    res = wrap_hook_response(cryptocurrency.crypto_command, event)

    assert res == [HookResult("return", "Unknown cryptocurrency 'ABC'")]


async def test_crypto_cmd_bad_fiat(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests, quote=False)

    conn = await mock_bot.build_client(MockClient)

    event = CommandEvent(
        text="BTC ABC",
        cmd_prefix=".",
        triggered_command="crypto",
        hook=MagicMock(),
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    res = wrap_hook_response(cryptocurrency.crypto_command, event)

    assert res == [HookResult("return", "Unknown fiat currency 'ABC'")]


async def test_cmd_api_error(
    mock_requests: RequestsMock, mock_bot: MockBot
) -> None:
    init_response(mock_requests, error_msg="FooBar")
    conn = await mock_bot.build_client(MockClient)

    event = CommandEvent(
        text="BTC USD",
        cmd_prefix=".",
        triggered_command="crypto",
        hook=MagicMock(),
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )
    res: list[HookResult] = []
    with pytest.raises(cryptocurrency.APIError, match="FooBar"):
        wrap_hook_response(cryptocurrency.crypto_command, event, res)

    assert res == [("message", ("#foo", "(foobaruser) Unknown API error"))]


def test_list_currencies(patch_paste, mock_requests: RequestsMock) -> None:
    init_response(mock_requests, fiat_map=False, quote=False)
    cryptocurrency.currency_list()
    patch_paste.assert_called_with("Symbol     Name\nBTC        bitcoin")
