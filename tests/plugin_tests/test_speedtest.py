from __future__ import annotations

import pytest

from plugins import speedtest


class TestURLRegex:
    @pytest.mark.parametrize(
        ("text", "value"),
        [
            ("https://www.speedtest.net/my-result/1234", "1234"),
            ("http://www.speedtest.net/my-result/1234", "1234"),
            ("://www.speedtest.net/my-result/1234", "1234"),
            ("www.speedtest.net/my-result/1234", "1234"),
            (
                "look at https://www.speedtest.net/my-result/1234 it is good",
                "1234",
            ),
            ("look at www.speedtest.net/my-result/1234 it is good", "1234"),
            ("(www.speedtest.net/my-result/1234)", "1234"),
            (
                "https://www.speedtest.net/my-result/1 https://www.speedtest.net/my-result/2",
                "2",
            ),
            (
                "https://www.speedtest.net/my-result/1 www.speedtest.net/my-result/2",
                "1",
            ),
        ],
    )
    def test_match(self, text: str, value: str) -> None:
        match = speedtest.speedtest_re.search(text)
        assert match is not None
        assert match.group(1) == value

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "https://fakewww.speedtest.net/my-result/1234",
            "fakewww.speedtest.net/my-result/1234",
            "fake-www.speedtest.net/my-result/1234",
            "https://wwwxspeedtest.net/my-result/1234",
            "https://www.speedtest.net.example.com/my-result/1234",
            "https://example.com/www.speedtest.net/my-result/1234",
            "https://example.com/?u=www.speedtest.net/my-result/1234",
            "foo@www.speedtest.net/my-result/1234",
        ],
    )
    def test_no_match(self, text: str) -> None:
        assert speedtest.speedtest_re.search(text) is None
