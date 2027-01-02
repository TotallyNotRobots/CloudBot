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
from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal
from numbers import Number
from operator import attrgetter
from threading import Condition, Lock
from typing import TYPE_CHECKING, Any

from cachetools import TTLCache, cachedmethod
from coinmarketcap import APIConnectionError, CMCError, CoinMarketCap

from cloudbot import hook
from cloudbot.util import colors, web
from cloudbot.util.formatting import gen_markdown_table
from cloudbot.util.func_utils import call_with_args

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from coinmarketcap.models import (
        APIStatusObject,
        CryptocurrencyMapCryotocurrencyObject,
        CryptoQuoteV3DTO,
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


class MissingAPIKeyError(APIError):
    def __init__(self) -> None:
        super().__init__("No CoinMarketCap API key is configured")


def _static_key(key: str) -> typing.Callable[..., tuple[str]]:
    def _key(_self) -> tuple[str]:
        return (key,)

    return _key


def raise_for_status(status: APIStatusObject) -> None:
    if msg := status.error_message:
        raise APIError(msg)


class CoinMarketCapAPI:
    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key
        self.show_btc = False
        self.cache = TTLCache(maxsize=100, ttl=86400)
        self.cache_condition = Condition()
        # The last map which was pasted, and the URL of the paste
        self.currency_paste: (
            tuple[dict[str, list[CryptocurrencyMapCryotocurrencyObject]], str]
            | None
        ) = None
        self.currency_paste_lock = Lock()

    @property
    def api(self) -> CoinMarketCap:
        if self.api_key:
            return CoinMarketCap(api_key=self.api_key)

        return CoinMarketCap(environment="public")

    @contextmanager
    def connect(self) -> Generator[CoinMarketCap]:
        """
        Open a client, and raise any errors from its requests as an `APIError`
        """
        try:
            with self.api as client:
                yield client
        except (CMCError, APIConnectionError) as e:
            raise APIError(str(e)) from e

    def get_currency_sign(self, currency: str) -> str:
        return self.get_fiat_currency_map()[currency].sign

    def find_coin(self, query: str) -> CryptocurrencyMapCryotocurrencyObject:
        """
        Find a coin by its symbol, or by its ID if `query` starts with `#`

        IDs need the prefix because some symbols are also numbers
        """
        query = query.upper()
        currency_map = self.get_crypto_currency_map()
        if query.startswith("#"):
            for coins in currency_map.values():
                for coin in coins:
                    if query == f"#{coin.id}":
                        return coin
        elif query in currency_map:
            return currency_map[query][0]

        raise UnknownSymbolError(query)

    def get_quote(self, query: str, currency: str = "USD") -> CryptoQuoteV3DTO:
        if not self.api_key:
            # The list of fiat currencies isn't available without a key
            raise MissingAPIKeyError

        coin = self.find_coin(query)

        if currency not in self.get_fiat_currency_map():
            raise UnknownFiatCurrencyError(currency)

        convert = f"{currency},BTC" if self.show_btc else currency

        # Multiple coins can have the same symbol, but the ID is unique
        with self.connect() as client:
            data = client.cryptocurrency.quotes_latest(
                id=str(coin.id), convert=convert
            )

        if data.status:
            raise_for_status(data.status)

        if not data.data:
            raise APIError(f"No quote returned for {coin.symbol}")

        return data.data[0]

    def get_cache(self) -> TTLCache[Any, Any]:
        return self.cache

    def get_cache_condition(self) -> Condition:
        return self.cache_condition

    # Using `condition` makes other threads wait for the first request, `lock`
    # would only protect the cache
    # https://cachetools.readthedocs.io/en/stable/#cachetools.cached
    @cachedmethod(
        cache=get_cache, key=_static_key("fiat"), condition=get_cache_condition
    )
    def get_fiat_currency_map(self) -> dict[str, FiatMapFiatObject]:
        with self.connect() as client:
            data = client.tools.fiat_map()

        if data.status:
            raise_for_status(data.status)

        if not data.data:
            # Returning an empty map would cache it
            raise APIError("No fiat currencies returned")

        return {d.symbol: d for d in data.data}

    @cachedmethod(
        cache=get_cache,
        key=_static_key("crypto"),
        condition=get_cache_condition,
    )
    def get_crypto_currency_map(
        self,
    ) -> dict[str, list[CryptocurrencyMapCryotocurrencyObject]]:
        """
        Get the coins for each uppercase symbol, with the best ranked coin first
        """
        with self.connect() as client:
            data = client.cryptocurrency.map()

        if data.status:
            raise_for_status(data.status)

        if not data.data:
            # Returning an empty map would cache it
            raise APIError("No cryptocurrencies returned")

        coins: dict[str, list[CryptocurrencyMapCryotocurrencyObject]] = (
            defaultdict(list)
        )
        for coin in sorted(data.data, key=attrgetter("rank")):
            # Some symbols are mixed-case, such as XAUt
            coins[coin.symbol.upper()].append(coin)

        return dict(coins)

    def get_currency_list_url(self) -> str:
        """
        Get the URL of a paste with every coin, this only changes when the
        cached map does
        """
        currency_map = self.get_crypto_currency_map()
        with self.currency_paste_lock:
            if (
                self.currency_paste is None
                or self.currency_paste[0] is not currency_map
            ):
                # Multiple coins can have the same symbol, the ID can be used to
                # look up any of them
                table = gen_markdown_table(
                    ["Symbol", "ID", "Name"],
                    [
                        # Names can have newlines
                        (
                            coin.symbol,
                            f"#{coin.id}",
                            " ".join(coin.name.split()),
                        )
                        for _, coins in sorted(currency_map.items())
                        for coin in coins
                    ],
                )
                # Raise an error if this fails, so that it isn't cached
                url = web.paste(
                    table, web.Syntax.MARKDOWN, raise_on_no_paste=True
                )
                self.currency_paste = (currency_map, url)

            return self.currency_paste[1]


api = CoinMarketCapAPI()


@hook.on_start()
def init_api(bot: AbstractBot) -> None:
    api.api_key = bot.config_manager.get_api_key("coinmarketcap")
    # Enabling this requires a paid CoinMarketCap API plan
    api.show_btc = bot.settings.plugins.cryptocurrency.show_btc


class Alias:
    __slots__ = ("cmds", "name")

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
    """<symbol|#id> [currency] - Returns current value of a cryptocurrency, IDs are listed in the currencies command"""
    args = text.split()
    ticker = args.pop(0)

    currency = args.pop(0).upper() if args else "USD"

    try:
        data = api.get_quote(ticker, currency)
    except UnknownFiatCurrencyError as e:
        return f"Unknown fiat currency {e.name!r}"
    except UnknownSymbolError as e:
        return f"Unknown cryptocurrency {e.name!r}"
    except MissingAPIKeyError as e:
        return e.msg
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
def currency_list(event: CommandEvent) -> str:
    """- List all available currencies from the API"""
    try:
        url = api.get_currency_list_url()
    except web.NoPasteException as e:
        return str(e)
    except APIError:
        event.reply("Unknown API error")
        raise

    return f"Available currencies: {url}"


def make_alias(alias: Alias) -> Callable[[str, CommandEvent], str]:
    _hook = alias_wrapper(alias)
    return hook.command(*alias.cmds, autohelp=False)(_hook)


btc_alias = make_alias(Alias("btc", "bitcoin"))
ltc_alias = make_alias(Alias("ltc", "litecoin", "ltc"))
doge_alias = make_alias(Alias("doge", "dogecoin"))
xno_alias = make_alias(Alias("xno", "nano"))
