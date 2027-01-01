from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final, cast

import anyio.to_thread
import pytest
from sqlalchemy.exc import IntegrityError

from cloudbot import permissions
from cloudbot.config import ConnConfig, GroupConfig
from cloudbot.permissions import (
    Group,
    GroupMember,
    GroupPermission,
    PermissionManager,
)
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from sqlalchemy import Table

    from cloudbot.util.database import Base
    from tests.util.mock_bot import CloudBotLogCaptureFixture, MockBot
    from tests.util.mock_db import MockDB


def model_to_dict(obj: Base) -> dict[str, Any]:
    cls = type(obj)
    out: dict[str, Any] = {}
    for column in cls.__table__.c:
        out[column.name] = getattr(obj, column.name)  # pyrefly: ignore[explicit-any-use] # Columns can be anything

    return out


async def test_manager_load(mock_db: MockDB, mock_bot: MockBot) -> None:
    manager = PermissionManager(
        await mock_bot.build_client(MockClient, name="testconn")
    )

    assert not await manager.get_groups()
    assert not await manager.get_group_permissions("foobar")
    assert not await manager.get_group_users("foobar")
    assert not await manager.get_user_permissions("foo!bar@baz")
    assert not await manager.get_user_groups("foo!bar@baz")
    assert not await manager.group_exists("baz")
    assert not await manager.user_in_group("foo!bar@baz", "bing")

    permissions.backdoor = "*!user@host"

    assert await manager.has_perm_mask("test!user@host", "foo", False)
    assert not await manager.has_perm_mask("test!otheruser@host", "foo", False)

    user = "user!a@host.com"
    user_mask = "user!*@host??om"

    other_user = "user1!b@hosaacom"

    permissions.backdoor = None
    perm = "testperm"
    conn = await mock_bot.build_client(
        MockClient,
        name="testconn",
        config=ConnConfig(
            name="testconn",
            nick="TestBot",
            permissions={
                "admins": GroupConfig(users=[user_mask], perms=[perm])
            },
        ),
    )
    manager = PermissionManager(conn)
    assert await manager.group_exists("admins")
    assert await manager.get_groups() == ["admins"]
    assert await manager.get_user_groups(user) == ["admins"]
    assert not await manager.get_user_groups(other_user)
    assert await manager.get_group_users("admins") == [user_mask]
    assert await manager.get_group_permissions("admins") == [perm]
    assert await manager.get_user_permissions(user) == {perm}
    assert not await manager.get_user_permissions(other_user)
    assert mock_db.get_data(Group) == [(conn.name, "admins", True)]

    assert mock_db.get_data(GroupMember) == [
        (conn.name, "admins", "user!*@host??om", True)
    ]

    assert mock_db.get_data(GroupPermission) == [
        (conn.name, "admins", perm, True)
    ]
    assert await manager.get_perm_users(perm) == ["user!*@host??om"]
    assert await manager.user_in_group(user, "admins")
    assert not await manager.user_in_group(other_user, "admins")
    assert await manager.has_perm_mask(user, perm)

    assert await manager.remove_group_user("admins", user) == [user_mask]

    assert "admins" not in await manager.get_user_groups(user)
    assert user_mask not in await manager.get_group_users("admins")
    assert perm not in await manager.get_user_permissions(user)
    assert not await manager.has_perm_mask(user, perm)
    assert not await manager.user_in_group(user, "admins")


async def test_add_user_to_group(mock_bot: MockBot) -> None:
    manager = PermissionManager(
        await mock_bot.build_client(MockClient, name="testconn")
    )
    await manager.add_user_to_group("*!*@host", "admins")
    await manager.add_user_to_group("*!*@mask", "admins")
    assert await manager.user_in_group("user!name@host", "admins")
    assert await manager.user_in_group("otheruser!name@mask", "admins")
    await manager.add_user_to_group("*!*@mask", "admins")
    assert len(await manager.get_group_users("admins")) == 2


async def test_db(mock_db: MockDB, mock_bot: MockBot) -> None:
    session = mock_db.session()

    mock_db.create_table(Group)
    mock_db.create_table(GroupMember)
    mock_db.create_table(GroupPermission)

    conn = await mock_bot.build_client(MockClient, name="testconn")

    perm = "bar"
    group = Group(name="foo", connection=conn.name)

    group.perms.append(GroupPermission(name=perm))
    group.members.append(GroupMember(mask="thing"))

    group1 = Group(name="foo1", connection=conn.name)

    group1.perms.append(GroupPermission(name=perm))
    group1.members.append(GroupMember(mask="thing1"))

    session.add(group)
    session.add(group1)

    session.commit()

    assert mock_db.get_data(Group) == [
        (conn.name, "foo", False),
        (conn.name, "foo1", False),
    ]

    assert mock_db.get_data(GroupMember) == [
        (conn.name, "foo", "thing", False),
        (conn.name, "foo1", "thing1", False),
    ]

    assert mock_db.get_data(GroupPermission) == [
        (conn.name, "foo", "bar", False),
        (conn.name, "foo1", "bar", False),
    ]

    res = (
        session.query(GroupMember.mask)
        .filter(
            GroupMember.group_id.in_(
                session.query(GroupPermission.group_id).filter(
                    GroupPermission.name == perm
                )
            )
        )
        .all()
    )

    assert res == [("thing",), ("thing1",)]

    conn = await mock_bot.build_client(
        MockClient,
        config=ConnConfig(
            name="testconn",
            nick="TestBot",
            permissions={
                "admins": GroupConfig(users=["a", "d"], perms=["foo"]),
                "foo": GroupConfig(
                    users=["b", "c", "thing"], perms=["bar", "baz"]
                ),
            },
        ),
    )
    manager = conn.permissions

    assert mock_db.get_data(Group) == [
        (conn.name, "foo", True),
        (conn.name, "foo1", False),
        (conn.name, "admins", True),
    ]

    assert mock_db.get_data(GroupMember) == [
        (conn.name, "foo", "thing", True),
        (conn.name, "foo1", "thing1", False),
        (conn.name, "admins", "a", True),
        (conn.name, "admins", "d", True),
        (conn.name, "foo", "b", True),
        (conn.name, "foo", "c", True),
    ]

    assert mock_db.get_data(GroupPermission) == [
        (conn.name, "foo", "bar", True),
        (conn.name, "foo1", "bar", False),
        (conn.name, "admins", "foo", True),
        (conn.name, "foo", "baz", True),
    ]

    assert await manager.has_perm_mask("a", "foo", notice=False)
    assert not await manager.has_perm_mask("b", "foo", notice=False)
    assert not await manager.has_perm_mask("b", "foo", notice=True)


async def test_db_config_merge(mock_db: MockDB, mock_bot: MockBot) -> None:
    session = mock_db.session()

    group_table = cast("Table", Group.__table__)
    group_member_table = cast("Table", GroupMember.__table__)
    permission_table = cast("Table", GroupPermission.__table__)

    mock_db.create_table(group_table)
    mock_db.create_table(group_member_table)
    mock_db.create_table(permission_table)

    conn = await mock_bot.build_client(MockClient, name="testconn")

    perm = "bar"
    group = Group(name="foo", connection=conn.name)

    group.perms.append(GroupPermission(name=perm))
    group.members.append(GroupMember(mask="thing"))

    group1 = Group(name="foo1", connection=conn.name)

    group1.perms.append(GroupPermission(name=perm))
    group1.members.append(GroupMember(mask="thing1"))

    session.add(group)
    session.add(group1)

    session.commit()

    assert mock_db.get_data(group_table) == [
        (conn.name, "foo", False),
        (conn.name, "foo1", False),
    ]

    assert mock_db.get_data(group_member_table) == [
        (conn.name, "foo", "thing", False),
        (conn.name, "foo1", "thing1", False),
    ]

    assert mock_db.get_data(permission_table) == [
        (conn.name, "foo", "bar", False),
        (conn.name, "foo1", "bar", False),
    ]

    conn = await mock_bot.build_client(
        MockClient,
        name="testconn",
        config=ConnConfig(
            name="testconn",
            nick="TestBot",
            permissions={
                "admins": GroupConfig(users=["a", "d"], perms=["foo"]),
                "foo": GroupConfig(
                    users=["b", "c", "thing"], perms=["bar", "baz"]
                ),
            },
        ),
    )

    manager = PermissionManager(conn)

    assert mock_db.get_data(group_table) == [
        (conn.name, "foo", True),
        (conn.name, "foo1", False),
        (conn.name, "admins", True),
    ]

    assert mock_db.get_data(group_member_table) == [
        (conn.name, "foo", "thing", True),
        (conn.name, "foo1", "thing1", False),
        (conn.name, "admins", "a", True),
        (conn.name, "admins", "d", True),
        (conn.name, "foo", "b", True),
        (conn.name, "foo", "c", True),
    ]

    assert mock_db.get_data(permission_table) == [
        (conn.name, "foo", "bar", True),
        (conn.name, "foo1", "bar", False),
        (conn.name, "admins", "foo", True),
        (conn.name, "foo", "baz", True),
    ]

    perm_config = conn.config.permissions
    perm_config["foo"].perms.pop()
    perm_config["foo"].perms.append("test")
    perm_config["foo"].users.pop()
    perm_config.pop("admins")

    await manager.reload()

    assert mock_db.get_data(group_table) == [
        (conn.name, "foo", True),
        (conn.name, "foo1", False),
    ]

    assert mock_db.get_data(group_member_table) == [
        (conn.name, "foo1", "thing1", False),
        (conn.name, "foo", "b", True),
        (conn.name, "foo", "c", True),
    ]

    assert mock_db.get_data(permission_table) == [
        (conn.name, "foo", "bar", True),
        (conn.name, "foo1", "bar", False),
        (conn.name, "foo", "test", True),
    ]

    assert await manager.remove_group_user("other", "test") == []

    assert await manager.remove_group_user("foo", "missing") == []


@pytest.fixture
def setup_db(mock_db: MockDB) -> MockDB:
    mock_db.create_table(Group)
    mock_db.create_table(GroupMember)
    mock_db.create_table(GroupPermission)
    return mock_db


@pytest.fixture
def other_conn_group(setup_db: MockDB) -> None:
    """Add a group which belongs to a different connection."""
    setup_db.add(
        Group(
            connection="otherconn",
            name="foo",
            members=[GroupMember(mask="nick!user@host", config=True)],
            perms=[GroupPermission(name="perm1", config=True)],
            config=True,
        )
    )


@pytest.fixture
def perm_groups(setup_db: MockDB) -> None:
    setup_db.add_all(
        [
            Group(
                connection="testconn",
                name="foo",
                members=[GroupMember(mask="a!b@c"), GroupMember(mask="*!*@d")],
                perms=[GroupPermission(name="perm1")],
            ),
            Group(
                connection="testconn",
                name="bar",
                members=[GroupMember(mask="e!f@g")],
                perms=[
                    GroupPermission(name="perm1"),
                    GroupPermission(name="perm2"),
                ],
            ),
        ]
    )


class TestGroupHasPerm:
    @pytest.mark.parametrize(
        ("perm", "result"), [("perm1", True), ("PERM2", True), ("perm3", False)]
    )
    def test_perms(self, perm: str, result: bool) -> None:
        group = Group(
            connection="testconn",
            name="foo",
            perms=[
                GroupPermission(name="perm1"),
                GroupPermission(name="perm2"),
            ],
        )
        assert group.has_perm(perm) is result

    def test_no_perms(self) -> None:
        group = Group(connection="testconn", name="foo")
        assert not group.has_perm("perm1")


class TestReload:
    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        """Reloading must not prune another connection's config permissions."""
        conn = await mock_bot.build_client(MockClient, name="testconn")
        await conn.permissions.reload()

        assert mock_db.get_data(Group) == [("otherconn", "foo", True)]
        assert mock_db.get_data(GroupMember) == [
            ("otherconn", "foo", "nick!user@host", True)
        ]
        assert mock_db.get_data(GroupPermission) == [
            ("otherconn", "foo", "perm1", True)
        ]

    async def test_mixed_case(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(
            MockClient,
            name="TestConn",
            config=ConnConfig(
                name="TestConn",
                nick="TestBot",
                permissions={
                    "Admins": GroupConfig(
                        users=["Nick!*@Host"], perms=["Perm1"]
                    )
                },
            ),
        )
        manager = conn.permissions
        await manager.reload()

        assert await manager.get_groups() == ["admins"]
        assert await manager.get_group_users("ADMINS") == ["nick!*@host"]
        assert await manager.get_group_permissions("ADMINS") == ["perm1"]
        assert await manager.user_in_group("NICK!user@HOST", "Admins")
        assert await manager.has_perm_mask("NICK!user@HOST", "PERM1")

    async def test_dont_delete_non_empty_group(
        self, mock_bot: MockBot, setup_db: MockDB
    ) -> None:
        setup_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="config_only_group",
                    config=True,
                    members=[
                        GroupMember(mask="a!b@c", config=True),
                        GroupMember(mask="*!*@d", config=True),
                    ],
                    perms=[GroupPermission(name="perm1", config=True)],
                ),
                Group(
                    connection="testconn",
                    name="non_config_group",
                    members=[GroupMember(mask="e!f@g", config=True)],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                    ],
                ),
                Group(
                    connection="testconn",
                    name="config_group_remove_non_empty",
                    config=True,
                    members=[GroupMember(mask="e!f@g", config=True)],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2", config=True),
                    ],
                ),
            ]
        )
        conn = await mock_bot.build_client(
            MockClient,
            name="TestConn",
            config=ConnConfig(
                name="TestConn",
                nick="TestBot",
                permissions={
                    "Admins": GroupConfig(
                        users=["Nick!*@Host"], perms=["Perm1"]
                    )
                },
            ),
        )
        manager = conn.permissions
        await manager.reload()

        assert await manager.get_groups() == [
            "admins",
            "config_group_remove_non_empty",
            "non_config_group",
        ]
        assert await manager.get_group_users("ADMINS") == ["nick!*@host"]
        assert await manager.get_group_permissions("ADMINS") == ["perm1"]
        assert await manager.user_in_group("NICK!user@HOST", "Admins")
        assert await manager.has_perm_mask("NICK!user@HOST", "PERM1")


class TestHasPermMask:
    @pytest.mark.parametrize("notice", [True, False])
    async def test_log(
        self,
        mock_bot: MockBot,
        caplog_bot: CloudBotLogCaptureFixture,
        notice: bool,
    ) -> None:
        conn = await mock_bot.build_client(
            MockClient,
            name="testconn",
            config=ConnConfig(
                name="testconn",
                nick="TestBot",
                permissions={
                    "admins": GroupConfig(users=["nick!*@*"], perms=["perm1"])
                },
            ),
        )
        caplog_bot.clear()

        assert await conn.permissions.has_perm_mask(
            "nick!user@host", "perm1", notice=notice
        )
        message = (
            "[testconn|permissions] Allowed user nick!user@host access to perm1"
        )
        assert (message in caplog_bot.messages) is notice

    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert not await conn.permissions.has_perm_mask(
            "nick!user@host", "perm1"
        )


class TestGetPermUsers:
    @pytest.mark.usefixtures("perm_groups")
    @pytest.mark.parametrize(
        ("perm", "users"),
        [
            ("PERM1", ["*!*@d", "a!b@c", "e!f@g"]),
            ("perm2", ["e!f@g"]),
            ("perm3", []),
        ],
    )
    async def test_users(
        self, mock_bot: MockBot, perm: str, users: list[str]
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert sorted(await conn.permissions.get_perm_users(perm)) == users

    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert await conn.permissions.get_perm_users("perm1") == []


class TestGetPermGroups:
    @pytest.mark.usefixtures("perm_groups")
    @pytest.mark.parametrize(
        ("perm", "groups"),
        [("PERM1", ["bar", "foo"]), ("perm2", ["bar"]), ("perm3", [])],
    )
    async def test_groups(
        self, mock_bot: MockBot, perm: str, groups: list[str]
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert sorted(await conn.permissions.get_perm_groups(perm)) == groups

    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert await conn.permissions.get_perm_groups("perm1") == []


class TestGetGroups:
    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert await conn.permissions.get_groups() == []


class TestAddGroup:
    async def test_new_group(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        await conn.permissions.add_group("Foo")
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]

    async def test_existing_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        await conn.permissions.add_group("foo")
        await conn.permissions.add_group("foo")
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]

    async def test_no_check_new_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        await conn.permissions.add_group("foo", check_first=False)
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]

    async def test_no_check_existing_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        await conn.permissions.add_group("foo")
        with pytest.raises(IntegrityError):
            await conn.permissions.add_group("foo", check_first=False)

        assert mock_db.get_data(Group) == [("testconn", "foo", False)]

    async def test_no_check_existing_group_mixed_case(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        await conn.permissions.add_group("FoO")
        with pytest.raises(IntegrityError):
            await conn.permissions.add_group("fOO", check_first=False)

        assert mock_db.get_data(Group) == [("testconn", "foo", False)]


class TestGroupExists:
    @pytest.mark.usefixtures("perm_groups")
    async def test_mixed_case(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert await conn.permissions.group_exists("FoO")

    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert not await conn.permissions.group_exists("foo")


class TestUserInGroup:
    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(self, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert not await conn.permissions.user_in_group("nick!user@host", "foo")


class TestRemoveGroupUser:
    @pytest.mark.usefixtures("other_conn_group")
    async def test_other_connection(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert (
            await conn.permissions.remove_group_user("foo", "nick!user@host")
            == []
        )
        assert mock_db.get_data(GroupMember) == [
            ("otherconn", "foo", "nick!user@host", True)
        ]


class TestAddUserToGroup:
    async def test_new_group(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert await conn.permissions.add_user_to_group("*!*@host", "Foo")
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "*!*@host", False)
        ]

    async def test_mixed_case_mask(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert await conn.permissions.add_user_to_group("*!*@HOst", "Foo")
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "*!*@host", False)
        ]

    async def test_already_matched(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        conn = await mock_bot.build_client(MockClient, name="testconn")
        assert await conn.permissions.add_user_to_group("*!*@host", "foo")
        assert not await conn.permissions.add_user_to_group(
            "user!name@host", "foo"
        )
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "*!*@host", False)
        ]


class TestAnyConnection:
    """Rows from before connections were stored have an empty connection, and apply to all of them"""

    user: Final = "old!user@host"
    mask: Final = "old!*@*"

    @staticmethod
    async def make_manager(
        mock_bot: MockBot, name: str = "net", users: list[str] | None = None
    ) -> PermissionManager:
        config = ConnConfig(
            name=name,
            nick="bot",
            permissions={
                "admins": GroupConfig(users=users or [], perms=["botcontrol"])
            },
        )
        conn = await mock_bot.build_client(MockClient, name=name, config=config)
        return conn.permissions

    @pytest.fixture(autouse=True)
    async def old_rows(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        # Create the tables
        await mock_bot.create_core_tables()
        mock_db.add(
            Group(
                connection="",
                name="admins",
                members=[GroupMember(mask=self.mask)],
            )
        )
        mock_db.add(
            Group(
                connection="",
                name="old",
                members=[GroupMember(mask=self.mask)],
                perms=[GroupPermission(name="ignore")],
            )
        )

    @pytest.mark.parametrize("name", ["net", "other"])
    async def test_lookups(self, mock_bot: MockBot, name: str) -> None:
        manager = await self.make_manager(mock_bot, name, ["new!*@*"])
        user = self.user
        assert sorted(await manager.get_groups()) == ["admins", "old"]
        assert sorted(await manager.get_user_groups(user)) == ["admins", "old"]
        assert await manager.group_exists("Old")
        assert await manager.user_in_group(user, "admins")
        assert await manager.get_group_permissions("old") == ["ignore"]
        assert sorted(await manager.get_group_users("admins")) == [
            "new!*@*",
            self.mask,
        ]
        assert await manager.get_perm_groups("ignore") == ["old"]
        # This is granted by the group from the config
        assert await manager.get_user_permissions(user) == {
            "botcontrol",
            "ignore",
        }
        assert sorted(await manager.get_perm_users("botcontrol")) == [
            "new!*@*",
            self.mask,
        ]

    async def test_no_duplicates(self, mock_bot: MockBot) -> None:
        manager = await self.make_manager(mock_bot, users=[self.mask])
        assert await manager.get_group_users("admins") == [self.mask]
        assert await manager.get_perm_users("botcontrol") == [self.mask]
        assert await manager.remove_group_user("admins", self.user) == [
            self.mask
        ]

    async def test_remove_user(self, mock_bot: MockBot) -> None:
        """Removing a user must remove their access everywhere it came from an old row"""
        manager = await self.make_manager(mock_bot)
        other = await self.make_manager(mock_bot, "other")
        assert await manager.has_perm_mask(self.user, "botcontrol")
        assert await manager.remove_group_user("admins", self.user) == [
            self.mask
        ]
        assert not await manager.has_perm_mask(self.user, "botcontrol")
        assert not await other.has_perm_mask(self.user, "botcontrol")

    async def test_add_user(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        """New users are only added to the group for the connection"""
        manager = await self.make_manager(mock_bot)
        other = await self.make_manager(mock_bot, "other")
        assert not await manager.add_user_to_group(self.user, "old")
        assert await manager.add_user_to_group("new!*@*", "old")
        assert ("net", "old", "new!*@*", False) in mock_db.get_data(GroupMember)
        assert await manager.get_user_permissions("new!a@b") == {"ignore"}
        assert await other.get_user_permissions("new!a@b") == set()


class TestSyncMethods:
    """Test the blocking versions of the methods, which are used by threaded hooks"""

    @staticmethod
    async def make_manager(mock_bot: MockBot) -> PermissionManager:
        return PermissionManager(
            await mock_bot.build_client(MockClient, name="testconn")
        )

    async def test_lookups(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        manager = await self.make_manager(mock_bot)
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                perms=[GroupPermission(name="bar")],
                members=[GroupMember(mask="user!*@*")],
            )
        )
        user = "user!a@host"

        def run() -> None:
            assert manager.get_groups_sync() == ["foo"]
            assert manager.group_exists_sync("foo")
            assert manager.get_group_permissions_sync("foo") == ["bar"]
            assert manager.get_group_users_sync("foo") == ["user!*@*"]
            assert manager.get_user_permissions_sync(user) == {"bar"}
            assert manager.get_user_groups_sync(user) == ["foo"]
            assert manager.get_perm_users_sync("bar") == ["user!*@*"]
            assert manager.user_in_group_sync(user, "foo")
            assert manager.has_perm_mask_sync(user, "bar", notice=False)
            assert not manager.has_perm_mask_sync(user, "baz", notice=False)

        await anyio.to_thread.run_sync(run)

    async def test_changes(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        manager = await self.make_manager(mock_bot)
        mask = "user!*@*"

        await anyio.to_thread.run_sync(manager.add_group_sync, "foo")
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]

        assert await anyio.to_thread.run_sync(
            manager.add_user_to_group_sync, mask, "foo"
        )
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", mask, False)
        ]
        mock_db.session.remove()

        assert await anyio.to_thread.run_sync(
            manager.remove_group_user_sync, "foo", "user!a@host"
        ) == [mask]
        assert mock_db.get_data(GroupMember) == []

    async def test_use_on_loop_errors(self, mock_bot: MockBot) -> None:
        manager = await self.make_manager(mock_bot)
        with pytest.raises(RuntimeError, match="from the event loop"):
            manager.get_groups_sync()
