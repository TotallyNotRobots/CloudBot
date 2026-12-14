from __future__ import annotations

import json
import random
import re
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import CloudBot

gnomecards: dict[str, list[str]] = {}


@hook.on_start()
def shuffle_deck(bot: CloudBot) -> None:
    gnomecards.clear()
    with open((bot.data_path / "gnomecards.json"), encoding="utf-8") as f:
        gnomecards.update(json.load(f))


@hook.command("cah")
def CAHwhitecard(text: str) -> str:
    """<text> - Submit text to be used as a CAH whitecard"""
    return random.choice(gnomecards["black"]).format(text)


@hook.command("cahb")
def CAHblackcard(text: str) -> str:
    """<text> - Submit text with _ for the bot to fill in the rest. You can submit text with multiple _"""
    CardText = text.strip()

    def blankfiller(matchobj):  # pyrefly: ignore[unused-parameter, implicit-any-parameter, unannotated-return]  # noqa: ARG001
        return random.choice(gnomecards["white"])

    return re.sub(r"\b_\b", blankfiller, CardText)
