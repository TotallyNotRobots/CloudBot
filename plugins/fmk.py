from __future__ import annotations

import random
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.bot import AbstractBot
    from cloudbot.event_functions import EventMessage

fmklist: list[str] = []


@hook.on_start()
def load_fmk(bot: AbstractBot) -> None:
    fmklist.clear()
    with (bot.data_path / "fmk.txt").open(encoding="utf-8") as f:
        fmklist.extend(
            line.strip() for line in f.readlines() if not line.startswith("//")
        )


@hook.command("fmk", autohelp=False)
def fmk(text: str, message: EventMessage) -> None:
    """[nick] - Fuck, Marry, Kill"""
    message(
        " {} FMK - {}, {}, {}".format(
            (text.strip() if text.strip() else ""),
            random.choice(fmklist),
            random.choice(fmklist),
            random.choice(fmklist),
        )
    )
