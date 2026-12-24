from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import pytest
from coinmarketcap import CoinMarketCap
from coinmarketcap._generated.coinmarketcap_pro_api.models import (
    CryptoQuoteV3DTO,
    Quote,
    V3CryptocurrencyQuotesLatestResponseModel,
)
from coinmarketcap.models import (
    APIStatusObject,
    CryptocurrencyMapCryotocurrencyObject,
    CryptocurrencyMapResponseModel,
    FiatMapFiatObject,
    FiatMapResponseModel,
)
from responses import Response
from typing_extensions import override

from cloudbot.event import CommandEvent, Event
from plugins import cryptocurrency
from tests.util import HookResult, wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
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
    mock_bot: MockBot,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fiat_map=True,
    quote=True,
    error_msg=None,
    api_key: bool = True,
    pct_change=18.9,
    show_btc=True,
    price=50000000000.0,
) -> MagicMock:
    if api_key and "coinmarketcap" not in mock_bot.settings.api_keys:
        mock_bot.config_manager.update(
            {"api_keys": {"coinmarketcap": "APIKEY"}}
        )

    mock_api = MagicMock()
    mock_api.__enter__ = CoinMarketCap.__enter__
    mock_api.__exit__ = CoinMarketCap.__exit__

    monkeypatch.setattr(cryptocurrency.CoinMarketCapAPI, "api", mock_api)
    # cryptocurrency.init_api(mock_bot)

    cryptocurrency.api.cache.clear()
    cryptocurrency.api.show_btc = show_btc
    now = datetime.now()

    iso_fmt = "%Y-%m-%dT%H:%M:%S.%f%z"

    mock_api.cryptocurrency.map.return_value = CryptocurrencyMapResponseModel(
        data=[
            CryptocurrencyMapCryotocurrencyObject(
                id=1,
                name="bitcoin",
                rank=1,
                slug="bitcoin",
                symbol="BTC",
                is_active=1,
            )
        ],
        status=APIStatusObject(
            timestamp=now.strftime(iso_fmt),
            error_code=200,
            elapsed=1,
            credit_count=1,
            error_message=None,
        ),
    )

    if fiat_map:
        mock_api.tools.fiat_map.return_value = FiatMapResponseModel(
            status=APIStatusObject(
                timestamp=now.strftime(iso_fmt),
                error_code=200,
                elapsed=1,
                credit_count=1,
                error_message=None,
            ),
            data=[
                FiatMapFiatObject(id=1, name="Dollar", sign="$", symbol="USD")
            ],
        )

    if quote:
        quotes = [
            Quote(
                symbol="USD",
                price=price,
                volume_24h=20,
                market_cap=92,
                percent_change_1h=14.5,
                percent_change_24h=pct_change,
                percent_change_7d=24.5,
                last_updated=(now - timedelta(minutes=3)).strftime(iso_fmt),
            )
        ]
        btc_quote = CryptoQuoteV3DTO(
            id=1,
            name="Bitcoin",
            slug="bitcoin",
            symbol="BTC",
            circulating_supply=100,
            total_supply=1000,
            date_added=(now - timedelta(days=5)).strftime(iso_fmt),
            num_market_pairs=1,
            cmc_rank=1,
            last_updated=(now - timedelta(hours=1)).strftime(iso_fmt),
            tags=[],
            quote=quotes,
        )
        if show_btc:
            quotes.append(
                Quote(
                    symbol="BTC",
                    price=2,
                    volume_24h=5,
                    market_cap=97,
                    percent_change_1h=12.5,
                    percent_change_24h=17.4,
                    percent_change_7d=54.1,
                    last_updated=(now - timedelta(minutes=6)).strftime(iso_fmt),
                )
            )

        data: list[CryptoQuoteV3DTO] = []
        if not error_msg:
            data.append(btc_quote)

        mock_api.cryptocurrency.quotes_latest.return_value = (
            V3CryptocurrencyQuotesLatestResponseModel(
                status=APIStatusObject(
                    timestamp=now.strftime(iso_fmt),
                    error_code=400 if error_msg else 200,
                    error_message=error_msg,
                    elapsed=1,
                    credit_count=1,
                ),
                data=data,
            )
        )

    return mock_api


def test_api(monkeypatch: pytest.MonkeyPatch, mock_bot: MockBot) -> None:
    mock_api = init_response(mock_bot, monkeypatch)

    result = cryptocurrency.api.get_quote("BTC", "USD")

    assert result.name == "Bitcoin"
    assert result.total_supply == 1000
    assert result.circulating_supply == 100
    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
        call.cryptocurrency.quotes_latest(symbol="BTC", convert="USD,BTC"),
        call.close(),
    ]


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
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch)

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

    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
        call.cryptocurrency.quotes_latest(symbol="BTC", convert="USD,BTC"),
        call.close(),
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
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        HookResult(
            return_type="return",
            value="BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD - 2.0000000 BTC // \x0303+18.9%\x0f change",
        )
    ]

    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
        call.cryptocurrency.quotes_latest(symbol="BTC", convert="USD,BTC"),
        call.close(),
    ]


async def test_btc_alias_neg_change(
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch, pct_change=-14.5)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        HookResult(
            return_type="return",
            value="BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD - 2.0000000 BTC // \x0305-14.5%\x0f change",
        )
    ]

    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
        call.cryptocurrency.quotes_latest(symbol="BTC", convert="USD,BTC"),
        call.close(),
    ]


async def test_btc_alias_no_change(
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch, pct_change=0)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        (
            "return",
            "BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD - 2.0000000 BTC // 0% change",
        )
    ]

    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
        call.cryptocurrency.quotes_latest(symbol="BTC", convert="USD,BTC"),
        call.close(),
    ]


async def test_no_show_btc(
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch, show_btc=False)

    res = await _run_alias(mock_bot=mock_bot)

    assert res == [
        (
            "return",
            "BTC (bitcoin) // \x0307$50,000,000,000.00\x0f USD // \x0303+18.9%\x0f change",
        )
    ]

    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
        call.cryptocurrency.quotes_latest(symbol="BTC", convert="USD"),
        call.close(),
    ]


async def test_crypto_cmd_bad_symbol(
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch, fiat_map=False, quote=False)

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

    assert mock_api.mock_calls == [call.cryptocurrency.map(), call.close()]


async def test_crypto_cmd_bad_fiat(
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch, quote=False)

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
    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
    ]


async def test_cmd_api_error(
    mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch, error_msg="FooBar")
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
    assert mock_api.mock_calls == [
        call.cryptocurrency.map(),
        call.close(),
        call.tools.fiat_map(),
        call.close(),
        call.cryptocurrency.quotes_latest(symbol="BTC", convert="USD,BTC"),
        call.close(),
    ]


def test_list_currencies(
    patch_paste, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_api = init_response(mock_bot, monkeypatch, fiat_map=False, quote=False)
    cryptocurrency.currency_list()
    patch_paste.assert_called_with("Symbol     Name\nBTC        bitcoin")
    assert mock_api.mock_calls == [call.cryptocurrency.map(), call.close()]
