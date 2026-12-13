from __future__ import annotations

import random
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import CloudBot

vsquotes: list[str] = []


@hook.on_start()
def load_quotes(bot: CloudBot) -> None:
    """- Import quotes from data directory."""
    vsquotes.clear()
    with open((bot.data_path / "verysmart.txt"), encoding="utf-8") as fp:
        vsquotes.extend(quote.strip() for quote in fp.readlines())


@hook.command(
    "smart", "verysmart", "vs", "iamverysmart", "iavs", autohelp=False
)
def verysmart() -> str:
    """- Return a random choice from the quote list."""
    return random.choice(vsquotes)
