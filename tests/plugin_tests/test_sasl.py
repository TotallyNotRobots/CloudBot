from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import pytest

from cloudbot.event import CapEvent, Event
from cloudbot.hook import CapAckFuncHook, CapAvailableFuncHook
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import OnCapAckHook, OnCapAvailableHook
from plugins.core import sasl
from tests.util.mock_conn import MockClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


def test_sasl_available_enabled(mock_bot: MockBot) -> None:
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAvailableHook(
            Plugin("", "", "", MockModule()),
            CapAvailableFuncHook(sasl.sasl_available),
        ),
        base_event=Event(conn=MockClient(bot=mock_bot), bot=mock_bot),
    )
    event.conn.config = {"sasl": {"enabled": True}}
    assert sasl.sasl_available(event.conn) is True


def test_sasl_available_disabled(mock_bot: MockBot) -> None:
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAvailableHook(
            Plugin("", "", "", MockModule()),
            CapAvailableFuncHook(sasl.sasl_available),
        ),
        base_event=Event(conn=MockClient(bot=mock_bot), bot=mock_bot),
    )
    event.conn.config = {"sasl": {"enabled": False}}
    assert sasl.sasl_available(event.conn) is False


def test_sasl_available_no_config(mock_bot: MockBot) -> None:
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAvailableHook(
            Plugin("", "", "", MockModule()),
            CapAvailableFuncHook(sasl.sasl_available),
        ),
        base_event=Event(conn=MockClient(bot=mock_bot), bot=mock_bot),
    )
    event.conn.config = {}
    assert sasl.sasl_available(event.conn) is False


@pytest.mark.asyncio
async def test_sasl_ack_plain(mock_bot: MockBot) -> None:
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAckHook(
            Plugin("", "", "", MockModule()), CapAckFuncHook(sasl.sasl_ack)
        ),
        base_event=Event(conn=MockClient(bot=mock_bot), bot=mock_bot),
    )
    event.conn.memory = {}
    event.conn.config = {
        "sasl": {
            "enabled": True,
            "mechanism": "PLAIN",
            "user": "test_user",
            "pass": "test_pass",
        }
    }

    auth_string = "dGVzdF91c2VyAHRlc3RfdXNlcgB0ZXN0X3Bhc3M="

    def cmd_handler(command, *args):
        if command == "AUTHENTICATE" and args == ("PLAIN",):
            asyncio.ensure_future(sasl.auth("AUTHENTICATE", event.conn, ["+"]))
        elif command == "AUTHENTICATE" and args == (auth_string,):
            asyncio.ensure_future(sasl.sasl_numerics("903", event.conn))
        else:  # pragma: no cover
            raise ValueError(f"Unexpected command {command} with args {args}")

    event.conn.cmd = MagicMock(side_effect=cmd_handler)
    await sasl.sasl_ack(event.conn)
    assert event.conn.cmd.mock_calls == [
        call("AUTHENTICATE", "PLAIN"),
        call("AUTHENTICATE", auth_string),
    ]
