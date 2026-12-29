from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

from cloudbot.config import SaslConfig
from cloudbot.event import CapEvent, Event
from cloudbot.hook import CapAckFuncHook, CapAvailableFuncHook
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import OnCapAckHook, OnCapAvailableHook
from plugins.core import sasl
from tests.util.mock_conn import MockClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


async def test_sasl_available_enabled(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAvailableHook(
            Plugin("", "", "", MockModule()),
            CapAvailableFuncHook(sasl.sasl_available),
        ),
        base_event=Event(conn=conn, bot=mock_bot, hook=MagicMock()),
    )
    conn.config.sasl = SaslConfig(enabled=True)
    assert sasl.sasl_available(event.conn) is True


async def test_sasl_available_disabled(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAvailableHook(
            Plugin("", "", "", MockModule()),
            CapAvailableFuncHook(sasl.sasl_available),
        ),
        base_event=Event(conn=conn, bot=mock_bot, hook=MagicMock()),
    )
    conn.config.sasl = SaslConfig(enabled=False)
    assert sasl.sasl_available(event.conn) is False


async def test_sasl_available_no_config(mock_bot: MockBot) -> None:
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAvailableHook(
            Plugin("", "", "", MockModule()),
            CapAvailableFuncHook(sasl.sasl_available),
        ),
        base_event=Event(
            conn=await mock_bot.build_client(MockClient),
            bot=mock_bot,
            hook=MagicMock(),
        ),
    )
    assert sasl.sasl_available(event.conn) is False


async def test_sasl_ack_plain(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockClient)
    event = CapEvent(
        cap="sasl",
        cap_param=None,
        hook=OnCapAckHook(
            Plugin("", "", "", MockModule()), CapAckFuncHook(sasl.sasl_ack)
        ),
        base_event=Event(conn=conn, bot=mock_bot, hook=MagicMock()),
    )
    conn.memory.clear()
    conn.config.sasl = SaslConfig(
        enabled=True,
        mechanism="PLAIN",
        user="test_user",
        password="test_pass",  # noqa: S106 # Not an actual password
    )

    auth_string = "dGVzdF91c2VyAHRlc3RfdXNlcgB0ZXN0X3Bhc3M="

    def cmd_handler(command: str, *args: str) -> None:
        if command == "AUTHENTICATE" and args == ("PLAIN",):
            asyncio.ensure_future(sasl.auth("AUTHENTICATE", event.conn, ["+"]))
        elif command == "AUTHENTICATE" and args == (auth_string,):
            asyncio.ensure_future(sasl.sasl_numerics("903", event.conn))
        else:  # pragma: no cover
            raise ValueError(f"Unexpected command {command} with args {args}")

    conn.cmd = MagicMock(side_effect=cmd_handler)
    await sasl.sasl_ack(event.conn)
    assert conn.cmd.mock_calls == [
        call("AUTHENTICATE", "PLAIN"),
        call("AUTHENTICATE", auth_string),
    ]
