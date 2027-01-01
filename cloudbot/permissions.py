from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Concatenate

from irclib.util.compare import match_mask
from sqlalchemy import ForeignKeyConstraint, and_, select
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship
from typing_extensions import ParamSpec, TypeVar

from cloudbot.util import database

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from cloudbot.bot import AbstractBot
    from cloudbot.client import Client
    from cloudbot.config import ConnConfig

logger = logging.getLogger("cloudbot")

_P = ParamSpec("_P")
_T = TypeVar("_T")

# put your hostmask here for magic
# it's disabled by default, see has_perm_mask()
backdoor: str | None = None


class Group(database.Base):
    __tablename__ = "perm_group"

    connection: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)
    members: Mapped[list[GroupMember]] = relationship(
        "GroupMember",
        back_populates="group",
        uselist=True,
        default_factory=list,
    )
    perms: Mapped[list[GroupPermission]] = relationship(
        "GroupPermission",
        back_populates="group",
        uselist=True,
        default_factory=list,
    )

    config: Mapped[bool | None] = mapped_column(default=False)

    def is_member(self, mask: str) -> bool:
        return any(member.match(mask) for member in self.members)

    def has_perm(self, name: str) -> bool:
        return any(perm.match(name) for perm in self.perms)


class GroupMember(database.Base):
    __tablename__ = "group_member"

    connection: Mapped[str] = mapped_column(primary_key=True, init=False)
    group_id: Mapped[str] = mapped_column(primary_key=True, init=False)

    group: Mapped[Group] = relationship(
        back_populates="members", uselist=False, init=False
    )

    mask: Mapped[str] = mapped_column(primary_key=True)

    config: Mapped[bool | None] = mapped_column(default=False)

    __table_args__ = (
        ForeignKeyConstraint(
            [group_id, connection],
            [Group.name, Group.connection],
            "group_member_group_fk",
        ),
    )

    def match(self, user: str) -> bool:
        return match_mask(user.lower(), self.mask)


class GroupPermission(database.Base):
    __tablename__ = "group_perm"

    connection: Mapped[str] = mapped_column(primary_key=True, init=False)
    group_id: Mapped[str] = mapped_column(primary_key=True, init=False)
    group: Mapped[Group] = relationship(
        Group, back_populates="perms", uselist=False, init=False
    )

    name: Mapped[str] = mapped_column(primary_key=True)

    config: Mapped[bool | None] = mapped_column(default=False)

    __table_args__ = (
        ForeignKeyConstraint(
            [group_id, connection],
            [Group.name, Group.connection],
            "group_perm_group_fk",
        ),
    )

    def match(self, name: str) -> bool:
        return bool(self.name == name.lower())


def _unique(names: Iterable[str]) -> list[str]:
    """Remove duplicates, keeping the order"""
    return list(dict.fromkeys(names))


class PermissionManager:
    def __init__(self, conn: Client) -> None:
        logger.info(
            "[%s|permissions] Created permission manager for %s.",
            conn.name,
            conn.name,
        )

        self.name: str = conn.name
        # The connections to include when looking up permissions
        self._connections: tuple[str, str] = (
            conn.name.lower(),
            database.ANY_CONNECTION,
        )
        self.config: ConnConfig = conn.config
        self.bot: AbstractBot = conn.bot
        self._reload_lock: asyncio.Lock = asyncio.Lock()

    async def setup(self) -> None:
        """Run async setup."""
        await self.reload()

    async def reload(self) -> None:
        """Reload permissions."""
        async with self._reload_lock:
            await self._run_in_session(self._reload)

    async def _run_in_session(
        self,
        func: Callable[Concatenate[Session, _P], _T],
        /,
        *args: _P.args,
        **kwargs: _P.kwargs,
    ) -> _T:
        """Run a function with a new database session, without blocking the event loop"""
        async with database.make_async_session() as session:
            return await session.run_sync(func, *args, **kwargs)

    def _reload(self, session: Session) -> None:
        updated = list[Group | GroupMember | GroupPermission]()
        for group_id, data in self.config.permissions.items():
            group = session.get(
                Group,
                {"name": group_id.lower(), "connection": self.name.lower()},
            )
            if group is None:
                group = Group(
                    connection=self.name.lower(), name=group_id.lower()
                )
                session.add(group)

            group.config = True
            updated.append(group)

            for user in data.users:
                member = session.get(
                    GroupMember,
                    {
                        "group_id": group.name,
                        "mask": user.lower(),
                        "connection": group.connection,
                    },
                )
                if member is None:
                    member = GroupMember(mask=user.lower())
                    group.members.append(member)

                member.config = True
                updated.append(member)

            for perm in data.perms:
                binding = session.get(
                    GroupPermission,
                    {
                        "group_id": group.name,
                        "name": perm.lower(),
                        "connection": group.connection,
                    },
                )
                if binding is None:
                    binding = GroupPermission(name=perm.lower())
                    group.perms.append(binding)

                binding.config = True
                updated.append(binding)

        session.commit()

        for member in (
            session.query(GroupMember)
            .filter_by(config=True, connection=self.name.lower())
            .all()
        ):
            if member not in updated:
                session.delete(member)

        for perm in (
            session.query(GroupPermission)
            .filter_by(config=True, connection=self.name.lower())
            .all()
        ):
            if perm not in updated:
                session.delete(perm)

        for group in (
            session.query(Group)
            .filter_by(config=True, connection=self.name.lower())
            .all()
        ):
            # Only delete a group if it is empty
            if group not in updated and not group.members and not group.perms:
                session.delete(group)

        session.commit()

    def has_perm_mask_sync(
        self, user_mask: str, perm: str, notice: bool = True
    ) -> bool:
        """Check that a specific mask has a perm.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(
            self.has_perm_mask, user_mask, perm, notice=notice
        )

    async def has_perm_mask(
        self, user_mask: str, perm: str, notice: bool = True
    ) -> bool:
        """Check that a specific mask has a perm."""
        if backdoor and match_mask(user_mask.lower(), backdoor.lower()):
            return True

        if perm.lower() in await self.get_user_permissions(user_mask):
            if notice:
                logger.info(
                    "[%s|permissions] Allowed user %s access to %s",
                    self.name,
                    user_mask,
                    perm,
                )

            return True

        return False

    def _get_perm_users(self, session: Session, perm: str) -> list[GroupMember]:
        names = {group.name for group in self._get_perm_groups(session, perm)}
        return [
            member
            for group in self._get_groups(session)
            if group.name in names
            for member in group.members
        ]

    def get_perm_users_sync(self, perm: str) -> list[str]:
        """Get all masks granted a specific permission.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(self.get_perm_users, perm)

    async def get_perm_users(self, perm: str) -> list[str]:
        """Get all masks granted a specific permission."""

        def run(session: Session) -> list[str]:
            return _unique(
                member.mask for member in self._get_perm_users(session, perm)
            )

        return await self._run_in_session(run)

    def _get_perm_groups(self, session: Session, perm: str) -> list[Group]:
        return [
            binding.group
            for binding in session.scalars(
                select(GroupPermission).where(
                    and_(
                        GroupPermission.connection.in_(self._connections),
                        GroupPermission.name == perm.lower(),
                    )
                )
            ).all()
        ]

    def get_perm_groups_sync(self, perm: str):
        """Get the groups which have a certain permission.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(self.get_perm_groups, perm)

    async def get_perm_groups(self, perm: str):
        """Get the groups which have a certain permission."""

        def run(session: Session) -> list[str]:
            return _unique(
                group.name for group in self._get_perm_groups(session, perm)
            )

        return await self._run_in_session(run)

    def _get_groups(self, session: Session) -> Sequence[Group]:
        return session.scalars(
            select(Group).where(Group.connection.in_(self._connections))
        ).all()

    def get_groups_sync(self) -> list[str]:
        """Get the groups defined for this connection.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(self.get_groups)

    async def get_groups(self) -> list[str]:
        """Get the groups defined for this connection."""

        def run(session: Session) -> list[str]:
            return _unique(group.name for group in self._get_groups(session))

        return await self._run_in_session(run)

    def _get_group_permissions(
        self, session: Session, name: str
    ) -> list[GroupPermission]:
        return [
            perm
            for group in self._get_matching_groups(session, name)
            for perm in group.perms
        ]

    def get_group_permissions_sync(self, name: str) -> list[str]:
        """Get the permissions for a group.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(self.get_group_permissions, name)

    async def get_group_permissions(self, name: str) -> list[str]:
        """Get the permissions for a group."""

        def run(session: Session) -> list[str]:
            return _unique(
                perm.name for perm in self._get_group_permissions(session, name)
            )

        return await self._run_in_session(run)

    def _get_group_users(
        self, session: Session, name: str
    ) -> list[GroupMember]:
        return [
            member
            for group in self._get_matching_groups(session, name)
            for member in group.members
        ]

    def get_group_users_sync(self, name: str) -> list[str]:
        """Get the users in a group.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(self.get_group_users, name)

    async def get_group_users(self, name: str) -> list[str]:
        """Get the users in a group."""

        def run(session: Session) -> list[str]:
            return _unique(
                member.mask for member in self._get_group_users(session, name)
            )

        return await self._run_in_session(run)

    def get_user_permissions_sync(self, user_mask: str) -> set[str]:
        """Get the permissions a user has.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(
            self.get_user_permissions, user_mask
        )

    async def get_user_permissions(self, user_mask: str) -> set[str]:
        """Get the permissions a user has."""

        def run(session: Session) -> set[str]:
            return {
                binding.name
                for group in self._get_user_groups(session, user_mask)
                for binding in group.perms
            }

        return await self._run_in_session(run)

    def _get_user_groups(self, session: Session, user_mask: str) -> list[Group]:
        groups = self._get_groups(session)
        names = {group.name for group in groups if group.is_member(user_mask)}
        return [group for group in groups if group.name in names]

    def get_user_groups_sync(self, user_mask: str) -> list[str]:
        """Get the groups a user belongs to.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(self.get_user_groups, user_mask)

    async def get_user_groups(self, user_mask: str) -> list[str]:
        """Get the groups a user belongs to."""

        def run(session: Session) -> list[str]:
            return _unique(
                group.name
                for group in self._get_user_groups(session, user_mask)
            )

        return await self._run_in_session(run)

    def _get_matching_groups(
        self, session: Session, group_id: str
    ) -> Sequence[Group]:
        """Get a group from this connection, and the one which applies to all connections"""
        return session.scalars(
            select(Group).where(
                and_(
                    Group.connection.in_(self._connections),
                    Group.name == group_id.lower(),
                )
            )
        ).all()

    def _get_group(self, session: Session, group_id: str) -> Group | None:
        """Get a group which was added for this connection"""
        return session.get(
            Group, {"name": group_id.lower(), "connection": self.name.lower()}
        )

    def _add_group(
        self, session: Session, group_id: str, *, check_first: bool = False
    ) -> Group:
        if check_first and (group := self._get_group(session, group_id)):
            return group

        group = Group(connection=self.name.lower(), name=group_id.lower())
        session.add(group)
        return group

    def add_group_sync(
        self, group_id: str, *, check_first: bool = True
    ) -> None:
        """Add a group, optionally checking if it exists first.

        This method uses blocking I/O, so can only be called from worker threads
        """
        self.bot.run_coro_from_thread(
            self.add_group, group_id, check_first=check_first
        )

    async def add_group(
        self, group_id: str, *, check_first: bool = True
    ) -> None:
        """Add a group, optionally checking if it exists first."""

        def run(session: Session) -> None:
            self._add_group(session, group_id, check_first=check_first)
            session.commit()

        await self._run_in_session(run)

    def group_exists_sync(self, group: str) -> bool:
        """Check whether a group exists.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(self.group_exists, group)

    async def group_exists(self, group: str) -> bool:
        """Check whether a group exists."""

        def run(session: Session) -> bool:
            return bool(self._get_matching_groups(session, group))

        return await self._run_in_session(run)

    def _user_in_group(
        self, session: Session, user_mask: str, group_id: str
    ) -> bool:
        return any(
            group.is_member(user_mask)
            for group in self._get_matching_groups(session, group_id)
        )

    def user_in_group_sync(self, user_mask: str, group_id: str) -> bool:
        """Check whether a user is matched by any masks in a given group.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(
            self.user_in_group, user_mask, group_id
        )

    async def user_in_group(self, user_mask: str, group_id: str) -> bool:
        """Check whether a user is matched by any masks in a given group."""

        def run(session: Session) -> bool:
            return self._user_in_group(session, user_mask, group_id)

        return await self._run_in_session(run)

    def _get_matching_group_bindings(
        self, session: Session, group_id: str, user_mask: str
    ) -> list[GroupMember]:
        return [
            member
            for member in self._get_group_users(session, group_id)
            if member.match(user_mask)
        ]

    def remove_group_user_sync(
        self, group_id: str, user_mask: str
    ) -> list[str]:
        """Remove all users that match user_mask from group.

        Returns a list of user masks removed from the group.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(
            self.remove_group_user, group_id, user_mask
        )

    async def remove_group_user(
        self, group_id: str, user_mask: str
    ) -> list[str]:
        """Remove all users that match user_mask from group.

        Returns a list of user masks removed from the group.
        """

        def run(session: Session) -> list[str]:
            bindings = self._get_matching_group_bindings(
                session, group_id, user_mask
            )
            masks = _unique(binding.mask for binding in bindings)
            session.delete_all(bindings)
            session.commit()
            return masks

        return await self._run_in_session(run)

    def _add_user_to_group(
        self, session: Session, user_mask: str, group_id: str
    ) -> bool:
        if self._user_in_group(session, user_mask, group_id):
            return False

        group = self._add_group(session, group_id, check_first=True)
        group.members.append(GroupMember(mask=user_mask.lower()))

        return True

    def add_user_to_group_sync(self, user_mask: str, group_id: str) -> bool:
        """Add user to group.

        Returns whether this actually did anything.

        This method uses blocking I/O, so can only be called from worker threads
        """
        return self.bot.run_coro_from_thread(
            self.add_user_to_group, user_mask, group_id
        )

    async def add_user_to_group(self, user_mask: str, group_id: str) -> bool:
        """Add user to group.

        Returns whether this actually did anything.
        """

        def run(session: Session) -> bool:
            out = self._add_user_to_group(session, user_mask, group_id)
            session.commit()
            return out

        return await self._run_in_session(run)
