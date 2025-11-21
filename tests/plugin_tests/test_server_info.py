from __future__ import annotations

from typing import TYPE_CHECKING

from irclib.parser import ParamList

from cloudbot.util.irc import ChannelMode, ModeType, StatusMode
from plugins.core import server_info
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


def test_parse_isupport(mock_bot: MockBot) -> None:
    conn = MockClient(bot=mock_bot)
    server_info.clear_isupport(conn)
    tokens = [
        "PREFIX=(ohv)@%+",
        "CHANMODES=a,b,c,d,e",
        "EXTBAN=$,abcd",
        "Foo=bar",
    ]
    params = ParamList.from_list(["foo"] + list(tokens) + ["blah"])
    server_info.on_isupport(conn, params)
    mode_a = ChannelMode("a", ModeType.A)
    mode_b = ChannelMode("b", ModeType.B)
    mode_c = ChannelMode("c", ModeType.C)
    mode_d = ChannelMode("d", ModeType.D)
    op = StatusMode.make("@", "o", 3)
    hop = StatusMode.make("%", "h", 2)
    voice = StatusMode.make("+", "v", 1)

    assert server_info.get_server_info(conn) == server_info.ServerInfo(
        channel_modes={
            "a": mode_a,
            "b": mode_b,
            "c": mode_c,
            "d": mode_d,
            "h": hop,
            "o": op,
            "v": voice,
        },
        extban_prefix="$",
        extbans="abcd",
        isupport_tokens={
            "CHANMODES": "a,b,c,d,e",
            "EXTBAN": "$,abcd",
            "FOO": "bar",
            "PREFIX": "(ohv)@%+",
        },
        statuses={"%": hop, "+": voice, "@": op, "h": hop, "o": op, "v": voice},
    )
