"""
formatting.py

Contains functions for formatting and working with strings.

The licensing for this module isn't solid, because I started working on this module before I had a proper
system for tracking code licences. If your code is in this file and you have any queries, contact me by
email at <lukeroge@gmail.com>!

Maintainer:
    - Luke Rogers <https://github.com/lukeroge>

License:
    GPL v3

License for final section (all code after the "DJANGO LICENCE" comment):
    BSD license

    Copyright (c) Django Software Foundation and individual contributors.
    All rights reserved.

    Redistribution and use in source and binary forms, with or without modification,
    are permitted provided that the following conditions are met:

        1. Redistributions of source code must retain the above copyright notice,
           this list of conditions and the following disclaimer.

        2. Redistributions in binary form must reproduce the above copyright
           notice, this list of conditions and the following disclaimer in the
           documentation and/or other materials provided with the distribution.

        3. Neither the name of Django nor the names of its contributors may be used
           to endorse or promote products derived from this software without
           specific prior written permission.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
    ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
    WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
    DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
    ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
    (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
    LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
    ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
    (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
    SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""

from __future__ import annotations

import re
import warnings
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any, AnyStr, Final

from typing_extensions import Protocol, override

from cloudbot.util.colors import strip_irc

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Mapping, Sequence

# Constants

IRC_COLOR_RE = re.compile(r"(\x03(\d+,\d+|\d)|[\x0f\x02\x16\x1f])")

REPLACEMENTS = {
    "a": "\xe4",
    "b": "\u0411",
    "c": "\u010b",
    "d": "\u0111",
    "e": "\xeb",
    "f": "\u0192",
    "g": "\u0121",
    "h": "\u0127",
    "i": "\xed",
    "j": "\u0135",
    "k": "\u0137",
    "l": "\u013a",
    "m": "\u1e41",
    "n": "\xf1",
    "o": "\xf6",
    "p": "\u03c1",
    "q": "\u02a0",
    "r": "\u0157",
    "s": "\u0161",
    "t": "\u0163",
    "u": "\xfc",
    "v": "",
    "w": "\u03c9",
    "x": "\u03c7",
    "y": "\xff",
    "z": "\u017a",
    "A": "\xc5",
    "B": "\u0392",
    "C": "\xc7",
    "D": "\u010e",
    "E": "\u0112",
    "F": "\u1e1e",
    "G": "\u0120",
    "H": "\u0126",
    "I": "\xcd",
    "J": "\u0134",
    "K": "\u0136",
    "L": "\u0139",
    "M": "\u039c",
    "N": "\u039d",
    "O": "\xd6",
    "P": "\u0420",
    "Q": "\uff31",
    "R": "\u0156",
    "S": "\u0160",
    "T": "\u0162",
    "U": "\u016e",
    "V": "\u1e7e",
    "W": "\u0174",
    "X": "\u03a7",
    "Y": "\u1ef2",
    "Z": "\u017b",
}


# Classes


class HTMLTextExtractor(HTMLParser):
    """
    Takes HTML and provides cleaned and stripped text.
    """

    def __init__(self) -> None:
        super().__init__()
        self.result: list[str] = []

    @override
    def handle_data(self, d: str) -> None:
        self.result.append(d)

    def get_text(self) -> str:
        return "".join(self.result)


# Functions


def strip_html(to_strip: str) -> str:
    """
    Takes HTML and returns cleaned and stripped text.
    """
    s = HTMLTextExtractor()
    s.feed(to_strip)
    return s.get_text()


def munge(text: str, count: int = 0) -> str:
    """
    Replaces characters in a string with visually similar characters to avoid pinging users in IRC.
    Count sets how many characters are replaced, defaulting to all characters.
    """
    reps = 0
    for n, c in enumerate(text):
        rep = REPLACEMENTS.get(c)
        if rep:
            text = text[:n] + rep + text[n + 1 :]
            reps += 1
            if reps == count:
                break

    return text


def ireplace(
    text: AnyStr, old: AnyStr, new: AnyStr, count: int | None = None
) -> AnyStr:
    """
    A case-insensitive replace() clone. Return a copy of text with all occurrences of substring
    old replaced by new. If the optional argument count is given, only the first count
    occurrences are replaced.
    """
    pattern = re.compile(re.escape(old), re.IGNORECASE)

    if count:
        return pattern.sub(new, text, count=count)

    return pattern.sub(new, text)


def multi_replace(text: str, word_dic: Mapping[str, str]) -> str:
    """
    Takes a string and replace words that match a key in a dictionary with the associated value,
    then returns the changed text
    """
    rc = re.compile("|".join(map(re.escape, word_dic)))

    def translate(match: re.Match[str]) -> str:
        return word_dic[match.group(0)]

    return rc.sub(translate, text)


# compatibility
multiword_replace = multi_replace


def truncate_words(content: str, length: int = 10, suffix: str = "...") -> str:
    """
    Truncates a string after a certain number of words.
    """
    split = content.split()
    if len(split) <= length:
        return " ".join(split[:length])

    return " ".join(split[:length]) + suffix


def truncate(
    content: str, length: int = 100, suffix: str = "...", sep: str = " "
) -> str:
    """
    Truncates a string after a certain number of characters.
    Function always tries to truncate on a word boundary.
    """
    if len(content) <= length:
        return content

    return content[:length].rsplit(sep, 1)[0] + suffix


# compatibility
truncate_str = truncate
strip_colors = strip_irc


def chunk_str(content: str, length: int = 420) -> list[str]:
    """
    Chunks a string into smaller strings of given length. Returns chunks.
    """

    def chunk(c: str, l: int) -> Generator[str]:
        while c:
            out = f"{c} "[:l].rsplit(" ", 1)[0]
            c = c[len(out) :].strip()
            yield out

    return list(chunk(content, length))


def pluralize(num: float = 0, text: str = "") -> str:  # pragma: no cover
    """
    Takes a number and a string, and pluralizes that string using the number and combines the results.
    """
    warnings.warn(
        "formatting.pluralize() is deprecated, please use one of the other formatting.pluralize_*() functions",
        DeprecationWarning,
    )
    return pluralize_suffix(num, text)


def pluralise(num: float = 0, text: str = "") -> str:  # pragma: no cover
    """
    Takes a number and a string, and pluralizes that string using the number and combines the results.
    """
    warnings.warn(
        "formatting.pluralise() is deprecated, please use one of the other formatting.pluralise_*() functions",
        DeprecationWarning,
    )
    return pluralise_suffix(num, text)


def pluralize_suffix(num: float = 0, text: str = "", suffix: str = "s") -> str:
    """
    Takes a number and a string, and pluralizes that string using the number and combines the results.
    """
    return pluralize_select(num, text, text + suffix)


pluralise_suffix = pluralize_suffix


def pluralize_select(count: float, single: str, plural: str) -> str:
    return f"{count:,} {single if count == 1 else plural}"


pluralise_select = pluralize_select


def pluralize_auto(count: float, thing: str) -> str:
    if thing.endswith("us"):
        return pluralize_select(count, thing, f"{thing[:-2]}i")

    if thing.endswith("is"):
        return pluralize_select(count, thing, f"{thing[:-2]}es")

    if thing.endswith(("s", "ss", "sh", "ch", "x", "z")):
        return pluralize_suffix(count, thing, "es")

    if thing.endswith(("f", "fe")):
        return pluralize_select(count, thing, f"{thing.rsplit('f', 1)[0]}ves")

    if thing.endswith("y") and thing[-2:-1].lower() not in "aeiou":
        return pluralize_select(count, thing, f"{thing[:-1]}ies")

    if thing.endswith("y") and thing[-2:-1].lower() in "aeiou":
        return pluralize_suffix(count, thing)

    if thing.endswith("o"):
        return pluralize_suffix(count, thing, "es")

    if thing.endswith("on"):
        return pluralize_select(count, thing, f"{thing[:-2]}a")

    return pluralize_suffix(count, thing)


pluralise_auto = pluralize_auto


class _FormatMapMapping(Protocol):
    def __getitem__(self, key: str, /) -> Any: ...


def dict_format(args: _FormatMapMapping, formats: Iterable[str]) -> str | None:
    matches: dict[str, int] = {}
    for f in formats:
        try:
            # Check if values can be mapped
            m = f.format_map(args)
            # Insert match and number of matched values (max matched values if already in dict)
            matches[m] = max(
                [matches.get(m, 0), len(re.findall(r"({.*?\})", f))]
            )
        except KeyError:
            continue

    # Return most complete match, ranked by values matched and then my match length or None
    if not matches:
        return None

    return max(matches.items(), key=lambda x: (x[1], len(x[0])))[0]


# DJANGO LICENCE

split_re = re.compile(
    r"""((?:[^\s'"]*(?:(?:"(?:[^"\\]|\\.)*" | '(?:["""
    r"""^'\\]|\\.)*')[^\s'"]*)+) | \S+)""",
    re.VERBOSE,
)


def smart_split(text: str) -> Generator[str]:
    r"""
    Generator that splits a string by spaces, leaving quoted phrases together.
    Supports both single and double quotes, and supports escaping quotes with
    backslashes. In the output, strings will keep their initial and trailing
    quote marks and escaped quotes will remain escaped (the results can then
    be further processed with unescape_string_literal()).

    >>> list(smart_split(r'This is "a person\'s" test.'))
    ['This', 'is', '"a person\\\'s"', 'test.']
    >>> list(smart_split(r"Another 'person\'s' test."))
    ['Another', "'person\\'s'", 'test.']
    >>> list(smart_split(r'A "\"funky\" style" test.'))
    ['A', '"\\"funky\\" style"', 'test.']
    """
    for bit in split_re.finditer(text):
        yield bit.group(0)


def get_text_list(list_: Sequence[str], last_word: str = "or") -> str:
    """
    >>> get_text_list(["a", "b", "c", "d"])
    'a, b, c or d'
    >>> get_text_list(["a", "b", "c"], "and")
    'a, b and c'
    >>> get_text_list(["a", "b"], "and")
    'a and b'
    >>> get_text_list(["a"])
    'a'
    >>> get_text_list([])
    ''
    """
    if not list_:
        return ""

    if len(list_) == 1:
        return list_[0]

    return f"{', '.join([*list_][:-1])} {last_word} {list_[-1]}"


# The parts of some text which would be formatted as Markdown, see
# https://github.github.com/gfm/#inlines
MARKDOWN_SPECIAL_RE: Final = re.compile(
    r"""
    # A backslash would be part of the link, so these are handled separately
    # https://github.github.com/gfm/#autolinks-extension-
    (?P<url>
        <https?://[^\s<>]+>
        |
        (?:https?://|(?<![^\s*_~(])www\.)
        [^\W_][^\s<]*
    )
    # This would be part of the link without a space before it
    (?P<after_url><?)
    | [\\`*\[<|~]
    # Underscores inside of a word, like foo_bar, aren't formatted
    | (?<!\w)_++
    | _++(?![^\W_])
    # HTML entities
    | &(?=\#?\w{1,40};)
    """,
    re.VERBOSE,
)


def escape_markdown_cell(text: str) -> str:
    """
    Escape text so that it's shown unchanged in a cell of a Markdown table

    >>> escape_markdown_cell("a|b *c* foo_bar")
    'a\\\\|b \\\\*c\\\\* foo_bar'

    Newlines would end the row, so they're replaced with a space

    >>> escape_markdown_cell("foo\\nbar")
    'foo bar'

    :param text: The text to escape
    :return: The escaped text, on a single line
    """

    def _escape(match: re.Match[str]) -> str:
        if url := match["url"]:
            after = r" \<" if match["after_url"] else ""
            return url.replace("|", "\\|") + after

        return "".join(f"\\{char}" for char in match[0])

    lines = re.split(r"[\r\n]+", text.strip("\r\n"))
    text = " ".join(line.strip(" \t") for line in lines)
    return MARKDOWN_SPECIAL_RE.sub(_escape, text)


def gen_markdown_table(
    headers: Sequence[str], rows: Sequence[Sequence[str]]
) -> str:
    """
    Generates a Markdown formatted table from the data

    The headers and cells are escaped, so they should be plain text
    """
    rows = [
        [escape_markdown_cell(cell) for cell in row] for row in (headers, *rows)
    ]
    rotated = zip(*reversed(rows))

    sizes = tuple(max(*map(len, l), 3) for l in rotated)
    rows.insert(1, ["-" * size for size in sizes])
    lines = [
        f"| {' | '.join((cell.ljust(sizes[i]) for i, cell in enumerate(row)))} |"
        for row in rows
    ]
    return "\n".join(lines)
