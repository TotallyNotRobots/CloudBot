from __future__ import annotations

import asyncio
import logging
import random
import re
import socket
import ssl
import traceback
from asyncio import AbstractEventLoop
from contextlib import suppress
from functools import partial
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import anyio
from irclib.parser import Message
from typing_extensions import override

from cloudbot.client import (
    Client,
    ClientClosedError,
    ClientConnectError,
    Readiness,
    client,
)
from cloudbot.event import Event, EventType, IncomingEvent, IrcOutEvent
from cloudbot.util import colors

if TYPE_CHECKING:
    from collections.abc import Mapping

    from cloudbot.bot import AbstractBot
    from cloudbot.config import ConfigChannelList, ConnConfig, ConnectionConfig

logger: logging.Logger = logging.getLogger("cloudbot")

irc_nick_re: re.Pattern[str] = re.compile(r"[A-Za-z0-9^{}\[\]\-`_|\\]+")

irc_bad_chars: str = "".join(
    c
    for c in (chr(x) for x in chain(range(32), range(127, 160)))
    if c not in colors.IRC_FORMATTING_DICT.values() and c != "\1"
)

irc_clean_re: re.Pattern[str] = re.compile(f"[{re.escape(irc_bad_chars)}]")


def irc_clean(dirty: str) -> str:
    return irc_clean_re.sub("", dirty)


irc_command_to_event_type = {
    "PRIVMSG": EventType.message,
    "JOIN": EventType.join,
    "PART": EventType.part,
    "KICK": EventType.kick,
    "NOTICE": EventType.notice,
}

content_params = {
    "PRIVMSG": 1,
    "NOTICE": 1,
    "PART": 1,
    "KICK": 2,
    "TOPIC": 1,
    "NICK": 0,
    "QUIT": 0,
}

chan_params = {
    "PRIVMSG": 0,
    "NOTICE": 0,
    "JOIN": 0,
    "PART": 0,
    "TOPIC": 0,
    "MODE": 0,
    "KICK": 0,
    "INVITE": 1,
    "353": 2,
    "366": 1,
    "324": 1,
    "329": 1,
    "332": 1,
    "333": 1,
    # WHOIS
    "310": 1,
    "311": 1,
    "312": 1,
    "318": 1,
}

target_params = {"KICK": 1, "INVITE": 0, "MODE": 0}


def decode(bytestring: bytes) -> str:
    """
    Tries to decode a bytestring using multiple encoding formats

    >>> decode(bytes([0x80, 0xBF, 0x81]) + "\u200b".encode())
    '\u200b'
    """
    for codec in ("utf-8", "shift_jis", "cp1252"):
        try:
            return bytestring.decode(codec)
        except UnicodeDecodeError:
            continue

    return bytestring.decode("utf-8", errors="ignore")


def _get_param(msg: Message, index_map: Mapping[str, int]) -> str | None:
    if msg.command in index_map:
        idx = index_map[msg.command]
        if idx < len(msg.parameters):
            return msg.parameters[idx]

    return None


@client("irc")
class IrcClient(Client):
    """
    An implementation of Client for IRC.
    """

    def __init__(
        self,
        bot: AbstractBot,
        _type: str,
        name: str,
        nick: str,
        *,
        channels: ConfigChannelList | None = None,
        config: ConnConfig,
    ) -> None:
        """ """
        super().__init__(
            bot, _type, name, nick, channels=channels, config=config
        )

        self.target_nick: str = nick
        conn_config: ConnectionConfig = config.connection
        self.use_ssl: bool = conn_config.ssl
        self._ignore_cert_errors: bool = conn_config.ignore_cert
        self._timeout: int = conn_config.timeout
        self.server: str = conn_config.server
        self.port: int = conn_config.port

        local_bind = (conn_config.bind_addr, conn_config.bind_port)

        self.local_bind: Literal[False] | tuple[str, str | int]
        if not (local_bind[0] or local_bind[1]):
            self.local_bind = False
        else:
            self.local_bind = local_bind

        # create SSL context
        self.ssl_context: ssl.SSLContext | None = self.make_ssl_context(
            conn_config
        )

        # transport and protocol
        self._transport: asyncio.Transport | None = None
        self._protocol: _IrcProtocol | None = None

        self._connecting = False

        self._channel_keys: dict[str, str | None] = {}

    def set_channel_key(
        self, channel: str, key: str | None, *, override: bool = True
    ) -> None:
        if override or channel not in self._channel_keys:
            self._channel_keys[channel] = key

    def clear_channel_keys(self) -> None:
        self._channel_keys.clear()

    def clear_channel_key(self, channel: str) -> bool:
        if channel in self._channel_keys:
            del self._channel_keys[channel]
            return True

        return False

    def get_channel_key(
        self, channel: str, default: str | None = None, *, set_key: bool = True
    ) -> str | None:
        if channel in self._channel_keys:
            key = self._channel_keys[channel]
            if key is not None:
                return key

        if set_key:
            self._channel_keys[channel] = default

        return default

    def make_ssl_context(
        self, conn_config: ConnectionConfig
    ) -> ssl.SSLContext | None:
        if self.use_ssl:
            ssl_context = ssl.create_default_context()
            client_cert = conn_config.client_cert
            if client_cert:
                path = Path(client_cert)
                if path.exists():
                    ssl_context.load_cert_chain(str(path.resolve()))
                else:
                    logger.warning("[%s] Unable to load client cert", self.name)

            if self._ignore_cert_errors:
                ssl_context.check_hostname = False
                ssl_context.verify_mode = ssl.CERT_NONE
            else:
                ssl_context.verify_mode = ssl.CERT_REQUIRED
        else:
            ssl_context = None

        return ssl_context

    @override
    def describe_server(self) -> str:
        if self.use_ssl:
            return f"+{self.server}:{self.port}"

        return f"{self.server}:{self.port}"

    @override
    async def auto_reconnect(self) -> None:
        """
        This method should be called by code that attempts to automatically reconnect to a server

        This differs from self.try_connect() as it checks whether or not it should automatically reconnect
        before doing so. This is useful for instances where the socket has been closed, an EOF received,
        or a ping timeout occurred.
        """
        if not self._active:
            return

        await self.try_connect()

    @override
    async def try_connect(self) -> None:
        while self.active and not self.connected:
            try:
                await self.connect(self._timeout)
            except ClientClosedError:
                return
            except TimeoutError:
                logger.error(
                    "[%s] Timeout occurred while connecting to %s",
                    self.name,
                    self.describe_server(),
                )
            except (OSError, socket.gaierror, ssl.SSLError):
                logger.error(
                    "[%s] Error occurred while connecting to %s (%s)",
                    self.name,
                    self.describe_server(),
                    traceback.format_exc().splitlines()[-1],
                )
            except Exception as e:
                raise ClientConnectError(
                    self.name, self.describe_server()
                ) from e
            else:
                break

            sleep_time = random.randrange(self._timeout)
            canceller = asyncio.shield(self.cancelled_future)
            with suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(canceller, timeout=sleep_time)

    @override
    async def connect(self, timeout: float | None = None) -> None:
        """
        Connects to the IRC server, or reconnects if already connected.
        """
        if self.closed:
            raise ClientClosedError(self.name)

        if self._connecting:
            raise ValueError(
                "Attempted to connect while another connect attempt is happening"
            )

        self._connecting = True
        try:
            return await self._connect(timeout)
        finally:
            self._connecting = False

    async def _connect(self, timeout: float | None = None) -> None:  # noqa: ASYNC109 # TODO: Replace timeout logic with asyncio.timeout
        # connect to the clients server
        if self.connected:
            logger.info("[%s] Reconnecting", self.name)
            self.quit("Reconnecting...")
        else:
            logger.info("[%s] Connecting", self.name)

        self._active = True

        coro = self.loop.create_connection(
            partial(_IrcProtocol, self),
            host=self.server,
            port=self.port,
            ssl=self.ssl_context,
            local_addr=(
                (self.local_bind[0], int(self.local_bind[1]))
                if self.local_bind
                else None
            ),
        )

        if timeout is not None:
            coro = asyncio.wait_for(coro, timeout)

        transport, protocol = await coro
        if self.closed:
            # The client was closed while we were connecting
            protocol.close()
            raise ClientClosedError(self.name)

        self._transport = transport
        self._protocol = protocol
        self.readiness = protocol.readiness

        tasks = [
            self.bot.plugin_manager.launch(
                hook, Event(bot=self.bot, conn=self, hook=hook)
            )
            for hook in self.bot.plugin_manager.connect_hooks
            if not hook.clients or self.type in hook.clients
        ]
        # TODO stop connecting if a connect hook fails?
        await asyncio.gather(*tasks)

    @override
    async def wait_for_disconnect(self) -> None:
        if self._protocol and self._protocol.connected:
            await self._protocol.disconnected.wait()

    @override
    def quit(
        self, reason: str | None = None, set_inactive: bool = True
    ) -> None:
        if set_inactive:
            self._active = False

        if self.connected:
            if reason:
                self.cmd("QUIT", reason)
            else:
                self.cmd("QUIT")

    @override
    def close(self) -> None:
        self.quit()
        if self._protocol:
            self._protocol.close()

    @override
    def message(self, target: str, *messages: str) -> None:
        for text in messages:
            self.cmd("PRIVMSG", target, text)

    @override
    def admin_log(self, text: str, console: bool = True) -> None:
        if log_chan := self.config.log_channel:
            self.message(log_chan, text)

        if console:
            logger.info("[%s|admin] %s", self.name, text)

    @override
    def action(self, target: str, text: str) -> None:
        self.ctcp(target, "ACTION", text)

    @override
    def notice(self, target: str, text: str) -> None:
        self.cmd("NOTICE", target, text)

    @override
    def set_nick(self, nick: str) -> None:
        self.cmd("NICK", nick)

    @override
    def join(self, channel: str, key: str | None = None) -> None:
        key = self.get_channel_key(channel, key)
        if key:
            self.cmd("JOIN", channel, key)
        else:
            self.cmd("JOIN", channel)

        if channel not in self.channels:
            self.channels.append(channel)

    @override
    def part(self, channel: str) -> None:
        self.cmd("PART", channel)
        if channel in self.channels:
            self.channels.remove(channel)

    def set_pass(self, password: str | None) -> None:
        if not password:
            return

        self.cmd("PASS", password)

    def ctcp(self, target: str, ctcp_type: str, text: str) -> None:
        """
        Makes the bot send a PRIVMSG CTCP of type <ctcp_type> to the target
        """
        out = f"\x01{ctcp_type} {text}\x01"
        self.cmd("PRIVMSG", target, out)

    def cmd(self, command: str, *params: str) -> None:
        """
        Sends a raw IRC command of type <command> with params <params>
        :param command: The IRC command to send
        :param params: The params to the IRC command
        """
        # turn the tuple of parameters into a list
        param_list = list(map(str, params))
        self.send(str(Message(None, None, command, param_list)))

    def send(self, line: str, log: bool = True) -> None:
        """
        Sends a raw IRC line
        """
        if not self.connected:
            raise ValueError(
                "Client must be connected to irc server to use send"
            )

        self.loop.call_soon_threadsafe(self._send, line, log)

    def _send(self, line: str, log: bool = True) -> None:
        """
        Sends a raw IRC line unchecked. Doesn't do connected check, and is *not* threadsafe
        """
        if self._protocol is None:
            raise ValueError("Tried to send without a protocol")

        asyncio.ensure_future(
            self._protocol.send(line, log=log), loop=self.loop
        )

    @property
    @override
    def connected(self) -> bool:
        if not self._protocol:
            return False

        return self._protocol.connected

    @override
    def is_nick_valid(self, nick: str) -> bool:
        return bool(irc_nick_re.fullmatch(nick))


class _IrcProtocol(asyncio.Protocol):
    """ """

    def __init__(self, conn: IrcClient) -> None:
        """ """
        self.loop: AbstractEventLoop = conn.loop
        self.bot: AbstractBot = conn.bot
        self.conn: IrcClient = conn

        # input buffer
        self._input_buffer: bytes = b""

        # connected
        self._connected: bool = False
        self._connecting: bool = True

        # set once this connection is lost, each connection gets a new protocol
        self.disconnected: anyio.Event = anyio.Event()
        self.readiness: Readiness = Readiness()

        # transport
        self._transport: asyncio.Transport | None = None

        # Future that waits until we are connected
        self._connected_future = self.loop.create_future()

    @override
    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = transport
        self._connecting = False
        self._connected = True
        self._connected_future.set_result(None)
        # we don't need the _connected_future, everything uses it will check _connected first.
        del self._connected_future

    @override
    def connection_lost(self, exc: Exception | None) -> None:
        self._connected = False
        if exc:
            logger.error("[%s] Connection lost: %s", self.conn.name, exc)

        self.disconnected.set()
        self.readiness.mark_lost()

        asyncio.ensure_future(self.conn.auto_reconnect(), loop=self.loop)

    def close(self) -> None:
        self._connecting = False
        self._connected = False
        self.readiness.mark_lost()
        if self._transport:
            self._transport.close()

        try:
            fut = self._connected_future
        except AttributeError:
            pass
        else:
            if not fut.done():
                fut.cancel()

    async def send(self, line: str, log: bool = True) -> None:
        # make sure we are connected before sending
        if not self.connected or self._transport is None:
            if self._connecting:
                await self._connected_future
                if self._transport is None:
                    raise ValueError(
                        "Connected future set, but transport missing!"
                    )
            else:
                raise ValueError(
                    "Attempted to send data to a closed connection"
                )

        old_line = line
        new_line: str | bytes = line
        filtered = bool(self.bot.plugin_manager.out_sieves)

        for out_sieve in self.bot.plugin_manager.out_sieves:
            event = IrcOutEvent(
                base_event=Event(bot=self.bot, conn=self.conn, hook=out_sieve),
                hook=out_sieve,
                line=new_line,
            )

            res = await self.bot.plugin_manager.internal_launch(
                out_sieve, event
            )
            if res[0] is False:
                logger.warning(
                    "Error occurred in outgoing sieve, falling back to old behavior"
                )
                logger.debug("Line was: %s", line)
                filtered = False
                break

            _line = res[1]
            if _line is not None and not isinstance(_line, bytes):
                _line = str(_line)

            if not _line:
                return

            new_line = _line

        if not filtered:
            # No outgoing sieves loaded or one of the sieves errored, fall back to old behavior
            new_line = f"{old_line[:510]}\r\n"
            new_line = new_line.encode("utf-8", "replace")

        if not isinstance(new_line, bytes):
            # the line must be encoded before we send it, one of the sieves didn't encode it, fall back to the default
            new_line = new_line.encode("utf-8", "replace")

        if log:
            logger.debug("[%s|out] >> %r", self.conn.name, new_line)

        self._transport.write(new_line)

    @override
    def data_received(self, data: bytes) -> None:
        self._input_buffer += data

        while b"\r\n" in self._input_buffer:
            line_data, self._input_buffer = self._input_buffer.split(b"\r\n", 1)
            line = decode(line_data)

            try:
                event = self.parse_line(line)
            except Exception:
                logger.exception(
                    "[%s] Error occurred while parsing IRC line '%s' from %s",
                    self.conn.name,
                    line,
                    self.conn.describe_server(),
                )
            else:
                # handle the message, async
                asyncio.ensure_future(self.bot.process(event), loop=self.loop)

    def parse_line(self, line: str) -> IncomingEvent:
        message = Message.parse(line)
        command = message.command
        command_params = message.parameters

        # Reply to pings immediately
        if command == "PING":
            self.conn.send(f"PONG {command_params[-1]}", log=False)

        # Parse the command and params
        # Content
        content_raw = _get_param(message, content_params)
        content = irc_clean(content_raw) if content_raw is not None else None

        # Event type
        event_type = irc_command_to_event_type.get(command, EventType.other)
        target = _get_param(message, target_params)

        # Parse for CTCP
        ctcp_text: str | None = None
        if event_type is EventType.message:
            if content_raw is None:
                raise ValueError(f"Missing content_raw for {event_type}")

            if content_raw.startswith("\x01"):
                possible_ctcp = content_raw[1:]
                if content_raw.endswith("\x01"):
                    possible_ctcp = possible_ctcp[:-1]

                if "\x01" in possible_ctcp:
                    logger.debug(
                        "[%s] Invalid CTCP message received, "
                        "treating it as a mornal message",
                        self.conn.name,
                    )
                    ctcp_text = None
                else:
                    ctcp_text = possible_ctcp
                    ctcp_text_split = ctcp_text.split(None, 1)
                    if ctcp_text_split[0] == "ACTION":
                        # this is a CTCP ACTION, set event_type and content accordingly
                        event_type = EventType.action
                        content = irc_clean(ctcp_text_split[1])
                    else:
                        # this shouldn't be considered a regular message
                        event_type = EventType.other

        # Channel
        channel: str | None = _get_param(message, chan_params)

        prefix = message.prefix
        if prefix is None:
            nick = None
            user = None
            host = None
            mask = None
        else:
            nick = prefix.nick
            user = prefix.user
            host = prefix.host
            mask = prefix.mask

        if channel:
            # TODO Migrate plugins to accept the original case of the channel
            channel = channel.lower()

            channel = channel.split()[0]  # Just in case there is more data

            # Channel for a PM is the sending user
            if channel == self.conn.nick.lower():
                channel = nick.lower() if nick else nick
        else:
            # If the channel isn't set, it's the sending user/server
            channel = nick.lower() if nick else nick

        # Set up parsed message
        # TODO: Do we really want to send the raw `prefix` and `command_params` here?
        return IncomingEvent(
            bot=self.bot,
            conn=self.conn,
            type=event_type,
            content_raw=content_raw,
            content=content,
            target=target,
            chan=channel,
            nick=nick,
            user=user,
            host=host,
            mask=mask,
            irc_raw=line,
            irc_prefix=mask,
            irc_command=command,
            irc_paramlist=command_params,
            irc_ctcp_text=ctcp_text,
            irc_tags=message.tags,
        )

    @property
    def connected(self) -> bool:
        return self._connected
