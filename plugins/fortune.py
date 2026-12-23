from __future__ import annotations

import random
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot

fortunes: list[str] = []


@hook.on_start()
def load_fortunes(bot: AbstractBot) -> None:
    path = bot.data_path / "fortunes.txt"
    fortunes.clear()
    with path.open(encoding="utf-8") as f:
        fortunes.extend(
            line.strip() for line in f.readlines() if not line.startswith("//")
        )


@hook.command(autohelp=False)
async def fortune() -> str:
    """- hands out a fortune cookie"""
    return random.choice(fortunes)
