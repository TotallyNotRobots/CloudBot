"""
cryptocurrency.py

A plugin that uses the CoinMarketCap JSON API to get values for cryptocurrencies.

Created By:
    - Luke Rogers <https://github.com/lukeroge>

License:
    GPL v3
"""

from __future__ import annotations

import typing
from decimal import Decimal
from numbers import Number
from operator import itemgetter
from typing import TYPE_CHECKING, Any

from cachetools import TTLCache, cachedmethod
from coinmarketcap import CoinMarketCap

from cloudbot import hook
from cloudbot.util import colors, web
from cloudbot.util.func_utils import call_with_args

if TYPE_CHECKING:
    from collections.abc import Callable

    from coinmarketcap._generated.coinmarketcap_pro_api.models.crypto_quote_v3dto import (
        CryptoQuoteV3DTO,
    )
    from coinmarketcap._generated.coinmarketcap_pro_api.models.cryptocurrency_map_cryotocurrency_object import (
        CryptocurrencyMapCryotocurrencyObject,
    )
    from coinmarketcap._generated.coinmarketcap_pro_api.models.fiat_map_fiat_object import (
        FiatMapFiatObject,
    )

    from cloudbot.bot import AbstractBot
    from cloudbot.event import CommandEvent


class APIError(Exception):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.msg = msg


class UnknownSymbolError(APIError):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class UnknownFiatCurrencyError(APIError):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def _static_key(key: str) -> typing.Callable[..., tuple[str]]:
    def _key(_self) -> tuple[str]:
        return (key,)

    return _key


class CoinMarketCapAPI:
    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key
        self.show_btc = False
        self.cache = TTLCache(maxsize=100, ttl=86400)

    @property
    def api(self) -> CoinMarketCap:
        if self.api_key:
            return CoinMarketCap(api_key=self.api_key)

        return CoinMarketCap(environment="public")

    def get_currency_sign(self, currency: str) -> str:
        return self.get_fiat_currency_map()[currency].sign

    def get_quote(self, symbol: str, currency: str = "USD") -> CryptoQuoteV3DTO:
        symbol = symbol.upper()
        if symbol not in self.get_crypto_currency_map():
            raise UnknownSymbolError(symbol)

        if currency not in self.get_fiat_currency_map():
            raise UnknownFiatCurrencyError(currency)

        if self.show_btc:
            convert = f"{currency},BTC"
        else:
            convert = currency

        with self.api as api:
            data = api.cryptocurrency.quotes_latest(
                symbol=symbol, convert=convert
            )

        if (status := data.status) and (msg := status.error_message):
            raise APIError(msg)

        return data.data[0]

    def get_cache(self) -> TTLCache[Any, Any]:
        return self.cache

    @cachedmethod(cache=get_cache, key=_static_key("fiat"))
    def get_fiat_currency_map(self) -> dict[str, FiatMapFiatObject]:
        with self.api as api:
            data = api.tools.fiat_map()

        if (status := data.status) and (msg := status.error_message):
            raise APIError(msg)

        if data.data:
            return {d.symbol: d for d in data.data}

        return {}

    @cachedmethod(cache=get_cache, key=_static_key("crypto"))
    def get_crypto_currency_map(
        self,
    ) -> dict[str, CryptocurrencyMapCryotocurrencyObject]:
        with self.api as api:
            data = api.cryptocurrency.map()

        if (status := data.status) and (msg := status.error_message):
            raise APIError(msg)

        if data.data:
            return {d.symbol: d for d in data.data}

        return {}


api = CoinMarketCapAPI()


@hook.on_start()
def init_api(bot: AbstractBot) -> None:
    api.api_key = bot.config_manager.get_api_key("coinmarketcap")
    # Enabling this requires a paid CoinMarketCap API plan
    api.show_btc = bot.settings.plugins.cryptocurrency.show_btc


class Alias:
    __slots__ = ("name", "cmds")

    def __init__(self, symbol: str, *cmds: str) -> None:
        self.name = symbol
        if symbol not in cmds:
            cmds += (symbol,)

        self.cmds = cmds


def alias_wrapper(alias: Alias) -> Callable[[str, CommandEvent], str]:
    def func(text: str, event: CommandEvent) -> str:
        event.text = f"{alias.name} {text}"
        return call_with_args(crypto_command, event)

    func.__doc__ = f"""- Returns the current {alias.name} value"""
    func.__name__ = f"{alias.name}_alias"

    return func


# main command
@hook.command("crypto", "cryptocurrency")
def crypto_command(text: str, event: CommandEvent) -> str:
    """<symbol> [currency] - Returns current value of a cryptocurrency"""
    args = text.split()
    ticker = args.pop(0)

    if args:
        currency = args.pop(0).upper()
    else:
        currency = "USD"

    try:
        data = api.get_quote(ticker, currency)
    except UnknownFiatCurrencyError as e:
        return f"Unknown fiat currency {e.name!r}"
    except UnknownSymbolError as e:
        return f"Unknown cryptocurrency {e.name!r}"
    except APIError:
        event.reply("Unknown API error")
        raise

    quotes = data.quote
    if not quotes:
        return "No quote data found"

    quote_map = {q.symbol: q for q in quotes if q.symbol}
    quote = quote_map[currency]

    change = quote.percent_change_24h
    if not isinstance(change, Number):
        return "Missing percent_change_24h"

    if change > 0:
        change_str = colors.parse("$(dark_green)+{}%$(clear)").format(change)
    elif change < 0:
        change_str = colors.parse("$(dark_red){}%$(clear)").format(change)
    else:
        change_str = f"{change}%"

    currency_sign = api.get_currency_sign(currency)

    btc: str = ""
    if api.show_btc:
        btc_quote = quote_map["BTC"]
        if isinstance(btc_quote.price, Number):
            btc = f"- {btc_quote.price:,.7f} BTC "

    if not isinstance(quote.price, Number):
        return "Unknown price returned"

    num_format = format_price(quote.price)

    return colors.parse(
        "{} ({}) // $(orange){}{}$(clear) {} {}// {} change"
    ).format(
        data.symbol,
        data.slug,
        currency_sign,
        num_format,
        currency,
        btc,
        change_str,
    )


def format_price(price: float) -> str:
    price = float(price)
    if price < 1:
        prec = max(2, min(10, len(str(Decimal(str(price)))) - 2))
        num_format = f"{price:01,.{prec}f}"
    else:
        num_format = f"{price:,.2f}"

    return num_format


@hook.command("currencies", "currencylist", autohelp=False)
def currency_list() -> str:
    """- List all available currencies from the API"""
    currency_map = api.get_crypto_currency_map()
    currencies = sorted(currency_map.items(), key=itemgetter(0))
    lst = [f"{symbol: <10} {data.name}" for symbol, data in currencies]
    lst.insert(0, "Symbol     Name")

    url = web.paste("\n".join(lst))
    return f"Available currencies: {url}"


def make_alias(alias: Alias) -> Callable[[str, CommandEvent], str]:
    _hook = alias_wrapper(alias)
    return hook.command(*alias.cmds, autohelp=False)(_hook)


btc_alias = make_alias(Alias("btc", "bitcoin"))
ltc_alias = make_alias(Alias("ltc", "litecoin", "ltc"))
doge_alias = make_alias(Alias("doge", "dogecoin"))
