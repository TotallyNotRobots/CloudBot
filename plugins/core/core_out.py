"""
Core filters for IRC raw lines
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from cloudbot import hook
from cloudbot.hook import Priority
from cloudbot.util import colors

if TYPE_CHECKING:
    from irclib.parser import Message

    from cloudbot.client import Client


def _make_newline_trans_table() -> dict[int, None]:
    charmap: dict[str, None] = dict.fromkeys(NEWLINE_CHARS)
    return str.maketrans(charmap)


NEWLINE_CHARS = "\r\n\0"
BYTES_NEWLINE_CHARS = b"\r\n\0"
NEW_LINE_TRANS_TBL = _make_newline_trans_table()
BYTES_TRANS_TBL = bytes.maketrans(b"", b"")


@hook.irc_out(priority=Priority.HIGHEST)
def strip_newlines(line: str | bytes, conn: Client) -> bytes | str:
    """
    Removes newline characters from a message
    :param line: str
    :param conn: cloudbot.clients.irc.IrcClient
    :return: str
    """
    do_strip = conn.config.strip_newlines
    if do_strip:
        if isinstance(line, bytes):
            return line.translate(BYTES_TRANS_TBL, delete=BYTES_NEWLINE_CHARS)

        return line.translate(NEW_LINE_TRANS_TBL)

    return line


@hook.irc_out(priority=Priority.HIGH)
def truncate_line(line: str | bytes, conn: Client) -> str | bytes:
    line_len: int = conn.config.max_line_length
    if isinstance(line, bytes):
        return line[:line_len] + b"\r\n"

    return f"{line[:line_len]}\r\n"


@hook.irc_out(priority=Priority.LOWEST)
def encode_line(line: str | bytes, conn: Client) -> bytes:
    if not isinstance(line, str):
        return line

    encoding = conn.config.encoding
    errors = conn.config.encoding_errors
    return line.encode(encoding, errors)


@hook.irc_out(priority=Priority.HIGH)
def strip_command_chars(
    parsed_line: Message, conn: Client, line: str | bytes
) -> Message | bytes | str:
    chars: str = conn.config.strip_cmd_chars
    if (
        chars
        and parsed_line
        and parsed_line.command == "PRIVMSG"
        and parsed_line.parameters[-1][0] in chars
    ):
        new_msg = (
            colors.parse("$(red)[!!]$(clear) ") + parsed_line.parameters[-1]
        )
        parsed_line.parameters[-1] = new_msg
        return parsed_line

    return line
