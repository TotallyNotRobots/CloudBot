from typing import Any
from unittest.mock import MagicMock, call

from plugins import admin_channel


def test_ban_no_char() -> None:
    event = MagicMock(chan="#bar")
    memory: dict[str, Any] = {"server_info": {}}
    event.conn.memory = memory
    admin_channel.ban("foo", event, event.conn)
    assert event.mock_calls == [
        call.notice(
            "Mode character 'b' does not seem to exist on this network."
        )
    ]


def test_ban() -> None:
    event = MagicMock(chan="#bar", nick="test")
    event.conn.memory = {"server_info": {"channel_modes": "b"}}
    admin_channel.ban("foo", event, event.conn)
    assert event.mock_calls == [
        call.notice("Attempting to ban foo in #bar..."),
        call.admin_log("test used ban to set +b on foo in #bar."),
        call.conn.send("MODE #bar +b foo"),
    ]


def test_ban_other_chan() -> None:
    event = MagicMock(chan="#bar", nick="test")
    event.conn.memory = {"server_info": {"channel_modes": "b"}}
    admin_channel.ban("#baz foo", event, event.conn)
    assert event.mock_calls == [
        call.notice("Attempting to ban foo in #baz..."),
        call.admin_log("test used ban to set +b on foo in #baz."),
        call.conn.send("MODE #baz +b foo"),
    ]


def test_lock() -> None:
    event = MagicMock(chan="#bar", nick="test")
    event.conn.memory = {"server_info": {"channel_modes": "i"}}
    admin_channel.lock("", event, event.conn)
    assert event.mock_calls == [
        call.notice("Attempting to lock #bar..."),
        call.admin_log("test used lock to set +i in #bar."),
        call.conn.send("MODE #bar +i"),
    ]


def test_quiet() -> None:
    event = MagicMock(chan="#bar", nick="test")
    event.conn.memory = {
        "server_info": {
            "channel_modes": "b",
            "extbans": "m",
            "extban_prefix": "",
        }
    }
    admin_channel.quiet("foo", event, event.conn)
    assert event.mock_calls == [
        call.notice("Attempting to quiet m:foo in #bar..."),
        call.admin_log("test used quiet to set +b on m:foo in #bar."),
        call.conn.send("MODE #bar +b m:foo"),
    ]
