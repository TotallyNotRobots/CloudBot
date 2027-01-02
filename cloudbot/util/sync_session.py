"""
A sync wrapper around async database sessions, for hooks which still use the
deprecated `db` argument
"""

from __future__ import annotations

import inspect
from functools import partial
from typing import TYPE_CHECKING, Any, Self, cast

from sqlalchemy.orm import Query
from sqlalchemy.orm import Session as SASession
from typing_extensions import ParamSpec, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import TracebackType

    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import SessionTransaction

    from cloudbot.bot import AbstractBot

__all__ = ("SyncSession", "SyncTransaction", "make_sync_session")

_P = ParamSpec("_P")
_T = TypeVar("_T")


class SyncProxy:
    """Forwards everything to a sync SQLAlchemy object owned by an async session

    Methods are run on the event loop and waited for, so this can only be used
    from worker threads.
    """

    def __init__(
        self, bot: AbstractBot, session: AsyncSession, target: object
    ) -> None:
        self._proxy_bot: AbstractBot = bot
        self._proxy_session: AsyncSession = session
        self._proxy_target: object = target

    def _proxy_run(
        self, func: Callable[_P, _T], *args: _P.args, **kwargs: _P.kwargs
    ) -> _T:
        def run(_session: SASession) -> _T:
            return func(*args, **kwargs)

        return self._proxy_bot.run_coro_from_thread(
            self._proxy_session.run_sync, run
        )

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_proxy_"):
            # These are only missing if `__init__` hasn't run
            raise AttributeError(name)

        value: Any = getattr(self._proxy_target, name)
        if inspect.ismethod(value):
            return partial(self._proxy_run, value)

        return value


class SyncTransaction(SyncProxy):
    """Wraps the transactions returned by `SyncSession.begin`"""

    def __init__(
        self,
        bot: AbstractBot,
        session: AsyncSession,
        transaction: SessionTransaction,
    ) -> None:
        super().__init__(bot, session, transaction)
        self._proxy_transaction: SessionTransaction = transaction

    def __enter__(self) -> Self:
        self._proxy_run(self._proxy_transaction.__enter__)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._proxy_run(
            self._proxy_transaction.__exit__, exc_type, exc_value, traceback
        )


class SyncSession(SyncProxy):
    """A stand-in for a sync session, which shares the connection and transaction of an async session

    Lazy loading relationships isn't supported, as that isn't done through the session.
    """

    def __init__(self, bot: AbstractBot, session: AsyncSession) -> None:
        super().__init__(bot, session, session.sync_session)
        self._proxy_sync_session: SASession = session.sync_session

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._proxy_run(self._proxy_sync_session.close)

    def __contains__(self, instance: object) -> bool:
        return instance in self._proxy_sync_session

    def begin(self, nested: bool = False) -> SyncTransaction:
        return SyncTransaction(
            self._proxy_bot,
            self._proxy_session,
            self._proxy_run(self._proxy_sync_session.begin, nested=nested),
        )

    def begin_nested(self) -> SyncTransaction:
        return self.begin(nested=True)

    def query(self, *entities: Any, **kwargs: Any) -> Query[Any]:
        # The query is run later by its own methods, so it needs to use this
        # session instead of the wrapped one
        return Query(entities, session=cast("SASession", self), **kwargs)


def make_sync_session(bot: AbstractBot, session: AsyncSession) -> SASession:
    """Wrap an async session so that it can be used from a worker thread"""
    return cast("SASession", cast("object", SyncSession(bot, session)))
