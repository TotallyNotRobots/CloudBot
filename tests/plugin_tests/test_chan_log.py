from __future__ import annotations

from itertools import chain, islice
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest
import requests
from typing_extensions import override

from cloudbot.event import Event, PostHookEvent
from plugins.core import chan_log
from tests.util import wrap_hook_response
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from responses import RequestsMock

    from tests.util.mock_bot import MockBot, MockBotFactory


def test_format_exception_chain() -> None:
    def _get_data(exc):
        yield repr(exc)
        if hasattr(exc, "add_note"):  # pragma: no cover
            yield f"  add_note = {exc.add_note!r}"

        yield f"  args = {exc.args!r}"
        yield f"  with_traceback = {exc.with_traceback!r}"
        yield ""

    err = ValueError("Test")
    err1 = ValueError("Test 2")
    err2 = ValueError("Test 3")
    try:
        try:
            try:
                raise err
            except ValueError as e:
                raise err1 from e
        except ValueError:
            raise err2  # noqa: B904 # This sets the context
    except ValueError as e:
        assert list(chan_log.format_error_chain(e)) == list(  # noqa: PT017
            chain(_get_data(err2), _get_data(err1), _get_data(err))
        )


class TestFormatErrorChain:
    @staticmethod
    def get_errors(exc: Exception) -> list[str]:
        # The limit stops a failure from using all of the memory
        lines = islice(chan_log.format_error_chain(exc), 1000)
        return [line for line in lines if line and not line.startswith(" ")]

    def test_from_self(self) -> None:
        err = ValueError("foo")
        with pytest.raises(ValueError, match="foo"):
            raise err from err

        assert self.get_errors(err) == ["ValueError('foo')"]

    def test_loop(self) -> None:
        first = ValueError("first")
        second = ValueError("second")
        first.__cause__ = second
        second.__cause__ = first
        assert self.get_errors(first) == [
            "ValueError('first')",
            "ValueError('second')",
        ]

    def test_from_none(self) -> None:
        """The hidden exception isn't in the traceback, so don't show it here"""

        def fail() -> None:
            try:
                int("hidden")
            except ValueError:
                raise TypeError("shown") from None

        with pytest.raises(TypeError, match="shown") as exc_info:
            fail()

        assert isinstance(exc_info.value.__context__, ValueError)
        assert self.get_errors(exc_info.value) == ["TypeError('shown')"]

    def test_group(self) -> None:
        cause = TypeError("cause")
        first = ValueError("first")
        first.__cause__ = cause
        group = ExceptionGroup(
            "outer", [first, ExceptionGroup("inner", [KeyError("second")])]
        )
        group.__cause__ = OSError("group cause")
        # Only the exceptions, not their attributes
        lines = [
            line
            for line in chan_log.format_error_chain(group)
            if line and " = " not in line
        ]
        assert lines == [
            repr(group),
            "Exceptions in this group:",
            "  ValueError('first')",
            "  TypeError('cause')",
            f"  {group.exceptions[1]!r}",
            "  Exceptions in this group:",
            "    KeyError('second')",
            "OSError('group cause')",
        ]

    def test_group_loop(self) -> None:
        err = ValueError("foo")
        group = ExceptionGroup("group", [err])
        err.__context__ = group
        assert self.get_errors(group) == [
            repr(group),
            "Exceptions in this group:",
        ]

    def test_repr_error(self) -> None:
        class BadError(Exception):
            @override
            def __repr__(self) -> str:
                raise ValueError("foo")

        assert self.get_errors(BadError()) == [
            "<error in repr: ValueError: foo>"
        ]


class TestFormatAttrs:
    def test_property_error(self) -> None:
        class Foo:
            a = 1

            @property
            def b(self) -> int:
                raise RuntimeError("foo")

            c = 3

        assert list(chan_log.format_attrs(Foo(), ignore_dunder=True)) == [
            "a = 1",
            "b = '<error getting value: RuntimeError: foo>'",
            "c = 3",
        ]

    def test_repr_error(self) -> None:
        class Bad:
            @override
            def __repr__(self) -> str:
                raise RuntimeError("foo")

        class Foo:
            a = Bad()
            b = 2

        assert list(chan_log.format_attrs(Foo(), ignore_dunder=True)) == [
            "a = <error in repr: RuntimeError: foo>",
            "b = 2",
        ]

    def test_skip(self) -> None:
        class Foo:
            a = 1

            @property
            def b(self) -> int:
                raise AssertionError("This shouldn't be read")

        assert list(
            chan_log.format_attrs(Foo(), ignore_dunder=True, skip={"b"})
        ) == ["a = 1"]


class TestFormatRequestsExc:
    @staticmethod
    def get_error(*, stream: bool) -> requests.HTTPError:
        response = requests.get("https://example.com/", stream=stream)
        with pytest.raises(requests.HTTPError) as exc_info:
            response.raise_for_status()

        return exc_info.value

    def test_response(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET", "https://example.com/", status=500, body="the body"
        )
        lines = list(chan_log.format_requests_exc(self.get_error(stream=False)))
        assert "Request Info" in lines
        assert "  url = 'https://example.com/'" in lines
        assert "Response Info" in lines
        assert "  status_code = 500" in lines
        assert [line for line in lines if "the body" in line] == [
            "  content = b'the body'",
            "  text = 'the body'",
        ]
        assert not [line for line in lines if line.startswith("  __")]

    def test_stream(self, mock_requests: RequestsMock) -> None:
        """Formatting the error shouldn't download the response"""
        mock_requests.add(
            "GET", "https://example.com/", status=500, body="the body"
        )
        error = self.get_error(stream=True)
        lines = list(chan_log.format_requests_exc(error))
        assert "  status_code = 500" in lines
        assert lines[-1] == "  content = <not downloaded>"
        assert not [line for line in lines if "the body" in line]
        # It can still be read after this
        assert error.response is not None
        assert error.response.raw.read() == b"the body"

    def test_no_response(self) -> None:
        assert (
            list(chan_log.format_requests_exc(requests.ConnectionError("foo")))
            == []
        )


class TestTruncateLines:
    def test_lengths(self) -> None:
        assert chan_log.truncate_lines("abc\n\nabcd\nab", 3) == (
            "abc\n\nabc... [truncated, 4 characters]\nab"
        )


class TestFindSecrets:
    async def test_config(self, mock_bot_factory: MockBotFactory) -> None:
        bot = mock_bot_factory(
            config={
                "api_keys": {"foo": "api-key", "unset": None},
                "user_agent": "agent",
                "connections": [
                    {
                        "name": "net",
                        "nick": "nick",
                        "channels": [{"name": "#foo", "key": "channel-key"}],
                        "connection": {
                            "server": "server",
                            "password": "server-password",
                        },
                        "nickserv": {"nickserv_password": "ns-password"},
                        "sasl": {"user": "user", "pass": "sasl-password"},
                        "oper_pw": "oper-password",
                    }
                ],
                "plugins": {"custom": {"auth_token": "custom-token"}},
            }
        )
        assert sorted(chan_log.find_secrets(bot.settings.model_dump())) == [
            "api-key",
            "channel-key",
            "custom-token",
            "ns-password",
            "oper-password",
            "sasl-password",
            "server-password",
        ]


class TestRedact:
    @pytest.mark.parametrize(
        ("secret", "text"),
        [
            ("foobar", "a foobar b"),
            ("foo bar/", "a foo%20bar%2F b"),
            ("foo bar/", "a foo+bar%2F b"),
            ("foo\\bar", repr("a foo\\bar b").strip("'")),
            ('foo"bar', 'a foo\\"bar b'),
        ],
        ids=["plain", "url", "query", "repr", "json"],
    )
    def test_known(self, secret: str, text: str) -> None:
        assert chan_log.redact(text, [secret]) == "a [redacted] b"

    def test_overlapping(self) -> None:
        assert (
            chan_log.redact("foobar foobarbaz", ["foobar", "foobarbaz"])
            == "[redacted] [redacted]"
        )

    def test_short(self) -> None:
        """Short values would remove parts of other words"""
        assert chan_log.redact("a password", ["", "pass"]) == "a password"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (
                "{'Authorization': 'Bearer foo', 'Accept': '*/*'}",
                "{'Authorization': '[redacted]', 'Accept': '*/*'}",
            ),
            (
                """{'Set-Cookie': 'a="b\\'c"; Path=/', 'Server': 'd'}""",
                "{'Set-Cookie': '[redacted]', 'Server': 'd'}",
            ),
            (
                "{'X-CMC_PRO_API_KEY': b'foo'}",
                "{'X-CMC_PRO_API_KEY': b'[redacted]'}",
            ),
            (
                """b'{"access_token":"foo","expires_in":3600}'""",
                """b'{"access_token":"[redacted]","expires_in":3600}'""",
            ),
            (
                "https://example.com/?q=a&api_key=foo&page=2",
                "https://example.com/?q=a&api_key=[redacted]&page=2",
            ),
            ("/data?APPID=foo", "/data?APPID=[redacted]"),
            (
                "body = 'client_secret=foo&grant_type=bar'",
                "body = 'client_secret=[redacted]&grant_type=bar'",
            ),
            (
                "https://user:foo@example.com:80/",
                "https://user:[redacted]@example.com:80/",
            ),
            (
                "<RequestsCookieJar[<Cookie a=foo bar for example.com/>]>",
                "<RequestsCookieJar[<Cookie a=[redacted] for example.com/>]>",
            ),
            (
                "Cookie(version=0, name='a', value='foo', port=None)",
                "Cookie(version=0, name='a', value='[redacted]', port=None)",
            ),
        ],
    )
    def test_unknown(self, text: str, expected: str) -> None:
        assert chan_log.redact(text, []) == expected

    @pytest.mark.parametrize(
        "text",
        [
            "lst = sorted(values, key=len)",
            "https://example.com:80/foo?q=monkey",
            "{'name': 'foo', 'tokens': 5}",
            "KeyError: 'key'",
        ],
    )
    def test_not_secret(self, text: str) -> None:
        assert chan_log.redact(text, []) == text


def _request_error() -> requests.HTTPError:
    response = requests.get(
        "https://example.com/",
        # The name of this doesn't look like a secret
        params={"q": "config value", "page": "2"},
        headers={"Authorization": "Bearer header-value"},
    )
    with pytest.raises(requests.HTTPError) as exc_info:
        response.raise_for_status()

    return exc_info.value


class TestOnHookEnd:
    async def get_event(
        self, mock_bot: MockBot, error: Exception
    ) -> PostHookEvent[None]:
        """Get the event for a hook which failed"""
        conn = await mock_bot.build_client(MockClient)
        launched_hook = MagicMock()
        launched_hook.plugin.title = "foo"
        launched_hook.function_name = "bar"
        launched_event = Event(bot=mock_bot, conn=conn, hook=launched_hook)
        with pytest.raises(type(error)) as exc_info:
            raise error

        return PostHookEvent(
            hook=MagicMock(),
            base_event=launched_event,
            launched_hook=launched_hook,
            launched_event=launched_event,
            error=(exc_info.type, exc_info.value, exc_info.tb),
        )

    async def run_hook(
        self, mock_bot: MockBot, error: Exception | None = None
    ) -> list[str]:
        """Run the hook for a hook which failed, and return the messages it logs"""
        if error is None:
            error = ValueError("hook error")

        event = await self.get_event(mock_bot, error)
        with patch.object(mock_bot, "admin_log") as admin_log:
            assert wrap_hook_response(chan_log.on_hook_end, event) == []

        messages = [args[0] for _, args, _ in admin_log.mock_calls]
        assert admin_log.mock_calls == [call(message) for message in messages]
        return messages

    async def test_logs_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        patch_paste.side_effect = ["<traceback>", "<event>"]
        assert await self.run_hook(mock_bot) == [
            "Error occurred in foo.bar",
            "ValueError: hook error",
            "Traceback: <traceback>",
            "Event: <event>",
        ]
        lines = patch_paste.mock_calls[0].args[0].splitlines()
        assert lines[0] == "Traceback (most recent call last):"
        assert lines[-1] == "ValueError: hook error"
        assert "" not in lines

    async def test_multiline_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        """The whole error should be logged, not only the last line"""
        patch_paste.return_value = "<paste>"
        error = ValueError("first\n  second")
        error.add_note("a note")
        messages = await self.run_hook(mock_bot, error)
        assert messages[1] == "ValueError: first second a note"

    async def test_paste_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        error = OSError("paste failed\nfor some reason")
        error.add_note("a note")
        patch_paste.side_effect = error
        assert await self.run_hook(mock_bot) == [
            "Error occurred in foo.bar",
            "ValueError: hook error",
            "Error occurred while gathering traceback OSError: paste failed for some reason a note",
            "Error occurred while gathering error data OSError: paste failed for some reason a note",
        ]

    async def test_format_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        patch_paste.return_value = "<event>"
        with patch(
            "plugins.core.chan_log.traceback.format_exception",
            side_effect=TypeError("can't format"),
        ):
            messages = await self.run_hook(mock_bot)

        assert messages == [
            "Error occurred in foo.bar",
            "Error occurred while formatting error TypeError: can't format",
            "Event: <event>",
        ]

    async def test_long_value(
        self, mock_bot_factory: MockBotFactory, patch_paste: MagicMock
    ) -> None:
        """The rest of the error should be shown, without part of a secret"""
        bot = mock_bot_factory(config={"api_keys": {"foo": "config-value"}})
        patch_paste.return_value = "<paste>"
        # The secret is where the line is truncated
        error = ValueError("a" * (chan_log.MAX_LINE_LENGTH - 20))
        error.args = (f"{error.args[0]}config-value{'b' * 100}",)
        error.__cause__ = TypeError("the cause")
        await self.run_hook(bot, error)
        paste = patch_paste.mock_calls[1].args[0]
        assert "characters]\n" in paste
        assert "config" not in paste
        assert "TypeError('the cause')" in paste

    async def test_secrets_error(
        self, mock_bot: MockBot, patch_paste: MagicMock
    ) -> None:
        """Nothing which could have a secret is shown if they can't be found"""
        event = await self.get_event(mock_bot, ValueError("hook error"))
        with (
            patch.object(mock_bot, "admin_log") as admin_log,
            patch(
                "plugins.core.chan_log.find_secrets",
                side_effect=TypeError("bad config"),
            ),
            pytest.raises(TypeError, match="bad config"),
        ):
            wrap_hook_response(chan_log.on_hook_end, event)

        assert admin_log.mock_calls == [
            call("Error occurred in foo.bar: ValueError")
        ]
        assert patch_paste.mock_calls == []

    async def test_redacts_secrets(
        self,
        mock_bot_factory: MockBotFactory,
        mock_requests: RequestsMock,
        patch_paste: MagicMock,
    ) -> None:
        bot = mock_bot_factory(config={"api_keys": {"foo": "config value"}})
        mock_requests.add(
            "GET",
            "https://example.com/",
            status=500,
            json={"access_token": "response-value"},
            headers={"Set-Cookie": "session=cookie-value"},
        )
        error = _request_error()
        # Make sure that this would fail without redacting it
        assert "config+value" in str(error)

        patch_paste.side_effect = ["<traceback>", "<event>"]
        assert await self.run_hook(bot, error) == [
            "Error occurred in foo.bar",
            "requests.exceptions.HTTPError: 500 Server Error: Internal Server Error for url: https://example.com/?q=[redacted]&page=2",
            "Traceback: <traceback>",
            "Event: <event>",
        ]
        pastes = [args[0] for _, args, _ in patch_paste.mock_calls]
        assert len(pastes) == 2
        assert "https://example.com/?q=[redacted]&page=2" in pastes[1]
        for paste in pastes:
            for value in (
                "config+value",
                "header-value",
                "response-value",
                "cookie-value",
            ):
                assert value not in paste
