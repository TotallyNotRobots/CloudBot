from __future__ import annotations

import locale
import math
from typing import TYPE_CHECKING

import requests
from requests import HTTPError

from cloudbot import hook
from cloudbot.util.http import parse_soup

if TYPE_CHECKING:
    from cloudbot.event_functions import EventReply

scrape_url = "http://www.myfitnesspal.com/food/diary/{}"


@hook.command("mfp", "myfitnesspal")
def mfp(text: str, reply: EventReply) -> str:
    """<user> - returns macros from the MyFitnessPal food diary of <user>"""
    request = requests.get(scrape_url.format(text))

    try:
        request.raise_for_status()
    except HTTPError as e:
        reply(f"Failed to fetch info ({e.response.status_code})")
        raise

    if request.status_code != requests.codes.ok:
        return f"Failed to fetch info ({request.status_code})"

    output = f"Diary for {text}: "

    try:
        soup = parse_soup(request.text)

        title = soup.find("h1", {"class": "main-title"})
        if title:
            if title.text == "This Food Diary is Private":
                return f"{text}'s food diary is private."

            if title.text == "This Username is Invalid":
                return f"User {text} does not exist."

        # the output of table depends on the user's MFP profile configuration
        headers = get_headers(soup)
        totals = get_values(soup, "total")
        remaining = get_values(soup, "alt")

        for idx, val in enumerate(headers["captions"]):
            output += "{caption}: {total}/{remain}{units} ({pct}%) ".format(
                caption=val,
                total=totals[idx],
                remain=remaining[idx],
                units=headers["units"][idx],
                pct=math.floor((totals[idx] / remaining[idx]) * 100),
            )

        output += f" ({scrape_url.format(text)})"

    except Exception:
        reply("Error parsing results.")
        raise

    return output


def get_headers(soup):
    """get nutrient headers from the soup"""
    headers: dict[str, list[str]] = {"captions": [], "units": []}

    footer = soup.find("tfoot")
    for cell in footer.findAll("td", {"class": "nutrient-column"}):
        div = cell.find("div")
        headers["units"].append(div.text)
        headers["captions"].append(div.previous_sibling.strip())

    return headers


def get_values(soup, row_class):
    """get values from a specific summary row based on the row class"""
    locale.setlocale(locale.LC_ALL, "en_US.UTF-8")  # for number parsing

    values: list[int] = []

    cells = soup.find("tr", {"class": row_class}).find_all("td")

    for elem in cells[1:]:
        # if there's a child span with class "macro-value", use its value
        # otherwise use the cell text
        span = elem.find("span", {"class": "macro-value"})
        if span:
            value = span.text
        else:
            value = elem.text

        if value.strip() != "":
            values.append(locale.atoi(value))

    return values
