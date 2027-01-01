from __future__ import annotations

import asyncio
import enum
import logging
from collections.abc import (
    AsyncGenerator,
    Callable,
    Generator,
    Iterator,
    Mapping,
)
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from functools import cached_property, partial
from typing import TYPE_CHECKING, Any, Generic, Self, overload

from irclib.parser import Message, ParamList, TagList
from typing_extensions import ParamSpec, TypeVar, deprecated, override

from cloudbot.errors import EventNoConnError
from cloudbot.util import database
from cloudbot.util.sync_session import make_sync_session

if TYPE_CHECKING:
    import re
    from asyncio import AbstractEventLoop

    import sqlalchemy.orm as sa_orm
    from sqlalchemy.ext.asyncio import AsyncSession

    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.plugin_hooks import (
        CapHook,
        CommandHook,
        Hook,
        IrcOutHook,
        PostHookHook,
        RegexHook,
    )
    from cloudbot.typedefs import OptExcInfo

logger = logging.getLogger("cloudbot")


@enum.unique
class EventType(enum.Enum):
    message = 0
    action = 1
    # TODO: Do we actually want to have a 'notice' event type? Should the NOTICE command be a 'message' type?
    notice = 2
    join = 3
    part = 4
    kick = 5
    other = 6


_P = ParamSpec("_P")
_T = TypeVar("_T")


@dataclass
class IncomingEvent:
    bot: AbstractBot
    conn: Client
    type: EventType
    content: str | None
    content_raw: str | None
    target: str | None
    chan: str | None
    nick: str | None
    user: str | None
    host: str | None
    mask: str | None
    irc_raw: str
    irc_prefix: str | None
    irc_command: str
    irc_paramlist: ParamList
    irc_ctcp_text: str | None
    irc_tags: TagList | None


class Event(Mapping[str, Any]):
    @overload
    def __init__(
        self,
        *,
        bot: AbstractBot,
        hook: Hook[Any, Any],
        conn: Client | None = None,
        base_event: None = None,
        event_type: EventType | None = EventType.other,
        content: str | None = None,
        content_raw: str | None = None,
        target: str | None = None,
        channel: str | None = None,
        nick: str | None = None,
        user: str | None = None,
        host: str | None = None,
        mask: str | None = None,
        irc_raw: str | None = None,
        irc_prefix: str | None = None,
        irc_command: str | None = None,
        irc_paramlist: ParamList | None = None,
        irc_ctcp_text: str | None = None,
        irc_tags: TagList | None = None,
    ) -> None: ...
    @overload
    def __init__(
        self,
        *,
        bot: AbstractBot | None = None,
        hook: Hook[Any, Any] | None = None,
        conn: Client | None = None,
        base_event: Event,
    ) -> None: ...

    def __init__(
        self,
        *,
        bot: AbstractBot | None = None,
        hook: Hook[Any, Any] | None = None,
        conn: Client | None = None,
        base_event: Event | None = None,
        event_type: EventType | None = EventType.other,
        content: str | None = None,
        content_raw: str | None = None,
        target: str | None = None,
        channel: str | None = None,
        nick: str | None = None,
        user: str | None = None,
        host: str | None = None,
        mask: str | None = None,
        irc_raw: str | None = None,
        irc_prefix: str | None = None,
        irc_command: str | None = None,
        irc_paramlist: ParamList | None = None,
        irc_ctcp_text: str | None = None,
        irc_tags: TagList | None = None,
    ) -> None:
        """
        All of these parameters except for `bot` and `hook` are optional.
        The irc_* parameters should only be specified for IRC events.

        Note that the `bot` argument may be left out if you specify a `base_event`.

        :param bot: The CloudBot instance this event was triggered from
        :param conn: The Client instance this event was triggered from
        :param hook: The hook this event will be passed to
        :param base_event: The base event that this event is based on. If this parameter is not None, then nick, user,
                            host, mask, and irc_* arguments are ignored
        :param event_type: The type of the event
        :param content: The content of the message, or the reason for an join or part
        :param target: The target of the action, for example the user being kicked, or invited
        :param channel: The channel that this action took place in
        :param nick: The nickname of the sender that triggered this event
        :param user: The user of the sender that triggered this event
        :param host: The host of the sender that triggered this event
        :param mask: The mask of the sender that triggered this event (nick!user@host)
        :param irc_raw: The raw IRC line
        :param irc_prefix: The raw IRC prefix
        :param irc_command: The IRC command
        :param irc_paramlist: The list of params for the IRC command. If the last param is a content param, the ':'
                                should be removed from the front.
        :param irc_ctcp_text: CTCP text if this message is a CTCP command
        """
        self._async_db: AsyncSession | None = None
        self._db: sa_orm.Session | None = None
        if bot is None:
            if base_event is None:
                raise TypeError(
                    "Bot can't be None, either pass it directly or via base_event"
                )

            bot = base_event.bot

        if hook is None:
            if base_event is None:
                raise TypeError(
                    "Hook can't be None, either pass it directly or via base_event"
                )

            hook = base_event.hook

        self.bot: AbstractBot = bot
        self.conn: Client | None = conn
        self.hook: Hook[Any, Any] = hook
        if base_event is not None:
            # We're copying an event, so inherit values
            if self.conn is None and base_event.conn is not None:
                self.conn = base_event.conn

            # If base_event is provided, don't check these parameters, just inherit
            self.type: EventType | None = base_event.type
            self.content: str | None = base_event.content
            self.content_raw: str | None = base_event.content_raw
            self.target: str | None = base_event.target
            self.chan: str | None = base_event.chan
            self.nick: str | None = base_event.nick
            self.user: str | None = base_event.user
            self.host: str | None = base_event.host
            self.mask: str | None = base_event.mask
            # clients-specific parameters
            self._irc_raw: str | None = base_event._irc_raw
            self.irc_tags: TagList | None = base_event.irc_tags
            self.irc_prefix: str | None = base_event.irc_prefix
            self.irc_command: str | None = base_event.irc_command
            self.irc_paramlist: ParamList | None = base_event.irc_paramlist
            self.irc_ctcp_text: str | None = base_event.irc_ctcp_text
        else:
            # Since base_event wasn't provided, we can take these parameters
            self.type = event_type
            self.content = content
            self.content_raw = content_raw
            self.target = target
            self.chan = channel
            self.nick = nick
            self.user = user
            self.host = host
            self.mask = mask
            # clients-specific parameters
            self._irc_raw = irc_raw
            self.irc_tags = irc_tags
            self.irc_prefix = irc_prefix
            self.irc_command = irc_command
            self.irc_paramlist = irc_paramlist
            self.irc_ctcp_text = irc_ctcp_text

    @classmethod
    def from_incoming_event(
        cls,
        *,
        incoming_event: IncomingEvent,
        hook: Hook[Any, Any],
        bot: AbstractBot | None = None,
        conn: Client | None = None,
    ) -> Self:
        return cls(
            bot=bot or incoming_event.bot,
            conn=conn or incoming_event.conn,
            hook=hook,
            event_type=incoming_event.type,
            content=incoming_event.content,
            content_raw=incoming_event.content_raw,
            target=incoming_event.target,
            channel=incoming_event.chan,
            nick=incoming_event.nick,
            user=incoming_event.user,
            host=incoming_event.host,
            mask=incoming_event.mask,
            irc_raw=incoming_event.irc_raw,
            irc_prefix=incoming_event.irc_prefix,
            irc_command=incoming_event.irc_command,
            irc_paramlist=incoming_event.irc_paramlist,
            irc_ctcp_text=incoming_event.irc_ctcp_text,
            irc_tags=incoming_event.irc_tags,
        )

    @property
    def irc_raw(self) -> str | None:
        return self._irc_raw

    def _keys(self) -> list[str]:
        out = {s for s in self.__dict__ if not s.startswith("_")}
        out.add("irc_raw")
        return list(out)

    def __len__(self) -> int:
        return len(self._keys())

    def __iter__(self) -> Iterator[str]:
        return iter(self._keys())

    def __getitem__(self, item: str) -> Any:
        if item == "db":
            # Hooks which use this are warned about when they are loaded
            return self._get_db()

        try:
            return getattr(self, item)
        except AttributeError as e:
            raise KeyError(item) from e

    @asynccontextmanager
    async def async_session(self) -> AsyncGenerator[None]:
        await self.prepare()
        try:
            yield
        finally:
            await self.close()

    @contextmanager
    def threaded_session(self) -> Generator[None]:
        self.prepare_threaded()
        try:
            yield
        finally:
            self.close_threaded()

    def _open_session(self) -> None:
        """Create the database session, if the hook requires it

        This doesn't connect to the database, that is done when the session is first used.
        """
        if self.hook is None:
            raise ValueError("event.hook is required to prepare an event")

        needs_db = "db" in self.hook.required_args
        if needs_db or "async_db" in self.hook.required_args:
            self._async_db = database.make_async_session()
            if needs_db:
                self._db = make_sync_session(self.bot, self._async_db)

    async def prepare(self) -> None:
        """
        Initializes this event to be run through it's hook

        Mainly, initializes a database session on this event, if the hook requires it.

        This method is for when the hook is *not* threaded (event.hook.threaded is False).
        If you need to add a db to a threaded hook, use prepare_threaded.
        """
        self._open_session()

    def prepare_threaded(self) -> None:
        """
        Initializes this event to be run through it's hook

        Mainly, initializes the database session on this event, if the hook requires it.

        This method is for when the hook is threaded (event.hook.threaded is True).
        If you need to add a db to a coroutine hook, use prepare.
        """
        self._open_session()

    async def close(self) -> None:
        """
        Closes this event after running it through it's hook.

        Mainly, closes the database session attached to this event (if any).

        This method is for when the hook is *not* threaded (event.hook.threaded is False).
        If you need to add a db to a threaded hook, use close_threaded.
        """
        if self.hook is None:
            raise ValueError("event.hook is required to close an event")

        self._db = None
        if self._async_db is not None:
            session, self._async_db = self._async_db, None
            # Finish closing the session even if the hook was cancelled,
            # otherwise the connection isn't returned to the pool
            await asyncio.shield(asyncio.ensure_future(session.close()))

    def close_threaded(self) -> None:
        """
        Closes this event after running it through it's hook.

        Mainly, closes the database session attached to this event (if any).

        This method is for when the hook is threaded (event.hook.threaded is True).
        If you need to add a db to a coroutine hook, use close.
        """
        if self.hook is None:
            raise ValueError("event.hook is required to close an event")

        self._db = None
        if self._async_db is not None:
            session, self._async_db = self._async_db, None
            self.bot.run_coro_from_thread(session.close)

    @property
    def async_db(self) -> AsyncSession:
        """The database session for this event, only set if the hook has an `async_db` argument"""
        if self._async_db is None:
            raise ValueError("DB not initialized")

        return self._async_db

    @async_db.setter
    def async_db(self, value: AsyncSession) -> None:
        self._async_db = value

    def _get_db(self) -> sa_orm.Session:
        if self._db is None:
            raise ValueError("DB not initialized")

        return self._db

    @property
    @deprecated(
        "db is deprecated, use async_db instead", category=DeprecationWarning
    )
    def db(self) -> sa_orm.Session:
        """A sync wrapper around `async_db`, which can only be used from worker threads"""
        return self._get_db()

    @db.setter
    def db(self, value: sa_orm.Session) -> None:
        self._db = value

    @property
    def event(self) -> Self:
        return self

    @property
    def loop(self) -> AbstractEventLoop:
        return self.bot.loop

    @property
    def logger(self) -> logging.Logger:
        return logger

    def message(self, message: str, target: str | None = None) -> None:
        """sends a message to a specific or current channel/user"""
        if self.conn is None:
            raise EventNoConnError

        if target is None:
            if self.chan is None:
                raise ValueError(
                    "Target must be specified when chan is not assigned"
                )

            target = self.chan

        self.conn.message(target, message)

    def admin_log(self, message: str, broadcast: bool = False) -> None:
        """Log a message in the current connections admin log

        :param message: The message to log
        :param broadcast: Should this be broadcast to all connections
        """
        if broadcast:
            self.bot.admin_log(message)
        elif self.conn is not None and self.conn.connected:
            self.conn.admin_log(message, console=not broadcast)

    def reply(self, *messages: str, target: str | None = None) -> None:
        """sends a message to the current channel/user with a prefix"""
        if self.conn is None:
            raise EventNoConnError

        reply_ping = self.conn.config.reply_ping
        if target is None:
            if self.chan is None:
                raise ValueError(
                    "Target must be specified when chan is not assigned"
                )

            target = self.chan

        if not messages:
            # if there are no messages specified, don't do anything
            return

        if target == self.nick or not reply_ping:
            self.conn.message(target, *messages)
        else:
            self.conn.message(
                target, f"({self.nick}) {messages[0]}", *messages[1:]
            )

    def action(self, message: str, target: str | None = None) -> None:
        """sends an action to the current channel/user
        or a specific channel/user
        """
        if self.conn is None:
            raise EventNoConnError

        if target is None:
            if self.chan is None:
                raise ValueError(
                    "Target must be specified when chan is not assigned"
                )

            target = self.chan

        self.conn.action(target, message)

    def ctcp(
        self, message: str, ctcp_type: str, target: str | None = None
    ) -> None:
        """sends an ctcp to the current channel/user or a specific channel/user"""
        if self.conn is None:
            raise EventNoConnError

        if target is None:
            if self.chan is None:
                raise ValueError(
                    "Target must be specified when chan is not assigned"
                )

            target = self.chan

        if not hasattr(self.conn, "ctcp"):
            raise ValueError("CTCP can only be used on IRC connections")

        self.conn.ctcp(target, ctcp_type, message)

    def notice(self, message: str, target: str | None = None) -> None:
        """sends a notice to the current channel/user or a specific channel/user"""
        if self.conn is None:
            raise EventNoConnError

        if target is None:
            if self.nick is None:
                raise ValueError(
                    "Target must be specified when nick is not assigned"
                )

            target = self.nick

        self.conn.notice_or_pm(target, message)

    async def has_permission(
        self, permission: str, notice: bool = True
    ) -> bool:
        """returns whether or not the current user has a given permission"""
        if self.conn is None:
            raise EventNoConnError

        if not self.mask:
            raise ValueError("has_permission requires mask is not assigned")

        return await self.conn.permissions.has_perm_mask(
            self.mask, permission, notice=notice
        )

    async def check_permission(
        self, permission: str, notice: bool = True
    ) -> bool:
        """returns whether or not the current user has a given permission"""
        if self.conn is None:
            raise EventNoConnError

        if await self.has_permission(permission, notice=notice):
            return True

        for perm_hook in self.bot.plugin_manager.perm_hooks[permission]:
            ok, res = await self.bot.plugin_manager.internal_launch(
                perm_hook, Event(base_event=self, hook=perm_hook)
            )
            if ok and res:
                return True

        return False

    async def check_permissions(self, *perms: str, notice: bool = True) -> bool:
        if self.conn is None:
            raise EventNoConnError

        for perm in perms:
            if await self.check_permission(perm, notice=notice):
                return True

        return False

    async def async_call(
        self, func: Callable[_P, _T], *args: _P.args, **kwargs: _P.kwargs
    ) -> _T:
        part = partial(func, *args, **kwargs)
        return await self.loop.run_in_executor(None, part)

    def is_nick_valid(self, nick: str) -> bool:
        """
        Returns whether a nick is valid for a given connection
        :param nick: The nick to check
        :return: Whether or not it is valid
        """
        if self.conn is None:
            raise EventNoConnError

        return self.conn.is_nick_valid(nick)


class CommandEvent(Event):
    def __init__(
        self,
        *,
        bot: AbstractBot | None = None,
        conn: Client | None = None,
        hook: CommandHook,
        base_event: Event,
        text: str,
        triggered_command: str,
        cmd_prefix: str,
    ) -> None:
        """
        :param text: The arguments for the command
        :param triggered_command: The command that was triggered
        """
        super().__init__(bot=bot, conn=conn, hook=hook, base_event=base_event)
        self.hook: Hook[Any, Any] = hook
        self.text: str = text
        self.doc: str | None = hook.doc
        self.triggered_command: str = triggered_command
        self.triggered_prefix: str = cmd_prefix

    def notice_doc(self, target: str | None = None) -> None:
        """sends a notice containing this command's docstring to
        the current channel/user or a specific channel/user
        """
        if self.conn is None:
            raise EventNoConnError

        if self.hook.doc is None:
            message = f"{self.triggered_prefix}{self.triggered_command} requires additional arguments."
        else:
            message = f"{self.triggered_prefix}{self.triggered_command} {self.hook.doc}"

        self.notice(message, target=target)


class RegexEvent(Event):
    def __init__(
        self,
        *,
        bot: AbstractBot | None = None,
        conn: Client | None = None,
        hook: RegexHook,
        base_event: Event,
        match: re.Match[str],
    ) -> None:
        """
        :param: match: The match objected returned by the regex search method
        """
        super().__init__(bot=bot, conn=conn, hook=hook, base_event=base_event)
        self.match: re.Match[str] = match


class CapEvent(Event, Generic[_T]):
    def __init__(
        self,
        *,
        cap: str,
        cap_param: str | None = None,
        bot: AbstractBot | None = None,
        conn: Client | None = None,
        hook: CapHook[_T],
        base_event: Event,
    ) -> None:
        super().__init__(bot=bot, conn=conn, hook=hook, base_event=base_event)
        self.cap: str = cap
        self.cap_param: str | None = cap_param


class IrcOutEvent(Event):
    def __init__(
        self,
        *,
        line: str | bytes,
        bot: AbstractBot | None = None,
        conn: Client | None = None,
        hook: IrcOutHook,
        base_event: Event,
    ) -> None:
        super().__init__(bot=bot, conn=conn, hook=hook, base_event=base_event)
        self.line: str | bytes = line
        self.parsed_line: Message | None = None

    @cached_property
    @override
    @deprecated(
        "irc_raw is deprecated, use line directly", category=DeprecationWarning
    )
    def irc_raw(self) -> str | None:
        if self.conn is None:
            raise EventNoConnError

        return (
            self.line
            if isinstance(self.line, str)
            else self.line.decode(
                self.conn.config.encoding, self.conn.config.encoding_errors
            )
        )

    @override
    async def prepare(self) -> None:
        await super().prepare()

        if "parsed_line" in self.hook.required_args:
            try:
                self.parsed_line = Message.parse(self.line)
            except Exception:
                logger.exception(
                    "Unable to parse line requested by hook %s", self.hook
                )
                self.parsed_line = None

    @override
    def prepare_threaded(self) -> None:
        super().prepare_threaded()

        if "parsed_line" in self.hook.required_args:
            try:
                self.parsed_line = Message.parse(self.line)
            except Exception:
                logger.exception(
                    "Unable to parse line requested by hook %s", self.hook
                )
                self.parsed_line = None


class PostHookEvent(Event, Generic[_T]):
    def __init__(
        self,
        *,
        launched_hook: Hook[Any, _T] | None = None,
        launched_event: Event | None = None,
        result: _T | None = None,
        error: OptExcInfo | None = None,
        bot: AbstractBot | None = None,
        conn: Client | None = None,
        hook: PostHookHook,
        base_event: Event,
    ) -> None:
        super().__init__(bot=bot, conn=conn, hook=hook, base_event=base_event)
        self.launched_hook: Hook[Any, Any] | None = launched_hook
        self.launched_event: Event | None = launched_event
        self.result: _T | None = result
        self.error: OptExcInfo | None = error
