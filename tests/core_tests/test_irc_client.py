from __future__ import annotations

import asyncio
from asyncio import CancelledError, Future
from dataclasses import fields
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, call, patch

import anyio
import pytest
from anyio.abc import SocketAttribute

from cloudbot.client import ClientClosedError, ClientConnectError
from cloudbot.clients import irc
from cloudbot.config import ConnConfig, ConnectionConfig
from cloudbot.event import EventType, IncomingEvent
from cloudbot.hook import IrcOutFuncHook, irc_out
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import IrcOutHook
from tests.util.mock_db import with_mock_db
from tests.util.mock_irc_client import MockIrcClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from collections.abc import Callable

    from anyio.abc import SocketStream

    from cloudbot.clients.irc import _IrcProtocol
    from tests.util.mock_bot import CloudBotLogCaptureFixture, MockBot


def make_mock_conn(*, name: str = "testconn") -> MagicMock:
    loop = asyncio.get_running_loop()
    conn = MagicMock()
    conn.name = name
    conn.loop = loop
    conn.describe_server.return_value = "server.name:port"
    conn.auto_reconnect.return_value = asyncio.Future(loop=loop)

    return conn


@with_mock_db()
def test_send_not_connected() -> None:
    mock_bot = MagicMock()
    client = irc.IrcClient(
        mock_bot,
        "irc",
        "foo",
        "bar",
        config=ConnConfig(
            connection=ConnectionConfig(server="server"), name="foo", nick="bar"
        ),
        channels=[],
    )
    mock_bot.reset_mock()

    with pytest.raises(ValueError, match="must be connected"):
        client.send("foobar")

    assert mock_bot.mock_calls == []


@with_mock_db()
async def test_send_closed() -> None:
    mock_bot = MagicMock(loop=asyncio.get_running_loop())
    client = irc.IrcClient(
        mock_bot,
        "irc",
        "foo",
        "bar",
        config=ConnConfig(
            name="foo", nick="bar", connection=ConnectionConfig(server="server")
        ),
        channels=[],
    )
    proto = irc._IrcProtocol(client)
    client._protocol = proto
    proto._connected = False
    proto._connecting = False
    client._send("foobar")
    with pytest.raises(
        ValueError, match="Attempted to send data to a closed connection"
    ):
        await TestLineParsing.wait_tasks()


class TestLineParsing:
    @staticmethod
    async def wait_tasks(*, cancel: bool = False) -> None:
        current = asyncio.current_task()
        tasks = {t for t in asyncio.all_tasks() if t is not current}

        if cancel:
            for task in tasks:
                task.cancel()

        try:
            await asyncio.gather(*tasks)
        except CancelledError:
            if not cancel:
                raise  # pragma: no cover

    @staticmethod
    def _filter_event(event: IncomingEvent) -> dict[str, Any]:
        return {f.name: getattr(event, f.name) for f in fields(event)}

    def make_proto(
        self,
    ) -> tuple[MagicMock, list[dict[str, Any]], _IrcProtocol]:
        conn = make_mock_conn()
        conn.nick = "me"
        out: list[dict[str, Any]] = []

        async def func(e: IncomingEvent) -> None:
            out.append(self._filter_event(e))

        conn.bot.process = func

        proto = irc._IrcProtocol(conn)
        return conn, out, proto

    async def test_data_received(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, out, proto = self.make_proto()
        proto.data_received(
            b":server.host COMMAND this is :a command\r\n:server.host PRIVMSG me :hi\r\n"
        )

        await self.wait_tasks()

        assert out == [
            {
                "conn": conn,
                "bot": conn.bot,
                "irc_tags": None,
                "chan": "server.host",
                "content": None,
                "content_raw": None,
                "host": "",
                "irc_command": "COMMAND",
                "irc_ctcp_text": None,
                "irc_paramlist": ["this", "is", "a command"],
                "irc_prefix": "server.host",
                "irc_raw": ":server.host COMMAND this is :a command",
                "mask": "server.host",
                "nick": "server.host",
                "target": None,
                "type": EventType.other,
                "user": "",
            },
            {
                "conn": conn,
                "bot": conn.bot,
                "irc_tags": None,
                "chan": "server.host",
                "content": "hi",
                "content_raw": "hi",
                "host": "",
                "irc_command": "PRIVMSG",
                "irc_ctcp_text": None,
                "irc_paramlist": ["me", "hi"],
                "irc_prefix": "server.host",
                "irc_raw": ":server.host PRIVMSG me :hi",
                "mask": "server.host",
                "nick": "server.host",
                "target": None,
                "type": EventType.message,
                "user": "",
            },
        ]

        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_broken_line_doesnt_interrupt(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, out, proto = self.make_proto()
        proto.data_received(
            b":server\2.host CMD this is :a command\r\nPRIVMSG\r\n:server.host PRIVMSG me :hi\r\n"
        )

        await self.wait_tasks()

        assert out == [
            {
                "conn": conn,
                "bot": conn.bot,
                "chan": "server\x02.host",
                "content": None,
                "content_raw": None,
                "host": "",
                "irc_command": "CMD",
                "irc_ctcp_text": None,
                "irc_paramlist": ["this", "is", "a command"],
                "irc_prefix": "server\x02.host",
                "irc_raw": ":server\x02.host CMD this is :a command",
                "irc_tags": None,
                "mask": "server\x02.host",
                "nick": "server\x02.host",
                "target": None,
                "type": EventType.other,
                "user": "",
            },
            {
                "conn": conn,
                "bot": conn.bot,
                "chan": "server.host",
                "content": "hi",
                "content_raw": "hi",
                "host": "",
                "irc_command": "PRIVMSG",
                "irc_ctcp_text": None,
                "irc_paramlist": ["me", "hi"],
                "irc_prefix": "server.host",
                "irc_raw": ":server.host PRIVMSG me :hi",
                "irc_tags": None,
                "mask": "server.host",
                "nick": "server.host",
                "target": None,
                "type": EventType.message,
                "user": "",
            },
        ]
        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                40,
                "[testconn] Error occurred while parsing IRC line 'PRIVMSG' from "
                "server.name:port",
            )
        ]
        assert conn.mock_calls == [("describe_server", (), {})]

    async def test_pong(self, caplog_bot: CloudBotLogCaptureFixture) -> None:
        conn, _, proto = self.make_proto()
        proto.data_received(b":server PING hi\r\n")

        conn.send.assert_called_with("PONG hi", log=False)
        await self.wait_tasks(cancel=True)
        assert caplog_bot.record_tuples == []

    async def test_simple_cmd(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line(":server.host COMMAND this is :a command")

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "irc_tags": None,
            "chan": "server.host",
            "content": None,
            "content_raw": None,
            "host": "",
            "irc_command": "COMMAND",
            "irc_ctcp_text": None,
            "irc_paramlist": ["this", "is", "a command"],
            "irc_prefix": "server.host",
            "irc_raw": ":server.host COMMAND this is :a command",
            "mask": "server.host",
            "nick": "server.host",
            "target": None,
            "type": EventType.other,
            "user": "",
        }
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_parse_privmsg(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line(
            ":sender!user@host PRIVMSG #channel :this is a message"
        )

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "irc_tags": None,
            "chan": "#channel",
            "content": "this is a message",
            "content_raw": "this is a message",
            "host": "host",
            "irc_command": "PRIVMSG",
            "irc_ctcp_text": None,
            "irc_paramlist": ["#channel", "this is a message"],
            "irc_prefix": "sender!user@host",
            "irc_raw": ":sender!user@host PRIVMSG #channel :this is a message",
            "mask": "sender!user@host",
            "nick": "sender",
            "target": None,
            "type": EventType.message,
            "user": "user",
        }
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_parse_privmsg_ctcp_action(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line(
            ":sender!user@host PRIVMSG #channel :\1ACTION this is an action\1"
        )

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "irc_tags": None,
            "chan": "#channel",
            "content": "this is an action",
            "content_raw": "\x01ACTION this is an action\x01",
            "host": "host",
            "irc_command": "PRIVMSG",
            "irc_ctcp_text": "ACTION this is an action",
            "irc_paramlist": ["#channel", "\x01ACTION this is an action\x01"],
            "irc_prefix": "sender!user@host",
            "irc_raw": ":sender!user@host PRIVMSG #channel :\x01ACTION this is an "
            "action\x01",
            "mask": "sender!user@host",
            "nick": "sender",
            "target": None,
            "type": EventType.action,
            "user": "user",
        }
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_parse_privmsg_ctcp_version(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line(
            ":sender!user@host PRIVMSG #channel :\1VERSION\1"
        )

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "irc_tags": None,
            "chan": "#channel",
            "content": "\x01VERSION\x01",
            "content_raw": "\x01VERSION\x01",
            "host": "host",
            "irc_command": "PRIVMSG",
            "irc_ctcp_text": "VERSION",
            "irc_paramlist": ["#channel", "\x01VERSION\x01"],
            "irc_prefix": "sender!user@host",
            "irc_raw": ":sender!user@host PRIVMSG #channel :\x01VERSION\x01",
            "mask": "sender!user@host",
            "nick": "sender",
            "target": None,
            "type": EventType.other,
            "user": "user",
        }
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_parse_privmsg_bad_ctcp(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line(
            ":sender!user@host PRIVMSG #channel :\1VERSION\1aa"
        )

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "chan": "#channel",
            "content": "\x01VERSION\x01aa",
            "content_raw": "\x01VERSION\x01aa",
            "host": "host",
            "irc_command": "PRIVMSG",
            "irc_ctcp_text": None,
            "irc_paramlist": ["#channel", "\x01VERSION\x01aa"],
            "irc_prefix": "sender!user@host",
            "irc_raw": ":sender!user@host PRIVMSG #channel :\x01VERSION\x01aa",
            "irc_tags": None,
            "mask": "sender!user@host",
            "nick": "sender",
            "target": None,
            "type": EventType.message,
            "user": "user",
        }
        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                10,
                "[testconn] Invalid CTCP message received, treating it as a mornal message",
            )
        ]
        assert conn.mock_calls == []

    async def test_parse_privmsg_format_reset(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line(
            ":sender!user@host PRIVMSG #channel :\x02some text\x0faa"
        )

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "chan": "#channel",
            "content": "\x02some text\x0faa",
            "content_raw": "\x02some text\x0faa",
            "host": "host",
            "irc_command": "PRIVMSG",
            "irc_ctcp_text": None,
            "irc_paramlist": ["#channel", "\x02some text\x0faa"],
            "irc_prefix": "sender!user@host",
            "irc_raw": ":sender!user@host PRIVMSG #channel :\x02some text\x0faa",
            "irc_tags": None,
            "mask": "sender!user@host",
            "nick": "sender",
            "target": None,
            "type": EventType.message,
            "user": "user",
        }
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_parse_no_prefix(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line("SOMECMD thing")

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "irc_tags": None,
            "chan": None,
            "content": None,
            "content_raw": None,
            "host": None,
            "irc_command": "SOMECMD",
            "irc_ctcp_text": None,
            "irc_paramlist": ["thing"],
            "irc_prefix": None,
            "irc_raw": "SOMECMD thing",
            "mask": None,
            "nick": None,
            "target": None,
            "type": EventType.other,
            "user": None,
        }
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_parse_pm_privmsg(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn, _, proto = self.make_proto()
        event = proto.parse_line(
            ":sender!user@host PRIVMSG me :this is a message"
        )

        assert self._filter_event(event) == {
            "conn": conn,
            "bot": conn.bot,
            "irc_tags": None,
            "chan": "sender",
            "content": "this is a message",
            "content_raw": "this is a message",
            "host": "host",
            "irc_command": "PRIVMSG",
            "irc_ctcp_text": None,
            "irc_paramlist": ["me", "this is a message"],
            "irc_prefix": "sender!user@host",
            "irc_raw": ":sender!user@host PRIVMSG me :this is a message",
            "mask": "sender!user@host",
            "nick": "sender",
            "target": None,
            "type": EventType.message,
            "user": "user",
        }
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []


class TestConnect:
    async def make_client(self) -> tuple[irc.IrcClient, MagicMock]:
        mock_bot = MagicMock(loop=asyncio.get_running_loop(), config={})
        conn_config = ConnConfig(
            name="testconn",
            nick="foo",
            connection=ConnectionConfig(
                server="host.invalid",
                timeout=1,
                bind_addr="127.0.0.1",
                bind_port=0,
            ),
        )
        client = irc.IrcClient(
            mock_bot, "irc", "testconn", "foo", config=conn_config, channels=[]
        )
        client.active = True
        return client, mock_bot

    @with_mock_db()
    async def test_exc(self, caplog_bot: CloudBotLogCaptureFixture) -> None:
        client, mock_bot = await self.make_client()
        runs = 0

        async def connect(timeout: float | None = None):  # noqa: ARG001, ASYNC109
            nonlocal runs
            if runs == 5:
                return

            runs += 1
            raise OSError("foo")

        client.connect = connect
        await client.try_connect()
        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                20,
                "[testconn|permissions] Created permission manager for testconn.",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Error occurred while connecting to host.invalid:6667 (OSError: "
                "foo)",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Error occurred while connecting to host.invalid:6667 (OSError: "
                "foo)",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Error occurred while connecting to host.invalid:6667 (OSError: "
                "foo)",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Error occurred while connecting to host.invalid:6667 (OSError: "
                "foo)",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Error occurred while connecting to host.invalid:6667 (OSError: "
                "foo)",
            ),
        ]
        assert mock_bot.mock_calls == []

    @with_mock_db()
    async def test_timeout_exc(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        client, mock_bot = await self.make_client()
        runs = 0

        async def connect(timeout: float | None = None):  # noqa: ARG001, ASYNC109
            nonlocal runs
            if runs == 5:
                return

            runs += 1
            raise TimeoutError("foo")

        client.connect = connect
        await client.try_connect()
        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                20,
                "[testconn|permissions] Created permission manager for testconn.",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Timeout occurred while connecting to host.invalid:6667",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Timeout occurred while connecting to host.invalid:6667",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Timeout occurred while connecting to host.invalid:6667",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Timeout occurred while connecting to host.invalid:6667",
            ),
            (
                "cloudbot",
                40,
                "[testconn] Timeout occurred while connecting to host.invalid:6667",
            ),
        ]
        assert mock_bot.mock_calls == []

    @with_mock_db()
    async def test_other_exc(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        client, mock_bot = await self.make_client()

        client.connect = AsyncMock()
        client.connect.side_effect = Exception("foo")

        with pytest.raises(ClientConnectError):
            await client.try_connect()

        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                20,
                "[testconn|permissions] Created permission manager for testconn.",
            )
        ]
        assert mock_bot.mock_calls == []

    @with_mock_db()
    async def test_one_connect(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        client, mock_bot = await self.make_client()

        async def _connect(timeout: float | None = 5) -> None:  # noqa: ASYNC109 # TODO: Replace timeout logic with asyncio.timeout
            if timeout is not None:
                await asyncio.sleep(timeout)

        client._connect = _connect
        with pytest.raises(
            ValueError,
            match="Attempted to connect while another connect attempt is happening",
        ):
            await asyncio.gather(client.connect(2), client.connect(0))

        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                20,
                "[testconn|permissions] Created permission manager for testconn.",
            )
        ]
        assert mock_bot.mock_calls == []

    @with_mock_db()
    async def test_create_socket(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        client, mock_bot = await self.make_client()
        mock_bot.loop.create_connection = mock = MagicMock()
        fut: Future[tuple[asyncio.Transport, irc._IrcProtocol]] = (
            asyncio.Future(loop=client.loop)
        )
        fut.set_result(
            (MagicMock(spec=asyncio.Transport), irc._IrcProtocol(client))
        )
        mock.return_value = fut

        await client.connect()

        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                20,
                "[testconn|permissions] Created permission manager for testconn.",
            ),
            ("cloudbot", 20, "[testconn] Connecting"),
        ]
        assert mock_bot.mock_calls == [
            ("plugin_manager.connect_hooks.__iter__", (), {})
        ]


class TestProtocol:
    async def test_connection_made(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn = make_mock_conn()
        proto = irc._IrcProtocol(conn)
        transport = MagicMock()
        proto.connection_made(transport)

        assert proto._connected is True
        assert proto._connecting is False
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == []

    async def test_connection_lost(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn = make_mock_conn()
        proto = irc._IrcProtocol(conn)
        proto._connected = True
        proto._connecting = True
        proto.connection_lost(None)

        assert proto._connected is False
        assert proto._connecting is True
        assert caplog_bot.record_tuples == []
        assert conn.mock_calls == [call.auto_reconnect()]


class TestSend:
    async def test_send_sieve_error(
        self, caplog_bot: CloudBotLogCaptureFixture
    ) -> None:
        conn = make_mock_conn()
        proto = irc._IrcProtocol(conn)
        proto.connection_made(MagicMock())
        sieve = object()
        conn.bot.plugin_manager.out_sieves = [sieve]
        conn.bot.plugin_manager.internal_launch = launch = MagicMock()
        fut = proto.loop.create_future()
        fut.set_result((False, None))
        launch.return_value = fut

        await proto.send("PRIVMSG #foo bar")
        assert len(launch.mock_calls) == 1
        assert launch.mock_calls[0][1][0] is sieve

        assert caplog_bot.record_tuples == [
            (
                "cloudbot",
                30,
                "Error occurred in outgoing sieve, falling back to old behavior",
            ),
            ("cloudbot", 10, "Line was: PRIVMSG #foo bar"),
            ("cloudbot", 10, "[testconn|out] >> b'PRIVMSG #foo bar\\r\\n'"),
        ]

    async def test_empty_string_sieve_return_aborts_send(
        self, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        proto = irc._IrcProtocol(conn)
        transport = MagicMock()
        proto.connection_made(transport)

        @irc_out()
        def out() -> str:
            return ""

        sieve = IrcOutFuncHook.get_hook(out, raise_on_missing=True)
        mock_bot.plugin_manager.out_sieves = [
            IrcOutHook(Plugin("", "", "", MockModule()), sieve)
        ]

        await proto.send("PRIVMSG #foo bar")
        assert transport.mock_calls == []

    async def test_none_sieve_return_aborts_send(
        self, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        proto = irc._IrcProtocol(conn)
        transport = MagicMock()
        proto.connection_made(transport)

        @irc_out()
        def out() -> None:
            return None

        sieve = IrcOutFuncHook.get_hook(out, raise_on_missing=True)
        mock_bot.plugin_manager.out_sieves = [
            IrcOutHook(Plugin("", "", "", MockModule()), sieve)
        ]

        await proto.send("PRIVMSG #foo bar")
        assert transport.mock_calls == []

    async def test_sieve_returns_non_utf8(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockIrcClient)
        proto = irc._IrcProtocol(conn)
        transport = MagicMock()
        proto.connection_made(transport)

        @irc_out()
        def out(line: str | bytes) -> bytes:
            if isinstance(line, str):
                return line.encode("latin-1")

            return line

        @irc_out()
        def second_out(line: str | bytes) -> bytes:
            assert isinstance(line, bytes)
            return line + b"\r\n"

        @irc_out()
        def third_out(irc_raw: str) -> str:
            assert isinstance(irc_raw, str)
            assert irc_raw == "PRIVMSG #foo bar\r\n"
            return irc_raw

        sieve = IrcOutFuncHook.get_hook(out, raise_on_missing=True)
        second_sieve = IrcOutFuncHook.get_hook(
            second_out, raise_on_missing=True
        )
        third_sieve = IrcOutFuncHook.get_hook(third_out, raise_on_missing=True)

        plugin = Plugin("", "", "", MockModule())

        mock_bot.plugin_manager.out_sieves = [
            IrcOutHook(plugin, s) for s in [sieve, second_sieve, third_sieve]
        ]

        await proto.send("PRIVMSG #foo bar\u2022")
        assert transport.mock_calls == [
            call.write(b"PRIVMSG #foo bar\xe2\x80\xa2\r\n")
        ]


class TestDisconnect:
    """Test disconnecting using a real socket"""

    @staticmethod
    async def make_client(mock_bot: MockBot, port: int = 6667) -> irc.IrcClient:
        await mock_bot.create_core_tables()
        client = await mock_bot.build_client(
            irc.IrcClient,
            "irc",
            name="foo",
            nick="bar",
            config=ConnConfig(
                name="foo",
                nick="bar",
                connection=ConnectionConfig(server="127.0.0.1", port=port),
            ),
            channels=[],
        )
        mock_bot.add_connection("foo", client)
        return client

    async def test_wait_for_disconnect(self, mock_bot: MockBot) -> None:
        async def handler(stream: SocketStream) -> None:
            # Close the connection once the client sends QUIT
            async with stream:
                await stream.receive()

        async with (
            await anyio.create_tcp_listener(local_host="127.0.0.1") as listener,
            anyio.create_task_group() as tg,
        ):
            tg.start_soon(listener.serve, handler)
            client = await self.make_client(
                mock_bot,
                listener.extra(SocketAttribute.local_port),  # noqa: S610 # Not a Django queryset
            )
            with anyio.fail_after(5):
                # Not connected, so there's nothing to wait for
                await client.wait_for_disconnect()

                # Run twice to check that each connection is waited for separately
                for _ in range(2):
                    await client.connect()
                    assert client.connected
                    client.quit("bye")
                    await client.wait_for_disconnect()
                    assert not client.connected

            tg.cancel_scope.cancel()

    async def test_replaced_connection_lost(self, mock_bot: MockBot) -> None:
        """Losing an old connection doesn't affect the one that replaced it"""
        client = await self.make_client(mock_bot)
        old_proto = irc._IrcProtocol(client)
        new_proto = irc._IrcProtocol(client)
        new_proto.connection_made(MagicMock(spec=asyncio.Transport))
        client._protocol = new_proto
        done = anyio.Event()

        async def waiter() -> None:
            await client.wait_for_disconnect()
            done.set()

        with anyio.fail_after(5):
            async with anyio.create_task_group() as tg:
                tg.start_soon(waiter)
                await anyio.wait_all_tasks_blocked()
                old_proto.connection_lost(None)
                await anyio.wait_all_tasks_blocked()
                assert not done.is_set()

                new_proto.connection_lost(None)
                await done.wait()

    async def test_ready_resets_on_reconnect(self, mock_bot: MockBot) -> None:
        client = await self.make_client(mock_bot)
        protocols: list[irc._IrcProtocol] = []
        results: list[bool] = []

        async def create_connection(
            factory: Callable[[], irc._IrcProtocol], **_kwargs: object
        ) -> tuple[asyncio.Transport, irc._IrcProtocol]:
            transport = MagicMock(spec=asyncio.Transport)
            proto = factory()
            proto.connection_made(transport)
            protocols.append(proto)
            return transport, proto

        async def waiter() -> None:
            results.append(await client.wait_until_ready())

        with (
            patch.object(mock_bot.loop, "create_connection", create_connection),
            patch.object(client, "auto_reconnect", new_callable=AsyncMock),
            anyio.fail_after(5),
        ):
            # Never connected
            assert not client.ready
            assert await client.wait_until_ready() is False

            await client.connect()
            old = client.readiness
            async with anyio.create_task_group() as tg:
                tg.start_soon(waiter)
                await anyio.wait_all_tasks_blocked()
                assert results == []
                # Lost before it was ready
                protocols[0].connection_lost(None)

            assert results == [False]

            await client.connect()
            # Something still running for the old connection
            old.mark_ready()
            assert not client.ready

            client.readiness.mark_ready()
            assert client.ready
            # Not affected by the old connection
            protocols[0].connection_lost(None)
            assert client.ready
            assert await client.wait_until_ready() is True

            # No longer ready as soon as it's lost, without waiting for a reconnect
            protocols[1].connection_lost(None)
            assert not client.ready

    async def test_close_while_waiting(self, mock_bot: MockBot) -> None:
        client = await self.make_client(mock_bot)
        proto = irc._IrcProtocol(client)
        client.readiness = proto.readiness
        results: list[bool] = []

        async def waiter() -> None:
            results.append(await client.wait_until_ready())

        with anyio.fail_after(5):
            async with anyio.create_task_group() as tg:
                tg.start_soon(waiter)
                await anyio.wait_all_tasks_blocked()
                proto.close()

        assert results == [False]

    async def test_remove_while_connecting(self, mock_bot: MockBot) -> None:
        client = await self.make_client(mock_bot)
        connecting = anyio.Event()
        finish = anyio.Event()
        transport = MagicMock(spec=asyncio.Transport)

        async def create_connection(
            factory: Callable[[], asyncio.Protocol], **_kwargs: object
        ) -> tuple[asyncio.Transport, asyncio.Protocol]:
            connecting.set()
            await finish.wait()
            proto = factory()
            proto.connection_made(transport)
            return transport, proto

        with (
            patch.object(mock_bot.loop, "create_connection", create_connection),
            patch.object(
                mock_bot.plugin_manager, "connect_hooks", [MagicMock()]
            ),
            patch.object(
                mock_bot.plugin_manager, "launch", new_callable=AsyncMock
            ) as launch,
        ):
            client.active = True
            with anyio.fail_after(5):
                async with anyio.create_task_group() as tg:
                    tg.start_soon(client.try_connect)
                    await connecting.wait()
                    assert await mock_bot.remove_connection("foo")
                    finish.set()

        assert launch.mock_calls == []
        transport.close.assert_called_once_with()
        assert not client.connected
        assert not client.active
        assert "foo" not in mock_bot.connections

    async def test_connect_after_closed(self, mock_bot: MockBot) -> None:
        client = await self.make_client(mock_bot)
        client.mark_closed()
        with pytest.raises(ClientClosedError):
            await client.connect()

        assert not client.active
