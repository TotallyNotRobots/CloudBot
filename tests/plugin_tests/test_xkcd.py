from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from plugins import xkcd

if TYPE_CHECKING:
    from collections.abc import Generator

    from responses import RequestsMock

DATA_PATH = Path.cwd() / "tests" / "data" / "xkcd"


def get_files() -> Generator[int]:
    for file in DATA_PATH.rglob("*.json"):
        yield int(file.stem)


def load_data(xkcd_id: int) -> Any:
    file = DATA_PATH / f"{xkcd_id}.json"

    with file.open(encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.parametrize("xkcd_id", list(get_files()))
def test_info(xkcd_id, mock_requests: RequestsMock) -> None:
    data = load_data(xkcd_id)
    mock_requests.add(
        "GET", f"http://www.xkcd.com/{xkcd_id}/info.0.json", json=data
    )

    date = dt.date(
        year=int(data["year"]), month=int(data["month"]), day=int(data["day"])
    )

    no_url = f"xkcd: \x02{data['title']}\x02 ({date:%d %B %Y})"

    with_url = f"{no_url} | http://www.xkcd.com/{xkcd_id}"

    assert xkcd.xkcd_info(str(xkcd_id)) == no_url
    assert xkcd.xkcd_info(str(xkcd_id), True) == with_url


def test_search(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        "http://www.ohnorobot.com/?s=foo&Search=Search&comic=56&e=0&n=0&b=0&m=0&d=0&t=0",
        body="""
        <li>
        <div class="tinylink">
            https://xkcd.com/45
        </div>
        </li>
        """,
    )

    mock_requests.add(
        "GET",
        "http://www.xkcd.com/45%0A%20%20%20%20%20%20%20/info.0.json",
        json={"year": 2020, "month": 8, "day": 7, "title": "test title"},
    )

    assert xkcd.xkcd("foo") == (
        "xkcd: \x02test title\x02 (07 August 2020) | "
        "http://www.xkcd.com/45%0A%20%20%20%20%20%20%20"
    )


def test_search_no_results(mock_requests: RequestsMock) -> None:
    mock_requests.add(
        "GET",
        "http://www.ohnorobot.com/?s=foo&Search=Search&comic=56&e=0&n=0&b=0&m=0&d=0&t=0",
        json={},
    )

    assert xkcd.xkcd("foo") == "No results found!"


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("", None),
        ("https://xkcd.com/2345", "/2345"),
        ("://xkcd.com/2345", "/2345"),
        ("xkcd.com/2345", None),
        ("https://fakexkcd.com/2345", None),
        ("https://xkcd.com.my.evil.domain", None),
    ],
)
def test_url_regex(text: str, value: str | None) -> None:
    match = xkcd.xkcd_re.search(text)
    if match is None:
        assert value is None
    else:
        assert match.group(3) == value
