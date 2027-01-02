from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import pytest
from coinmarketcap import APIConnectionError, CoinMarketCap, ForbiddenError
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
from cloudbot.util.web import NoPasteException, Syntax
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
    # These are set by init_api(), restore them after the test
    monkeypatch.setattr(cryptocurrency.api, "api_key", None)
    monkeypatch.setattr(cryptocurrency.api, "show_btc", False)
    cryptocurrency.init_api(mock_bot)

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
        call.cryptocurrency.quotes_latest(id="1", convert="USD,BTC"),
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
        call.cryptocurrency.quotes_latest(id="1", convert="USD,BTC"),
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
        call.cryptocurrency.quotes_latest(id="1", convert="USD,BTC"),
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
        call.cryptocurrency.quotes_latest(id="1", convert="USD,BTC"),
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
        call.cryptocurrency.quotes_latest(id="1", convert="USD,BTC"),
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
        call.cryptocurrency.quotes_latest(id="1", convert="USD"),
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
        call.cryptocurrency.quotes_latest(id="1", convert="USD,BTC"),
        call.close(),
    ]


def _make_coin(
    coin_id: int, symbol: str, name: str, rank: int
) -> CryptocurrencyMapCryotocurrencyObject:
    return CryptocurrencyMapCryotocurrencyObject(
        id=coin_id, name=name, rank=rank, slug=name.lower(), symbol=symbol
    )


async def _get_event(mock_bot: MockBot, text: str = "") -> CommandEvent:
    conn = await mock_bot.build_client(MockClient)
    hook = MagicMock()
    return CommandEvent(
        text=text,
        cmd_prefix=".",
        triggered_command="crypto",
        hook=hook,
        base_event=Event(
            bot=mock_bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=hook,
        ),
    )


class TestSymbolLookup:
    @pytest.mark.parametrize("best_first", [True, False])
    def test_quote_uses_best_rank(
        self,
        mock_bot: MockBot,
        monkeypatch: pytest.MonkeyPatch,
        best_first: bool,
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch)
        coins = [
            _make_coin(1, "BTC", "Bitcoin", 1),
            _make_coin(38692, "BTC", "Bitcoin Second Chance", 2478),
        ]
        mock_api.cryptocurrency.map.return_value.data = (
            coins if best_first else coins[::-1]
        )
        cryptocurrency.api.get_quote("btc", "USD")
        mock_api.cryptocurrency.quotes_latest.assert_called_once_with(
            id="1", convert="USD,BTC"
        )

    @pytest.mark.parametrize("symbol", ["XAUt", "xaut", "XAUT"])
    def test_mixed_case(
        self, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch, symbol: str
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch)
        mock_api.cryptocurrency.map.return_value.data = [
            _make_coin(2, "XAUT", "Other", 500),
            _make_coin(5176, "XAUt", "Tether Gold", 40),
        ]
        cryptocurrency.api.get_quote(symbol, "USD")
        mock_api.cryptocurrency.quotes_latest.assert_called_once_with(
            id="5176", convert="USD,BTC"
        )

    @pytest.mark.parametrize(
        ("query", "coin_id"),
        [
            ("#1", "1"),
            ("#38692", "38692"),
            # This is a symbol, not an ID
            ("1", "30000"),
        ],
    )
    def test_id(
        self,
        mock_bot: MockBot,
        monkeypatch: pytest.MonkeyPatch,
        query: str,
        coin_id: str,
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch)
        mock_api.cryptocurrency.map.return_value.data = [
            _make_coin(1, "BTC", "Bitcoin", 1),
            _make_coin(38692, "BTC", "Bitcoin Second Chance", 2478),
            _make_coin(30000, "1", "One", 3000),
        ]
        cryptocurrency.api.get_quote(query, "USD")
        mock_api.cryptocurrency.quotes_latest.assert_called_once_with(
            id=coin_id, convert="USD,BTC"
        )

    @pytest.mark.parametrize("query", ["#2", "#", "#foo", "#BTC", "2"])
    async def test_unknown(
        self, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch, query: str
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch)
        event = await _get_event(mock_bot, query)
        assert wrap_hook_response(cryptocurrency.crypto_command, event) == [
            HookResult("return", f"Unknown cryptocurrency {query.upper()!r}")
        ]
        mock_api.cryptocurrency.quotes_latest.assert_not_called()


class TestAPIErrors:
    @pytest.mark.parametrize(
        "error",
        [ForbiddenError(403, message="foo"), APIConnectionError("foo")],
        ids=["response", "connection"],
    )
    @pytest.mark.parametrize("request_name", ["crypto", "fiat", "quote"])
    async def test_crypto(
        self,
        mock_bot: MockBot,
        monkeypatch: pytest.MonkeyPatch,
        error: Exception,
        request_name: str,
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch)
        method = {
            "crypto": mock_api.cryptocurrency.map,
            "fiat": mock_api.tools.fiat_map,
            "quote": mock_api.cryptocurrency.quotes_latest,
        }[request_name]
        method.side_effect = error
        event = await _get_event(mock_bot, "BTC USD")
        res: list[HookResult] = []
        with pytest.raises(cryptocurrency.APIError, match="foo") as exc_info:
            wrap_hook_response(cryptocurrency.crypto_command, event, res)

        assert exc_info.value.__cause__ is error
        assert res == [("message", ("#foo", "(foobaruser) Unknown API error"))]
        assert mock_api.mock_calls[-1] == call.close()

    async def test_no_quote(
        self, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch)
        empty: list[CryptoQuoteV3DTO] = []
        mock_api.cryptocurrency.quotes_latest.return_value.data = empty
        event = await _get_event(mock_bot, "BTC USD")
        res: list[HookResult] = []
        with pytest.raises(cryptocurrency.APIError, match="No quote returned"):
            wrap_hook_response(cryptocurrency.crypto_command, event, res)

        assert res == [("message", ("#foo", "(foobaruser) Unknown API error"))]

    async def test_no_key(
        self, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch, api_key=False)
        event = await _get_event(mock_bot, "BTC USD")
        assert wrap_hook_response(cryptocurrency.crypto_command, event) == [
            HookResult("return", "No CoinMarketCap API key is configured")
        ]
        assert mock_api.mock_calls == []


class TestCache:
    @pytest.mark.parametrize("name", ["crypto", "fiat"])
    def test_empty(
        self, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """An empty response shouldn't be used until the cache expires"""
        mock_api = init_response(mock_bot, monkeypatch)
        method, get_map = {
            "crypto": (
                mock_api.cryptocurrency.map,
                cryptocurrency.api.get_crypto_currency_map,
            ),
            "fiat": (
                mock_api.tools.fiat_map,
                cryptocurrency.api.get_fiat_currency_map,
            ),
        }[name]
        response = method.return_value
        data = response.data
        empty: list[object] = []
        response.data = empty
        with pytest.raises(cryptocurrency.APIError, match="returned"):
            get_map()

        response.data = data
        assert len(get_map()) == 1
        assert len(get_map()) == 1
        assert method.call_count == 2

    def test_concurrent(
        self, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Commands which run at the same time should share one request"""
        mock_api = init_response(mock_bot, monkeypatch)
        response = mock_api.cryptocurrency.map.return_value

        def slow_map() -> CryptocurrencyMapResponseModel:
            time.sleep(0.2)
            return response

        mock_api.cryptocurrency.map.side_effect = slow_map
        with ThreadPoolExecutor(4) as executor:
            futures = [
                executor.submit(cryptocurrency.api.get_crypto_currency_map)
                for _ in range(4)
            ]
            results = [future.result(timeout=10) for future in futures]

        assert [list(result) for result in results] == [["BTC"]] * 4
        assert mock_api.cryptocurrency.map.call_count == 1


class TestListCurrencies:
    async def check_list(self, mock_bot: MockBot, expected: str) -> None:
        event = await _get_event(mock_bot)
        assert wrap_hook_response(cryptocurrency.currency_list, event) == [
            HookResult("return", expected)
        ]

    async def test_paste_cached(
        self,
        patch_paste: MagicMock,
        mock_bot: MockBot,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        init_response(mock_bot, monkeypatch)
        patch_paste.side_effect = ["<first>", "<second>"]
        for _ in range(2):
            await self.check_list(mock_bot, "Available currencies: <first>")

        # The list could have changed once the cached map expires
        cryptocurrency.api.cache.clear()
        for _ in range(2):
            await self.check_list(mock_bot, "Available currencies: <second>")

        assert patch_paste.call_count == 2

    async def test_paste_error(
        self,
        patch_paste: MagicMock,
        mock_bot: MockBot,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A failed paste should be tried again the next time"""
        init_response(mock_bot, monkeypatch)
        patch_paste.side_effect = [
            NoPasteException("Unable to paste data"),
            "<paste>",
        ]
        await self.check_list(mock_bot, "Unable to paste data")
        await self.check_list(mock_bot, "Available currencies: <paste>")

    async def test_list(
        self,
        patch_paste: MagicMock,
        mock_bot: MockBot,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mock_api = init_response(
            mock_bot, monkeypatch, fiat_map=False, quote=False, api_key=False
        )
        mock_api.cryptocurrency.map.return_value.data = [
            _make_coin(5176, "XAUt", "Tether\nGold", 40),
            _make_coin(1027, "ETH", "Ethereum", 2),
            _make_coin(38692, "BTC", "Bitcoin Second Chance", 2478),
            _make_coin(1, "BTC", "Bitcoin", 1),
        ]
        patch_paste.return_value = "<paste>"
        event = await _get_event(mock_bot)
        assert wrap_hook_response(cryptocurrency.currency_list, event) == [
            HookResult("return", "Available currencies: <paste>")
        ]
        patch_paste.assert_called_once_with(
            "| Symbol | ID     | Name                  |\n"
            "| ------ | ------ | --------------------- |\n"
            "| BTC    | #1     | Bitcoin               |\n"
            "| BTC    | #38692 | Bitcoin Second Chance |\n"
            "| ETH    | #1027  | Ethereum              |\n"
            "| XAUt   | #5176  | Tether Gold           |",
            Syntax.MARKDOWN,
            raise_on_no_paste=True,
        )
        assert mock_api.mock_calls == [call.cryptocurrency.map(), call.close()]

    async def test_error(
        self, mock_bot: MockBot, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mock_api = init_response(mock_bot, monkeypatch)
        mock_api.cryptocurrency.map.side_effect = APIConnectionError("foo")
        event = await _get_event(mock_bot)
        res: list[HookResult] = []
        with pytest.raises(cryptocurrency.APIError, match="foo"):
            wrap_hook_response(cryptocurrency.currency_list, event, res)

        assert res == [("message", ("#foo", "(foobaruser) Unknown API error"))]
