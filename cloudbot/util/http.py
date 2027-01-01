# convenience wrapper for urllib2 & friends
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import warnings
from http.cookiejar import CookieJar
from typing import TYPE_CHECKING, Any, Final, Literal, overload
from urllib.parse import quote_plus as _quote_plus

from bs4 import BeautifulSoup
from lxml import etree, html
from multidict import MultiDict
from yarl import URL

if TYPE_CHECKING:
    from collections.abc import Mapping, MutableMapping, Sequence
    from http.client import HTTPResponse

    from lxml.etree import _Element
    from lxml.html import HtmlElement
    from typing_extensions import Buffer

# Links can start anywhere that isn't part of another host, URL or email address.
# The digits of an IRC color code can come right before a link.
_LINK_BOUNDARY: Final = (
    r"(?<![\w.\-/@=])"
    r"|(?<=\x03\d)|(?<=\x03\d\d)"
    r"|(?<=\x03\d,\d)|(?<=\x03\d,\d\d)"
    r"|(?<=\x03\d\d,\d)|(?<=\x03\d\d,\d\d)"
)

# security
parser: etree.XMLParser = etree.XMLParser(
    resolve_entities=False, no_network=True
)

ua_cloudbot = "Cloudbot/DEV http://github.com/CloudDev/CloudBot"

ua_firefox = (
    "Mozilla/5.0 (Windows NT 6.1; WOW64; rv:17.0) Gecko/17.0 Firefox/17.0"
)
ua_old_firefox = (
    "Mozilla/5.0 (Windows; U; Windows NT 5.1; en-US; "
    "rv:1.8.1.6) Gecko/20070725 Firefox/2.0.0.6"
)
ua_internetexplorer = "Mozilla/4.0 (compatible; MSIE 7.0; Windows NT 5.1)"
ua_chrome = (
    "Mozilla/5.0 (X11; Linux i686) AppleWebKit/537.4 (KHTML, "
    "like Gecko) Chrome/22.0.1229.79 Safari/537.4"
)

jar: CookieJar = CookieJar()


@overload
def get(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    decode: Literal[True] = True,
    **kwargs: str,
) -> str: ...
@overload
def get(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    decode: Literal[False],
    **kwargs: str,
) -> bytes: ...
@overload
def get(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    decode: bool,
    **kwargs: str,
) -> str | bytes: ...


def get(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    decode: bool = True,
    **kwargs: str,
) -> str | bytes:
    out = open_request(
        url=url,
        query_params=query_params,
        user_agent=user_agent,
        post_data=post_data,
        referer=referer,
        get_method=get_method,
        cookies=cookies,
        timeout=timeout,
        headers=headers,
        **kwargs,
    ).read()

    if decode:
        return out.decode()

    return out


def get_url(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    **kwargs: str,
) -> str | None:
    return open_request(
        url=url,
        query_params=query_params,
        user_agent=user_agent,
        post_data=post_data,
        referer=referer,
        get_method=get_method,
        cookies=cookies,
        timeout=timeout,
        headers=headers,
        **kwargs,
    ).url


def get_html(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    decode: bool = True,
    **kwargs: str,
) -> HtmlElement:
    return html.fromstring(
        get(
            url=url,
            query_params=query_params,
            user_agent=user_agent,
            post_data=post_data,
            referer=referer,
            get_method=get_method,
            cookies=cookies,
            timeout=timeout,
            headers=headers,
            decode=decode,
            **kwargs,
        )
    )


def parse_soup(
    text: str | bytes,
    features: str | Sequence[str] | None = None,
    **kwargs: Any,
) -> BeautifulSoup:
    """
    Parse HTML using BeautifulSoup

    >>> p = parse_soup("<p><h1>test</h1></p>")
    >>> p.h1.text
    'test'
    """
    if features is None:
        features = "lxml"

    return BeautifulSoup(text, features=features, **kwargs)


def get_soup(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    decode: bool = True,
    **kwargs: str,
) -> BeautifulSoup:
    return parse_soup(
        get(
            url=url,
            query_params=query_params,
            user_agent=user_agent,
            post_data=post_data,
            referer=referer,
            get_method=get_method,
            cookies=cookies,
            timeout=timeout,
            headers=headers,
            decode=decode,
            **kwargs,
        )
    )


def get_xml(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    decode: bool = True,  # pyrefly: ignore[unused-parameter] # noqa: ARG001 # consume the arg but always set it to False
    **kwargs: str,
) -> _Element:
    return parse_xml(
        get(
            url=url,
            query_params=query_params,
            user_agent=user_agent,
            post_data=post_data,
            referer=referer,
            get_method=get_method,
            cookies=cookies,
            timeout=timeout,
            headers=headers,
            decode=False,  # we don't want to decode, for etree
            **kwargs,
        )
    )


def parse_xml(text: str | Buffer) -> _Element:
    """
    >>> elem = parse_xml("<foo>bar</foo>")
    >>> elem.tag
    'foo'
    >>> elem.text
    'bar'
    """
    return etree.fromstring(text, parser=parser)


def get_json(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    decode: bool = True,
    **kwargs: str,
) -> Any:
    return json.loads(
        get(
            url=url,
            query_params=query_params,
            user_agent=user_agent,
            post_data=post_data,
            referer=referer,
            get_method=get_method,
            cookies=cookies,
            timeout=timeout,
            headers=headers,
            decode=decode,
            **kwargs,
        )
    )


def open_request(
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    **kwargs: str,
) -> HTTPResponse:
    if query_params is None:
        query_params = {}

    if user_agent is None:
        user_agent = ua_cloudbot

    query_params.update(kwargs)

    url = prepare_url(url, query_params)

    request = urllib.request.Request(url, post_data, method=get_method)

    if headers is not None:
        for header_key, header_value in headers.items():
            request.add_header(header_key, header_value)

    request.add_header("User-Agent", user_agent)

    if referer is not None:
        request.add_header("Referer", referer)

    if cookies:
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar)
        )
    else:
        opener = urllib.request.build_opener()

    if timeout:
        return opener.open(request, timeout=timeout)

    return opener.open(request)


def open(  # noqa: A001
    url: str,
    query_params: MutableMapping[str, str] | None = None,
    user_agent: str | None = None,
    post_data: Any | None = None,
    referer: str | None = None,
    get_method: str | None = None,
    cookies: bool = False,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    **kwargs: str,
) -> HTTPResponse:  # pragma: no cover
    warnings.warn(
        "http.open() is deprecated, use http.open_request() instead.",
        DeprecationWarning,
    )

    return open_request(
        url,
        query_params=query_params,
        user_agent=user_agent,
        post_data=post_data,
        referer=referer,
        get_method=get_method,
        cookies=cookies,
        timeout=timeout,
        headers=headers,
        **kwargs,
    )


def prepare_url(url: str, queries: Mapping[str, str]) -> str:
    """
    >>> str(
    ...     unify_url(
    ...         prepare_url("https://example.com?foo=bar", {"a": 1, "b": 2})
    ...     )
    ... )
    'https://example.com/?a=1&b=2&foo=bar'
    """
    if queries:
        scheme, netloc, path, query, fragment = urllib.parse.urlsplit(url)

        args = dict(urllib.parse.parse_qsl(query))
        args.update(queries)
        query = urllib.parse.urlencode(
            {to_utf8(key): to_utf8(value) for key, value in args.items()}
        )

        url = urllib.parse.urlunsplit((scheme, netloc, path, query, fragment))

    return url


def to_utf8(s: Any) -> bytes:
    """
    >>> to_utf8("foo bar")
    b'foo bar'
    >>> to_utf8(b"foo bar")
    b'foo bar'
    >>> to_utf8(1)
    b'1'
    """
    if isinstance(s, str):
        return s.encode("utf8", "ignore")

    if isinstance(s, bytes):
        return bytes(s)

    return to_utf8(str(s))


def quote_plus(s: Any) -> str:
    """
    >>> quote_plus(b"foo bar")
    'foo+bar'
    """
    return _quote_plus(to_utf8(s))


def unescape(s: str) -> str:
    """
    >>> unescape("")
    ''
    >>> unescape(" ")
    ' '
    >>> unescape("<p>&lt;</p>")
    '<'
    """
    if not s.strip():
        return s

    return html.fromstring(s).text_content()


UrlOrStr = str | URL


def unify_url(url: UrlOrStr) -> URL:
    parsed = URL(url)
    return parsed.with_query(MultiDict(sorted(parsed.query.items())))


def compare_urls(a: UrlOrStr, b: UrlOrStr) -> bool:
    """Compare two URLs, unifying them first"""
    return unify_url(a) == unify_url(b)


GetParams = dict[str, str | int]


def _host_regex(host: str) -> str:
    domain = host.removeprefix("*.")
    subdomains = "" if domain == host else r"(?:[\w\-]+\.)*"
    return f"{subdomains}{re.escape(domain)}(?::[0-9]+)?"


def link_regex(
    *hosts: str | tuple[str, str], path: str, last: bool = False
) -> re.Pattern[str]:
    """
    Build a regex to find a link to specific hosts anywhere in a message, with
    or without a scheme. Use it with `search()`, as regex hooks do.

    Only the exact hosts match. Start a host with `*.` to also match all of its
    subdomains. Links inside of another URL don't match.

    :param hosts: The hosts to match. If they don't all use the same path, a host
        can be a tuple of the host and a regex to match between it and `path`
    :param path: Regex for what follows the host, including the leading `/`
    :param last: If a message has multiple links, match the last one, preferring
        links with a scheme, instead of the first one
    """
    host_re = "|".join(
        _host_regex(host)
        if isinstance(host, str)
        else _host_regex(host[0]) + host[1]
        for host in hosts
    )
    start = rf"(?:{_LINK_BOUNDARY})"
    scheme = r"\w*://"
    if last:
        # Without the anchor, a failed search is retried from every character
        start = f"^(?:.*{start}{scheme}|.*{start})"
    else:
        start += f"(?:{scheme})?"

    return re.compile(f"{start}(?:{host_re}){path}", re.I)
