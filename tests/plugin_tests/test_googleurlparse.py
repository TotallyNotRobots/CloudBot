import pytest

from plugins import googleurlparse


@pytest.mark.parametrize(
    ("text", "url"),
    [("www.google.com/url?thing&url=example.com", "example.com")],
)
def test_google_url(text: str, url) -> None:
    match = googleurlparse.spamurl.search(text)
    assert match
    assert googleurlparse.google_url(match) == url


class TestURLRegex:
    @pytest.mark.parametrize(
        ("text", "value"),
        [
            (
                "https://www.google.com/url?q=1&url=https%3A%2F%2Fexample.com",
                "https://example.com",
            ),
            (
                "google.com/url?q=1&url=https%3A%2F%2Fexample.com",
                "https://example.com",
            ),
            (
                "look at https://www.google.com/url?q=1&url=https%3A%2F%2Fexample.com it is good",
                "https://example.com",
            ),
            (
                "https://google.com/url?q=1&url=foo https://google.com/url?q=1&url=https%3A%2F%2Fexample.com",
                "https://example.com",
            ),
        ],
    )
    def test_match(self, text: str, value: str) -> None:
        match = googleurlparse.spamurl.search(text)
        assert match is not None
        assert googleurlparse.google_url(match) == value

    @pytest.mark.parametrize(
        "text",
        [
            "https://fakegoogle.com/url?q=1&url=foo",
            "https://wwwxgoogle.com/url?q=1&url=foo",
            "https://mail.google.com/url?q=1&url=foo",
            "https://www.google.com/search?q=foo",
        ],
    )
    def test_no_match(self, text: str) -> None:
        assert googleurlparse.spamurl.search(text) is None
