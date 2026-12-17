from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from irclib.parser import ParamList

from cloudbot import hook
from cloudbot.event import Event
from plugins.core import cap
from tests.util.mock_irc_client import MockIrcClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util import PatchImportModule
    from tests.util.mock_bot import MockBot


@pytest.mark.asyncio
async def test_cap_req(
    patch_import_module: PatchImportModule, mock_bot: MockBot
) -> None:
    conn = MockIrcClient(bot=mock_bot)
    caps = [
        "some-cap",
        "another-cap",
        "a.vendor/cap",
        "a-cap=with-value",
        "a.vendor/cap=with-value",
    ]
    cap_names = [s.split("=")[0] for s in caps]

    params = ParamList.parse(f"* LS :{' '.join(caps)}")
    event = Event(
        irc_paramlist=params, bot=mock_bot, conn=conn, hook=MagicMock()
    )
    manager = mock_bot.plugin_manager

    called = False

    def func() -> bool:
        nonlocal called
        called = True
        return True

    for c in cap_names:
        func = hook.on_cap_available(c)(func)

    patch_import_module.return_value = MockModule(func=func)
    await manager.load_plugin(mock_bot.plugin_dir / "test.py")

    cap.send_cap_ls(event.conn)
    assert conn.mock_calls == [("send", ("CAP LS 302", True), {})]

    conn.reset_mock()

    calls = []

    nak_caps = ["a.vendor/cap"]

    def cmd(cmd, subcmd, *args) -> None:
        calls.append((cmd, subcmd) + args)
        nak = any(arg in nak_caps for arg in args)
        p = ParamList.parse(f"* {'NAK' if nak else 'ACK'} :{' '.join(args)}")
        cmd_event = Event(
            irc_paramlist=p, bot=event.bot, conn=event.conn, hook=MagicMock()
        )
        asyncio.ensure_future(cap.on_cap(p, cmd_event), loop=event.loop)

    with patch.object(event.conn, "cmd", new=cmd):
        res = await cap.on_cap(params, event)
        assert called
        assert res is None

    info = cap.CapInfoExt.ensure(conn)
    assert info.server_caps == {c: c not in nak_caps for c in cap_names}

    assert calls == [("CAP", "REQ", c) for c in cap_names]
    assert conn.mock_calls == [("send", ("CAP END", True), {})]
