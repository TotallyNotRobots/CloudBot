from __future__ import annotations

import random
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot

vsquotes: list[str] = []


@hook.on_start()
def load_quotes(bot: AbstractBot) -> None:
    """- Import quotes from data directory."""
    vsquotes.clear()
    with (bot.data_path / "verysmart.txt").open(encoding="utf-8") as fp:
        vsquotes.extend(quote.strip() for quote in fp.readlines())


@hook.command(
    "smart", "verysmart", "vs", "iamverysmart", "iavs", autohelp=False
)
def verysmart() -> str:
    """- Return a random choice from the quote list."""
    return random.choice(vsquotes)
