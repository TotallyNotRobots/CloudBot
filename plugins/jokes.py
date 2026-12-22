from __future__ import annotations

import random
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from pathlib import Path

    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.event_functions import EventIsNickValid, EventMessage

joke_lines: dict[str, list[str]] = {}


def load_joke_file(path: Path) -> list[str]:
    """Loads all the lines from a file, excluding blanks and lines that have been 'commented out'."""
    with path.open(encoding="utf-8") as f:
        return [
            line.strip()
            for line in f
            if line.strip() and not line.startswith("//")
        ]


@hook.on_start()
def load_jokes(bot: AbstractBot) -> None:
    """Load strings into memory from files in the data directory.
    Put 'NAME.txt' in `file_list` to make those strings available as `joke_lines['NAME']`.
    """
    file_list = [
        "yo_momma.txt",
        "do_it.txt",
        "puns.txt",
        "confucious.txt",
        "one_liners.txt",
        "wisdom.txt",
        "book_puns.txt",
        "lawyerjoke.txt",
        "kero.txt",
    ]
    for file_name in file_list:
        file_path = bot.data_path / file_name
        joke_lines[file_path.stem] = load_joke_file(file_path)


@hook.command()
def yomomma(
    text: str, nick, conn: Client, is_nick_valid: EventIsNickValid
) -> str:
    """<nick> - Tells a yo momma joke to <nick>."""
    target = text.strip()
    if not is_nick_valid(target) or target.lower() == conn.nick.lower():
        target = nick

    joke = random.choice(joke_lines["yo_momma"]).lower()
    return f"{target}, {joke}"


@hook.command(autohelp=False)
def doit(message: EventMessage) -> None:
    """- Prints a do it line, example: mathematicians do with a pencil."""
    message(random.choice(joke_lines["do_it"]))


@hook.command(autohelp=False)
def pun(message: EventMessage) -> None:
    """- Come on everyone loves puns right?"""
    message(random.choice(joke_lines["puns"]))


@hook.command(autohelp=False)
def confucious(message: EventMessage) -> None:
    """- Confucious say man standing on toilet is high on pot.
    (Note that the spelling is deliberate: https://www.urbandictionary.com/define.php?term=Confucious)
    """
    saying = random.choice(joke_lines["confucious"]).lower()
    message(f"Confucious say {saying}")


@hook.command(autohelp=False)
def dadjoke(message: EventMessage) -> None:
    """- Love em or hate em, bring on the dad jokes."""
    message(random.choice(joke_lines["one_liners"]))


@hook.command(autohelp=False)
def wisdom(message: EventMessage) -> None:
    """- Words of wisdom from various bathroom stalls."""
    message(random.choice(joke_lines["wisdom"]))


@hook.command(autohelp=False)
def bookpun(message: EventMessage) -> None:
    """- Suggests a pun of a book title/author."""
    # suggestions = ["Why not try", "You should read", "You gotta check out"]
    message(random.choice(joke_lines["book_puns"]))


@hook.command("boobs", "boobies")
def boobies(text: str) -> str:
    """<text> - Everything is better with boobies!"""
    boob = "\u2299"
    out = text.strip()
    out = out.replace("o", boob).replace("O", boob).replace("0", boob)
    if out == text.strip():
        return f"Sorry I couldn't turn anything in '{out}' into boobs for you."

    return out


@hook.command(autohelp=False)
def zombs() -> str:
    """- Prints some fucked up shit."""
    return "\u2299\u2299\u0505\u0f0d\u0020\u0e88\u0020\u25de\u0c6a\u25df\u0e88\u0020\u0f0d\u0648"


@hook.command("awesome", "iscool", "cool")
def awesome(text: str, is_nick_valid: EventIsNickValid) -> str:
    """<nick> - Returns a link to show <nick> how awesome they are.
    See https://github.com/sebastianbarfurth/is-awesome.cool
    """
    target = text.split(" ", maxsplit=1)[0]
    if not is_nick_valid(target):
        return f"Sorry I can't tell {target} how awesome they are."

    link = f"http://{target}.is-awesome.cool/"
    return f"{target}: I am blown away by your recent awesome action(s). Please read \x02{link}\x02"


@hook.command(autohelp=False)
def triforce(message: EventMessage) -> None:
    """- Returns a triforce!"""
    top = ["\u00a0\u25b2", "\u00a0\u00a0\u25b2", "\u25b2", "\u00a0\u25b2"]
    bottom = ["\u25b2\u00a0\u25b2", "\u25b2 \u25b2", "\u25b2\u25b2"]
    message(random.choice(top))
    message(random.choice(bottom))


@hook.command("kero", "kerowhack")
def kero(text: str) -> str:
    """<text> - Returns the text input the way kerouac5 would say it."""
    keror = random.choice(joke_lines["kero"]).upper()
    if keror == "???? WTF IS":
        out = f"{keror} {text.upper()}"
    else:
        out = f"{text.upper()} {keror}"

    return out


@hook.command(autohelp=False)
def lawyerjoke(message: EventMessage) -> None:
    """- Returns a lawyer joke, so lawyers know how much we hate them."""
    message(random.choice(joke_lines["lawyerjoke"]))


@hook.command(autohelp=False)
def fuck() -> str:
    """- Returns something funny."""
    return "something funny."
