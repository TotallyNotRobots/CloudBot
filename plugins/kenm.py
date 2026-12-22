from __future__ import annotations

import random
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event_functions import EventMessage

kenm_data: list[str] = []


@hook.on_start()
def load_kenm(bot: AbstractBot) -> None:
    kenm_data.clear()
    with (bot.data_path / "kenm.txt").open(encoding="utf-8") as f:
        kenm_data.extend(
            line.strip() for line in f.readlines() if not line.startswith("//")
        )


@hook.command("kenm", autohelp=False)
def kenm(message: EventMessage) -> None:
    """- Wisdom from Ken M."""
    message(random.choice(kenm_data))
