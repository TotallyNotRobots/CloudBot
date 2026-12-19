"""
cypher.py

Ciphers and deciphers strings.

Created By:
    - Tom <https://github.com/instanceoftom>

Modified By:
    - Fletcher Boyd <https://github.com/thenoodle68>
    - Dabo Ross <https://github.com/daboross>
    - Luke Rogers <https://github.com/lukeroge>

License:
    GPL v3
"""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING

from cloudbot import hook

if TYPE_CHECKING:
    from cloudbot.event import CommandEvent, Event


def encode(password, text: str):
    enc: list[str] = []
    for i, c in enumerate(text):
        key_c = password[i % len(password)]
        enc_c = chr((ord(c) + ord(key_c)) % 256)
        enc.append(enc_c)

    return base64.urlsafe_b64encode("".join(enc).encode()).decode()


def decode(password, encoded, event: Event) -> str | None:
    dec: list[str] = []
    try:
        encoded_bytes = base64.urlsafe_b64decode(encoded.encode()).decode()
    except ValueError:
        event.notice(f"Invalid input '{encoded}'")
        return None

    for i, c in enumerate(encoded_bytes):
        key_c = password[i % len(password)]
        dec_c = chr((256 + ord(c) - ord(key_c)) % 256)
        dec.append(dec_c)

    return "".join(dec)


@hook.command("cypher", "cipher")
def cypher(text: str, event: CommandEvent) -> str | None:
    """<pass> <string> - cyphers <string> with <password>"""
    split = text.split(None, 1)
    if len(split) < 2:
        event.notice_doc()
        return None

    password = split[0]
    plaintext = split[1]
    return encode(password, plaintext)


@hook.command("decypher", "decipher")
def decypher(text: str, event: CommandEvent) -> str | None:
    """<pass> <string> - decyphers <string> with <password>"""
    split = text.split(None, 1)
    if len(split) < 2:
        event.notice_doc()
        return None

    password = split[0]
    encoded = split[1]
    return decode(password, encoded, event)
