from __future__ import annotations

import json
import re
import traceback
from collections.abc import Container, Iterable, Mapping
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import quote, quote_plus

from requests.exceptions import RequestException

from cloudbot import hook
from cloudbot.event import Event
from cloudbot.util import web

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event_functions import EventAdminLog

REDACTED: Final = "[redacted]"

# The longest line to include in the event paste, so that one large value
# doesn't hide the rest
MAX_LINE_LENGTH: Final = 10_000

# Replacing anything shorter would also replace parts of normal words
MIN_SECRET_LENGTH: Final = 6

SECRET_CONFIG_RE: Final = re.compile(r"pass|pw|key|secret|token", re.IGNORECASE)

# These find secrets which aren't in the config, such as access tokens from an
# API. The lengths are limited so that they stay fast for very large responses.
SECRET_PATTERNS: Final = (
    # Headers and JSON, {'Authorization': 'Bearer foo'}
    re.compile(
        r"""
        (
            (?P<name_quote>['"])
            (?:
                (?:proxy-)?authorization
                | (?:set-)?cookie
                | x-[\w-]{0,40}key
                | [\w-]{0,40}(?:api[_-]?key|token|secret|passw(?:or)?d)
            )
            (?P=name_quote)
            \s*:\s*b?
            (?P<quote>['"])
        )
        (?:\\.|(?!(?P=quote))[^\\])*
        """,
        re.IGNORECASE | re.VERBOSE | re.DOTALL,
    ),
    # Query strings and form data, ?key=foo&bar=baz
    re.compile(
        r"""
        ((?:[?&]|(?<=['"]))(?:[\w-]{0,40}(?:key|token|secret|passw(?:or)?d)|app_?id)=)
        [^&\s'"<>\#]+
        """,
        re.IGNORECASE | re.VERBOSE,
    ),
    # Passwords in URLs, https://user:foo@example.com
    re.compile(r"""(://[^/\s:@'"]{0,200}:)[^/\s@'"]{1,200}(?=@)"""),
    # <Cookie session=foo for example.com/>
    re.compile(
        r"(<Cookie [^=<>\s]{1,200}=)[^<>]{0,5000}?(?= for [^<>\s]{1,300}/)"
    ),
    # Cookie(version=0, name='session', value='foo', port=None)
    re.compile(
        r"""
        (
            \bCookie\(version=\w{1,10},\s
            name=(?:'[^']{0,200}'|"[^"]{0,200}"),\s
            value=(?P<quote>['"])
        )
        (?:\\.|(?!(?P=quote))[^\\])*
        """,
        re.VERBOSE | re.DOTALL,
    ),
)


def get_attrs(obj: object) -> list[str]:
    """Returns a list of all of the attributes on an object,
    either from the __dict__ or from dir() if the object has no __dict__

    >>> class C:
    ...     a = 1
    ...     b = 2
    >>> [name for name in get_attrs(C()) if not is_dunder(name)]
    ['a', 'b']

    And with __slots__:

    >>> class C:
    ...     __slots__ = ("a", "b")
    ...
    ...     def __init__(self):
    ...         self.a = 1
    ...         self.b = 1
    >>> [name for name in get_attrs(C()) if not is_dunder(name)]
    ['a', 'b']

    :param obj: The object to retrieve the attribute names from
    :return: A list of all attributes on `obj`
    """
    if isinstance(obj, Event):
        return list(obj.keys())

    return dir(obj)


def is_dunder(name: str) -> bool:
    """
    Determines if a name represents a "dunder" (double underscore) method

    >>> is_dunder("__iter__")
    True
    >>> is_dunder("some_func")
    False

    :param name: The name to check
    :return: True if the name is a dunder, False otherwise
    """
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


AttrList = Iterable[tuple[str, Any]]


def dump_attrs(
    obj: object, ignore_dunder: bool = False, skip: Container[str] = ()
) -> AttrList:
    """
    Dump a list of tuples of (name, value) for all attributes on an object

    >>> class C:
    ...     a = 1
    ...     b = 2
    >>> list(dump_attrs(C(), True))
    [('a', 1), ('b', 2)]

    And with __slots__:

    >>> class C:
    ...     __slots__ = ("a", "b")
    ...
    ...     def __init__(self):
    ...         self.a = 1
    ...         self.b = 2

    >>> list(dump_attrs(C(), True))
    [('a', 1), ('b', 2)]

    :param obj: The object to retrieve attributes from
    :param ignore_dunder: Whether to ignore "dunder" fields and methods
    :param skip: The names of attributes which shouldn't be read
    :return: An iterable of (name, value) tuples for each attribute on `obj`
    """
    for name in get_attrs(obj):
        if ignore_dunder and is_dunder(name):
            # Ignore dunder fields
            continue

        if name in skip:
            continue

        try:
            value = getattr(obj, name, None)
        except Exception as e:
            # Properties can raise anything, that shouldn't hide the rest
            value = f"<error getting value: {format_exception_line(e)}>"

        yield (name, value)


def indent(lines: Iterable[str], size: int = 2, char: str = " "):
    """
    Indent each line in an iterable and yield it, ignoring blank lines

    >>> list(indent(["a", "b", "", "c"]))
    ['  a', '  b', '', '  c']

    :param lines: The iterable of lines to indent
    :param size: How large of an indent should be used
    :param char: What character should be used to indent
    :return: An iterable containing each line from `lines`, indented
    """
    for line in lines:
        if line:
            yield (char * size) + line
        else:
            yield line


def format_requests_exc(exc: RequestException) -> Iterable[str]:
    """
    Format a RequestException
    :param exc: The exception to format
    :return: An iterable of lines representing the formatted data
    """

    def _format(
        title: str, obj: object, skip: Container[str] = ()
    ) -> Iterable[str]:
        if obj is not None:
            yield title
            yield from indent(format_attrs(obj, ignore_dunder=True, skip=skip))

    yield from _format("Request Info", exc.request)

    # This is the same as `content`
    skip = {"_content"}
    # With `stream=True`, these would download the rest of the response
    # https://requests.readthedocs.io/en/latest/user/advanced/#body-content-workflow
    not_read = getattr(exc.response, "_content", None) is False
    if not_read:
        skip |= {"content", "text", "apparent_encoding"}

    yield from _format("Response Info", exc.response, skip)
    if not_read:
        yield "  content = <not downloaded>"


SPECIAL_CASES = {RequestException: format_requests_exc}


def format_error_data(exc: BaseException) -> Iterable[str]:
    yield safe_repr(exc)
    yield from indent(format_attrs(exc, ignore_dunder=True))

    for typ, func in SPECIAL_CASES.items():
        if isinstance(exc, typ):
            yield from indent(func(exc))

    yield ""


def format_error_chain(
    exc: BaseException, seen: set[int] | None = None
) -> Iterable[str]:
    """
    Format a whole chain of exceptions, going up the list for
    each cause/context exception, until one is repeated

    The exceptions in a group are formatted after the group. Like in a
    traceback, the context isn't included if it was hidden with `from None`.

    :param exc: The exception to format
    :param seen: The ids of exceptions which were already formatted
    :return: An iterable of lines of the formatted data from the exception
    """
    next_exc: BaseException | None = exc
    # The chain can loop, such as with `raise e from e`
    if seen is None:
        seen = set()

    while next_exc is not None and id(next_exc) not in seen:
        seen.add(id(next_exc))
        yield from format_error_data(next_exc)
        if isinstance(next_exc, BaseExceptionGroup):
            yield "Exceptions in this group:"
            for sub_exc in next_exc.exceptions:
                yield from indent(format_error_chain(sub_exc, seen))

        # Get "direct cause of" or
        # "during handling of ..., another exception occurred" stack
        if next_exc.__cause__ is not None:
            next_exc = next_exc.__cause__
        elif next_exc.__suppress_context__:
            # https://docs.python.org/3/library/exceptions.html#BaseException.__suppress_context__
            next_exc = None
        else:
            next_exc = next_exc.__context__


def format_attrs(
    obj: object, ignore_dunder: bool = False, skip: Container[str] = ()
) -> Iterable[str]:
    """
    Format an object's attributes in an easy to read, multi-line format

    >>> class C:
    ...     a = 1
    ...     b = 2
    >>> list(format_attrs(C, True))
    ['a = 1', 'b = 2']

    :param obj: The object to inspect
    :param ignore_dunder: Whether to hide dunder methods/fields
    :param skip: The names of attributes which shouldn't be read
    :return: An iterable of lines of formatted data
    """
    for k, v in dump_attrs(obj, ignore_dunder=ignore_dunder, skip=skip):
        yield f"{k} = {safe_repr(v)}"


def safe_repr(obj: object) -> str:
    """
    Get the repr of an object, or a description of the error if that fails

    >>> safe_repr("foo")
    "'foo'"

    :param obj: The object to format
    :return: The repr, or the error
    """
    try:
        return repr(obj)
    except Exception as e:
        return f"<error in repr: {format_exception_line(e)}>"


def format_exception_line(exc: BaseException) -> str:
    """
    Format an exception and its notes as a single line

    >>> format_exception_line(ValueError("foo\\nbar"))
    'ValueError: foo bar'

    :param exc: The exception to format
    :return: The formatted exception, without its traceback
    """
    return " ".join("".join(traceback.format_exception_only(exc)).split())


def find_secrets(config: object, is_secret: bool = False) -> Iterable[str]:
    """
    Find the values in a config which shouldn't be shown to anyone

    >>> list(
    ...     find_secrets(
    ...         {
    ...             "api_keys": {"foo": "a"},
    ...             "sasl": [{"password": "b", "user": "c"}],
    ...         }
    ...     )
    ... )
    ['a', 'b']

    :param config: The dumped config, or a value from it
    :param is_secret: Whether `config` is part of a secret value
    :return: An iterable of the secrets
    """
    if isinstance(config, str):
        if is_secret:
            yield config
    elif isinstance(config, Mapping):
        for name, value in config.items():
            yield from find_secrets(
                value, is_secret or bool(SECRET_CONFIG_RE.search(str(name)))
            )
    elif isinstance(config, Iterable):
        for value in config:
            yield from find_secrets(value, is_secret)


def redact(text: str, secrets: Iterable[str]) -> str:
    """
    Remove secrets from text which will be sent somewhere else

    >>> redact("https://example.com/?q=foo&key=bar password1", ["password1"])
    'https://example.com/?q=foo&key=[redacted] [redacted]'

    :param text: The text to remove secrets from
    :param secrets: Values to remove, in addition to anything which looks like a secret
    :return: The text without any secrets
    """
    values = {
        value
        for secret in secrets
        if len(secret) >= MIN_SECRET_LENGTH
        for value in (
            secret,
            quote(secret, safe=""),
            quote_plus(secret),
            # Escaped in a string, without the quotes
            repr(secret)[1:-1],
            json.dumps(secret)[1:-1],
        )
    }
    # Longest first, as a secret could contain another one
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, REDACTED)

    for pattern in SECRET_PATTERNS:
        text = pattern.sub(rf"\g<1>{REDACTED}", text)

    return text


def truncate_lines(text: str, max_length: int = MAX_LINE_LENGTH) -> str:
    """
    Shorten any lines which are too long

    >>> truncate_lines("foo\\nfoobar", 3)
    'foo\\nfoo... [truncated, 6 characters]'

    :param text: The text to shorten the lines of
    :param max_length: The longest line to leave unchanged
    :return: The text with the long lines shortened
    """
    return "\n".join(
        line
        if len(line) <= max_length
        else f"{line[:max_length]}... [truncated, {len(line):,} characters]"
        for line in text.split("\n")
    )


@hook.post_hook()
def on_hook_end(
    error,
    launched_hook,
    launched_event,
    admin_log: EventAdminLog,
    bot: AbstractBot,
) -> None:
    if error is None:
        return

    should_broadcast = True
    messages = [
        f"Error occurred in {launched_hook.plugin.title}.{launched_hook.function_name}"
    ]

    try:
        # Errors from requests have the URL and headers, which can have API keys
        secrets = set(find_secrets(bot.settings.model_dump()))
    except Exception:
        # The rest of the error could have secrets which can't be removed
        admin_log(f"{messages[0]}: {error[0].__name__}", should_broadcast)
        raise

    try:
        lines = traceback.format_exception(*error)
        messages.append(format_exception_line(error[1]))
    except Exception as e:
        msg = format_exception_line(e)
        messages.append(f"Error occurred while formatting error {msg}")
    else:
        try:
            # These already end with newlines
            url = web.paste(redact("".join(lines), secrets))
            messages.append(f"Traceback: {url}")
        except Exception as e:
            msg = format_exception_line(e)
            messages.append(f"Error occurred while gathering traceback {msg}")

    try:
        lines = ["Event Data:"]
        lines.extend(indent(format_attrs(launched_event)))
        _, exc, _ = error

        lines.append("")
        lines.append("Error data:")
        lines.extend(indent(format_error_chain(exc)))

        # Truncating first could leave part of a secret, which wouldn't be found
        url = web.paste(truncate_lines(redact("\n".join(lines), secrets)))
        messages.append(f"Event: {url}")
    except Exception as e:
        msg = format_exception_line(e)
        messages.append(f"Error occurred while gathering error data {msg}")

    for message in messages:
        admin_log(redact(message, secrets), should_broadcast)
