from unittest.mock import call, patch

import pytest

from cloudbot.util import http


def test_open_request() -> None:
    with (
        patch("urllib.request.Request") as mocked,
        patch("urllib.request.build_opener") as mocked_open_build,
    ):
        http.open_request("https://host.invalid")
        assert mocked.mock_calls == [
            call("https://host.invalid", None, method=None),
            call().add_header(
                "User-Agent", "Cloudbot/DEV http://github.com/CloudDev/CloudBot"
            ),
        ]
        assert mocked_open_build.mock_calls == [call(), call().open(mocked())]


def test_open_request_with_cookies() -> None:
    with (
        patch("urllib.request.Request") as mocked,
        patch("urllib.request.build_opener") as mocked_open_build,
        patch("urllib.request.HTTPCookieProcessor") as mocked_cookie_proc,
    ):
        http.open_request(
            "https://host.invalid", cookies=True, referer="https://example.com"
        )
        assert mocked.mock_calls == [
            call("https://host.invalid", None, method=None),
            call().add_header(
                "User-Agent", "Cloudbot/DEV http://github.com/CloudDev/CloudBot"
            ),
            call().add_header("Referer", "https://example.com"),
        ]
        assert mocked_open_build.mock_calls == [
            call(mocked_cookie_proc(http.jar)),
            call(mocked_cookie_proc(http.jar)).open(mocked()),
        ]


def test_get_soup() -> None:
    test_data = """
    <html>
        <body>
            <div class="thing"><p>foobar</p></div>
        </body>
    </html>
    """
    with patch("cloudbot.util.http.get", lambda *a, **k: test_data):  # noqa: ARG005
        soup = http.get_soup("http://example.com")
        tag = soup.find("div", {"class": "thing"})
        assert tag is not None
        subtag = tag.p
        assert subtag is not None
        assert subtag.text == "foobar"


class TestLinkRegex:
    regex = http.link_regex("example.com", path="/([0-9]+)")

    @pytest.mark.parametrize(
        "text",
        [
            "https://example.com/12",
            "http://example.com/12",
            "://example.com/12",
            "example.com/12",
            "HTTPS://Example.COM/12",
            "https://example.com:8080/12",
            "see https://example.com/12?foo=bar#baz ok",
            "see example.com/12, ok",
            "see:example.com/12",
            "(https://example.com/12)",
            "<example.com/12>",
            "\x02example.com/12\x02",
            "\x034example.com/12",
            "\x0304example.com/12\x03",
            "\x034,5example.com/12",
            "\x034,05example.com/12",
            "\x0304,5example.com/12",
            "\x0304,05https://example.com/12",
        ],
    )
    def test_match(self, text: str) -> None:
        match = self.regex.search(text)
        assert match is not None
        assert match.group(1) == "12"

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "https://example.com",
            "https://example.com/foo",
            "https://examplexcom/12",
            "https://fakeexample.com/12",
            "fakeexample.com/12",
            "fake-example.com/12",
            "04example.com/12",
            "https://www.example.com/12",
            "www.example.com/12",
            "https://example.com.foo.invalid/12",
            "https://foo.invalid/example.com/12",
            "https://foo.invalid/https://example.com/12",
            "https://foo.invalid/?url=https://example.com/12",
            "foo@example.com/12",
        ],
    )
    def test_no_match(self, text: str) -> None:
        assert self.regex.search(text) is None

    @pytest.mark.parametrize(
        ("text", "matches"),
        [
            ("https://example.com/12", True),
            ("https://www.example.com/12", True),
            ("a.b-c.example.com/12", True),
            ("https://fakeexample.com/12", False),
            ("https://www.fakeexample.com/12", False),
            ("https://example.com.foo.invalid/12", False),
        ],
    )
    def test_subdomains(self, text: str, matches: bool) -> None:
        regex = http.link_regex("*.example.com", path="/([0-9]+)")
        assert (regex.search(text) is not None) is matches

    @pytest.mark.parametrize(
        ("text", "value"),
        [
            ("https://exm.pl/12", "12"),
            ("https://example.com/item/12", "12"),
            ("https://exm.pl/item/12", None),
            ("https://example.com/12", None),
        ],
    )
    def test_path_per_host(self, text: str, value: str | None) -> None:
        regex = http.link_regex(
            ("exm.pl", "/"), ("example.com", "/item/"), path="([0-9]+)"
        )
        match = regex.search(text)
        assert (match and match.group(1)) == value

    @pytest.mark.parametrize(
        ("text", "first", "last"),
        [
            ("example.com/1", "1", "1"),
            ("example.com/1 example.com/2", "1", "2"),
            ("https://example.com/1 https://example.com/2", "1", "2"),
            ("https://example.com/1 example.com/2", "1", "1"),
            ("example.com/1 https://example.com/2", "1", "2"),
        ],
    )
    def test_multiple_links(self, text: str, first: str, last: str) -> None:
        match = self.regex.search(text)
        assert match is not None
        assert match.group(1) == first

        last_regex = http.link_regex("example.com", path="/([0-9]+)", last=True)
        match = last_regex.search(text)
        assert match is not None
        assert match.group(1) == last
