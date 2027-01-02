from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from pydantic import ValidationError

from cloudbot.config import CloudBotConfig
from cloudbot.event import CommandEvent, Event
from cloudbot.hook import CommandFuncHook, CommandReturn
from cloudbot.permissions import (
    Group,
    GroupMember,
    GroupPermission,
    PermissionManager,
)
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import CommandHook
from cloudbot.util import async_util
from plugins import admin_bot
from tests.util import HookResult, wrap_hook_response_async
from tests.util.mock_conn import MockClient
from tests.util.mock_irc_client import MockIrcClient
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from collections.abc import Callable

    import sqlalchemy.orm as sa_orm
    from sqlalchemy import Table

    from tests.util.mock_bot import MockBot
    from tests.util.mock_db import MockDB


@pytest.mark.parametrize(
    ("chan", "text", "result"),
    [("#foo", "bar", ("#foo", "bar")), ("#foo", "#bar baz", ("#bar", "baz"))],
)
def test_get_chan(chan, text: str, result) -> None:
    assert admin_bot.get_chan(chan, text) == result


@pytest.mark.parametrize(
    ("text", "chan", "out"),
    [
        ("foo", "#bar", ["foo"]),
        ("", "#bar", ["#bar"]),
        ("foo baz", "#bar", ["foo", "baz"]),
    ],
)
def test_parse_targets(text: str, chan, out) -> None:
    assert admin_bot.parse_targets(text, chan) == out


class TestRehash:
    async def test_success(self) -> None:
        mock_bot = MagicMock(reload_config=AsyncMock())
        reply = MagicMock()
        res = await admin_bot.rehash_config(mock_bot, reply)
        assert res == "Config reloaded."
        assert mock_bot.mock_calls == [call.reload_config()]
        assert reply.mock_calls == []

    @pytest.mark.parametrize(
        ("error", "message"),
        [
            (
                FileNotFoundError(2, "No such file", "/secret/config.json"),
                "Config file not found",
            ),
            (
                PermissionError(13, "Permission denied", "/secret/config.json"),
                "Permission denied",
            ),
            (ValueError("secret"), "ValueError"),
        ],
    )
    async def test_error(self, error: Exception, message: str) -> None:
        mock_bot = MagicMock(reload_config=AsyncMock(side_effect=error))
        reply = MagicMock()
        with pytest.raises(type(error)):
            await admin_bot.rehash_config(mock_bot, reply)

        assert reply.mock_calls == [call(f"Error reloading config: {message}")]

    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("", "Invalid JSON: EOF while parsing a value at line 1 column 0"),
            (
                '{"thread_count": "secret"}',
                "thread_count: Input should be a valid integer, unable to parse string as an integer",
            ),
            (
                '{"api_keys": {"foo": ["secret"]}, "database": ["secret"]}',
                "api_keys.foo: Input should be a valid string (and 1 more)",
            ),
        ],
    )
    async def test_invalid_config(self, text: str, message: str) -> None:
        async def reload_config() -> None:
            CloudBotConfig.model_validate_json(text)

        mock_bot = MagicMock(reload_config=reload_config)
        reply = MagicMock()
        with pytest.raises(ValidationError):
            await admin_bot.rehash_config(mock_bot, reply)

        assert reply.mock_calls == [call(f"Error reloading config: {message}")]


@pytest.mark.parametrize(
    ("input_text", "chan", "key"),
    [
        ("#channel key", "#channel", "key"),
        ("channel key", "#channel", "key"),
        ("#channel", "#channel", None),
        ("channel", "#channel", None),
    ],
)
async def test_join(
    input_text: str, chan: str, key: str | None, mock_bot: MockBot
) -> None:
    conn = await mock_bot.build_client(MockClient)

    event = CommandEvent(
        text=input_text,
        cmd_prefix=".",
        triggered_command="join",
        hook=MagicMock(),
        base_event=Event(
            bot=conn.bot,
            conn=conn,
            channel="#foo",
            nick="foobaruser",
            hook=MagicMock(),
        ),
    )

    res = await wrap_hook_response_async(admin_bot.join, event)
    assert res == [
        ("notice_or_pm", ("foobaruser", f"Attempting to join {chan}..."))
    ]

    assert conn.mock_calls == [
        (
            "admin_log",
            (f"foobaruser used JOIN to make me join {chan}.",),
            {"console": True},
        ),
        ("join", (chan, key), {}),
    ]


async def test_me(mock_bot: MockBot) -> None:
    conn = await mock_bot.build_client(MockIrcClient)
    hook = MagicMock(required_args=[])
    event = CommandEvent(
        text="do thing",
        cmd_prefix=".",
        triggered_command="me",
        hook=hook,
        base_event=Event(
            conn=conn, bot=mock_bot, hook=hook, channel="#foo", nick="bar"
        ),
    )

    res = await wrap_hook_response_async(admin_bot.me, event)
    assert res == []

    assert conn.mock_calls == [
        (
            "admin_log",
            ('bar used ME to make me ACT "do thing" in #foo.', True),
            {},
        ),
        ("ctcp", ("#foo", "ACTION", "do thing"), {}),
    ]


async def test_remove_permission_user(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    conn = await mock_bot.build_client(MockClient, nick="testconn")

    session = mock_db.session()

    group_table = cast("Table", Group.__table__)
    group_member_table = cast("Table", GroupMember.__table__)
    permission_table = cast("Table", GroupPermission.__table__)

    manager = PermissionManager(conn)
    conn.permissions = manager
    perm = "bar"
    group = Group(
        name="foo",
        connection=conn.name,
        perms=[GroupPermission(name=perm)],
        members=[GroupMember(mask="thing")],
    )

    group1 = Group(
        name="foo1",
        connection=conn.name,
        perms=[GroupPermission(name=perm)],
        members=[GroupMember(mask="thing1")],
    )

    session.add(group)
    session.add(group1)

    session.commit()
    hook = MagicMock()
    event = CommandEvent(
        text="thing1",
        cmd_prefix=".",
        triggered_command="deluser",
        hook=hook,
        base_event=Event(
            conn=conn, bot=mock_bot, channel="#foo", nick="foo", hook=hook
        ),
    )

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

    assert await wrap_hook_response_async(
        admin_bot.remove_permission_user, event
    ) == [("message", ("#foo", "(foo) Removed thing1 from foo1"))]
    assert conn.mock_calls == [
        call.admin_log(
            "foo used deluser remove thing1 from foo1.", console=True
        )
    ]

    assert mock_db.get_data(group_table) == [
        (conn.name, "foo", False),
        (conn.name, "foo1", False),
    ]

    assert mock_db.get_data(group_member_table) == [
        (conn.name, "foo", "thing", False)
    ]

    assert mock_db.get_data(permission_table) == [
        (conn.name, "foo", "bar", False),
        (conn.name, "foo1", "bar", False),
    ]


async def test_remove_permission_user_too_many_args(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    conn = await mock_bot.build_client(MockClient, nick="testconn")

    session = mock_db.session()

    group_table = cast("Table", Group.__table__)
    group_member_table = cast("Table", GroupMember.__table__)
    permission_table = cast("Table", GroupPermission.__table__)

    manager = PermissionManager(conn)
    conn.permissions = manager
    perm = "bar"
    group = Group(
        name="foo",
        connection=conn.name,
        perms=[GroupPermission(name=perm)],
        members=[GroupMember(mask="thing")],
    )

    group1 = Group(
        name="foo1",
        connection=conn.name,
        perms=[GroupPermission(name=perm)],
        members=[GroupMember(mask="thing1")],
    )

    session.add(group)
    session.add(group1)

    session.commit()
    event = MagicMock()
    event.conn = conn
    event.nick = "foo"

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

    admin_bot.remove_permission_user("thing1 a b c", event, conn)

    assert event.mock_calls == [call.notice("Too many arguments")]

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


async def test_remove_permission_user_too_few_args(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    conn = await mock_bot.build_client(MockClient, nick="testconn")

    session = mock_db.session()

    group_table = cast("Table", Group.__table__)
    group_member_table = cast("Table", GroupMember.__table__)
    permission_table = cast("Table", GroupPermission.__table__)

    manager = PermissionManager(conn)
    conn.permissions = manager
    perm = "bar"
    group = Group(
        name="foo",
        connection=conn.name,
        perms=[GroupPermission(name=perm)],
        members=[GroupMember(mask="thing")],
    )

    group1 = Group(
        name="foo1",
        connection=conn.name,
        perms=[GroupPermission(name=perm)],
        members=[GroupMember(mask="thing1")],
    )

    session.add(group)
    session.add(group1)

    session.commit()
    event = MagicMock()
    event.conn = conn
    event.nick = "foo"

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

    admin_bot.remove_permission_user("", event, conn)

    assert event.mock_calls == [call.notice("Not enough arguments")]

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


async def test_get_permission_groups(
    mock_db: MockDB, mock_bot: MockBot
) -> None:
    conn = await mock_bot.build_client(
        MockClient, name="testconn", nick="testconn"
    )
    conn_name = conn.name

    session: sa_orm.Session = mock_db.session()

    session.add_all(
        [
            Group(connection=conn_name, name="foo"),
            Group(connection=conn_name, name="bar"),
            Group(connection=conn_name, name="baz"),
        ]
    )
    session.commit()
    await conn.permissions.reload()
    cmd_event = CommandEvent(
        text="",
        cmd_prefix=".",
        triggered_command="groups",
        hook=MagicMock(),
        base_event=Event(
            conn=conn,
            bot=conn.bot,
            channel="#foo",
            nick="foobar",
            hook=MagicMock(),
        ),
    )
    assert await wrap_hook_response_async(
        admin_bot.get_permission_groups, cmd_event
    ) == [("return", "Valid groups: ['bar', 'baz', 'foo']")]
    assert conn.mock_calls == []


class CommandTest:
    async def run_command_hook(
        self,
        mock_bot: MockBot,
        hook_func: Callable[..., CommandReturn],
        text: str,
        *,
        has_perm_return: bool = True,
    ) -> tuple[
        list[HookResult], list[tuple[str, tuple[Any, ...], dict[str, Any]]]
    ]:
        conn = await mock_bot.build_client(
            MockClient, name="testconn", nick="testconn"
        )
        plugin = Plugin("", "", "", MockModule(func=hook_func))
        func_hook = CommandFuncHook(hook_func)
        func_hook.add_hook([hook_func.__name__], {})
        hook = CommandHook(plugin, func_hook)
        event = Event(
            hook=hook,
            bot=mock_bot,
            conn=conn,
            channel="#chan",
            nick="nick",
            user="user",
            host="host",
            mask="nick!user@host",
        )

        cmd_event = CommandEvent(
            base_event=event,
            text=text,
            triggered_command=hook.name,
            cmd_prefix=".",
            hook=hook,
        )

        with patch.object(cmd_event, "has_permission") as mocked:
            mocked.return_value = has_perm_return
            if async_util.iscoroutinefunction(hook_func):
                out = await wrap_hook_response_async(hook_func, cmd_event)
            else:
                out = await wrap_hook_response_async(hook_func, cmd_event)

        return out, conn.mock_calls


class TestGetGroupPermissions:
    async def test_perms(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(
            MockClient, name="testconn", nick="testconn"
        )
        conn_name = conn.name

        session: sa_orm.Session = mock_db.session()

        session.add_all(
            [
                Group(
                    connection=conn_name,
                    name="foo",
                    members=[],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                        GroupPermission(name="perm3"),
                    ],
                ),
                Group(
                    connection=conn_name,
                    name="bar",
                    members=[],
                    perms=[
                        GroupPermission(name="perm4"),
                        GroupPermission(name="perm2"),
                        GroupPermission(name="perm5"),
                    ],
                ),
                Group(
                    connection=conn_name,
                    name="baz",
                    members=[],
                    perms=[
                        GroupPermission(name="perm6"),
                        GroupPermission(name="perm7"),
                        GroupPermission(name="perm1"),
                    ],
                ),
            ]
        )
        session.commit()
        await conn.permissions.reload()
        cmd_event = CommandEvent(
            text="foo",
            cmd_prefix=".",
            triggered_command="gperms",
            hook=MagicMock(),
            base_event=Event(
                conn=conn,
                bot=conn.bot,
                channel="#foo",
                nick="foobar",
                hook=MagicMock(),
            ),
        )
        assert await wrap_hook_response_async(
            admin_bot.get_group_permissions, cmd_event
        ) == [
            ("return", "Group foo has permissions ['perm1', 'perm2', 'perm3']")
        ]
        assert conn.mock_calls == []

    async def test_no_perms(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(
            MockClient, name="testconn", nick="testconn"
        )
        conn_name = conn.name

        session: sa_orm.Session = mock_db.session()

        session.add_all(
            [Group(connection=conn_name, name="foo", members=[], perms=[])]
        )
        session.commit()
        await conn.permissions.reload()
        cmd_event = CommandEvent(
            text="foo",
            cmd_prefix=".",
            triggered_command="gperms",
            hook=MagicMock(),
            base_event=Event(
                conn=conn,
                bot=conn.bot,
                channel="#foo",
                nick="foobar",
                hook=MagicMock(),
            ),
        )
        assert await wrap_hook_response_async(
            admin_bot.get_group_permissions, cmd_event
        ) == [("return", "Group foo exists, but has no permissions")]
        assert conn.mock_calls == []

    async def test_no_group(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(
            MockClient, name="testconn", nick="testconn"
        )
        conn_name = conn.name

        session: sa_orm.Session = mock_db.session()

        session.add_all(
            [Group(connection=conn_name, name="bar", members=[], perms=[])]
        )
        session.commit()
        await conn.permissions.reload()
        cmd_event = CommandEvent(
            text="foo",
            cmd_prefix=".",
            triggered_command="gperms",
            hook=MagicMock(),
            base_event=Event(
                conn=conn,
                bot=conn.bot,
                channel="#foo",
                nick="foobar",
                hook=MagicMock(),
            ),
        )
        assert await wrap_hook_response_async(
            admin_bot.get_group_permissions, cmd_event
        ) == [("notice_or_pm", ("foobar", "Unknown group 'foo'"))]
        assert conn.mock_calls == []


class TestGetGroupUsers:
    async def test_users(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(
            MockClient, name="testconn", nick="testconn"
        )
        conn_name = conn.name

        session: sa_orm.Session = mock_db.session()

        session.add_all(
            [
                Group(
                    connection=conn_name,
                    name="foo",
                    members=[
                        GroupMember(mask="a!b@c"),
                        GroupMember(mask="user!name@host"),
                    ],
                    perms=[],
                ),
                Group(
                    connection=conn_name,
                    name="bar",
                    members=[GroupMember(mask="user1!name1@host")],
                    perms=[],
                ),
                Group(
                    connection=conn_name,
                    name="baz",
                    members=[GroupMember(mask="user2!name@host")],
                    perms=[
                        GroupPermission(name="perm6"),
                        GroupPermission(name="perm7"),
                        GroupPermission(name="perm1"),
                    ],
                ),
            ]
        )
        session.commit()
        await conn.permissions.reload()
        cmd_event = CommandEvent(
            text="foo",
            cmd_prefix=".",
            triggered_command="gusers",
            hook=MagicMock(),
            base_event=Event(
                conn=conn,
                bot=conn.bot,
                channel="#foo",
                nick="foobar",
                hook=MagicMock(),
            ),
        )
        assert await wrap_hook_response_async(
            admin_bot.get_group_users, cmd_event
        ) == [("return", "Group foo has members: ['a!b@c', 'user!name@host']")]
        assert conn.mock_calls == []

    async def test_no_users(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(
            MockClient, name="testconn", nick="testconn"
        )
        conn_name = conn.name

        session: sa_orm.Session = mock_db.session()

        session.add_all(
            [Group(connection=conn_name, name="foo", members=[], perms=[])]
        )
        session.commit()
        await conn.permissions.reload()
        cmd_event = CommandEvent(
            text="foo",
            cmd_prefix=".",
            triggered_command="gusers",
            hook=MagicMock(),
            base_event=Event(
                conn=conn,
                bot=conn.bot,
                channel="#foo",
                nick="foobar",
                hook=MagicMock(),
            ),
        )
        assert await wrap_hook_response_async(
            admin_bot.get_group_users, cmd_event
        ) == [("return", "Group foo exists, but has no members")]
        assert conn.mock_calls == []

    async def test_no_group(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        conn = await mock_bot.build_client(
            MockClient, name="testconn", nick="testconn"
        )
        conn_name = conn.name

        session: sa_orm.Session = mock_db.session()

        session.add_all(
            [Group(connection=conn_name, name="bar", members=[], perms=[])]
        )
        session.commit()
        await conn.permissions.reload()
        cmd_event = CommandEvent(
            text="foo",
            cmd_prefix=".",
            triggered_command="gusers",
            hook=MagicMock(),
            base_event=Event(
                conn=conn,
                bot=conn.bot,
                channel="#foo",
                nick="foobar",
                hook=MagicMock(),
            ),
        )
        assert await wrap_hook_response_async(
            admin_bot.get_group_users, cmd_event
        ) == [("notice_or_pm", ("foobar", "Unknown group 'foo'"))]
        assert conn.mock_calls == []


@pytest.fixture
def setup_db(mock_db: MockDB) -> None:
    mock_db.create_table(Group)
    mock_db.create_table(GroupMember)
    mock_db.create_table(GroupPermission)


@pytest.mark.usefixtures("setup_db")
class TestGetUserPermissions(CommandTest):
    async def test_self_multi_groups(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[
                        GroupMember(mask="a!b@c"),
                        GroupMember(mask="nick!*@*"),
                    ],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                    ],
                ),
                Group(
                    connection="testconn",
                    name="bar",
                    members=[GroupMember(mask="*!*@host")],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm3"),
                    ],
                ),
                Group(
                    connection="testconn",
                    name="baz",
                    members=[GroupMember(mask="nick*!name@host")],
                    perms=[
                        GroupPermission(name="perm6"),
                        GroupPermission(name="perm7"),
                        GroupPermission(name="perm1"),
                    ],
                ),
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_permissions, ""
        ) == (
            [
                (
                    "return",
                    "User nick!user@host has permissions: {'perm2', 'perm3', 'perm1'}",
                )
            ],
            [],
        )

    async def test_self_single_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[
                        GroupMember(mask="a!b@c"),
                        GroupMember(mask="nick!*@*"),
                    ],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                    ],
                )
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_permissions, ""
        ) == (
            [
                (
                    "return",
                    "User nick!user@host has permissions: {'perm2', 'perm1'}",
                )
            ],
            [],
        )

    async def test_self_no_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[
                        GroupMember(mask="a!b@c"),
                        GroupMember(mask="foobar!*@*"),
                    ],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                    ],
                )
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_permissions, ""
        ) == (
            [("return", "User nick!user@host has no elevated permissions")],
            [],
        )

    async def test_other_no_perm(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[
                        GroupMember(mask="a!b@c"),
                        GroupMember(mask="foobar!*@*"),
                    ],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                    ],
                )
            ]
        )
        assert await self.run_command_hook(
            mock_bot,
            admin_bot.get_user_permissions,
            "other!user@host",
            has_perm_return=False,
        ) == (
            [
                (
                    "notice_or_pm",
                    (
                        "nick",
                        "Sorry, you are not allowed to use this command on another user",
                    ),
                )
            ],
            [],
        )

    async def test_other_no_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[
                        GroupMember(mask="a!b@c"),
                        GroupMember(mask="foobar!*@*"),
                    ],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                    ],
                )
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_permissions, "other!user@host"
        ) == (
            [("return", "User other!user@host has no elevated permissions")],
            [],
        )

    async def test_other_single_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[
                        GroupMember(mask="a!b@c"),
                        GroupMember(mask="other!*@*"),
                    ],
                    perms=[
                        GroupPermission(name="perm1"),
                        GroupPermission(name="perm2"),
                    ],
                )
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_permissions, "other!user@host"
        ) == (
            [
                (
                    "return",
                    "User other!user@host has permissions: {'perm2', 'perm1'}",
                )
            ],
            [],
        )


@pytest.mark.usefixtures("setup_db")
class TestGetUserGroups(CommandTest):
    async def test_self_multi_groups(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[GroupMember(mask="nick!*@*")],
                ),
                Group(
                    connection="testconn",
                    name="bar",
                    members=[GroupMember(mask="*!*@host")],
                ),
                Group(
                    connection="testconn",
                    name="baz",
                    members=[GroupMember(mask="nick*!name@host")],
                ),
            ]
        )
        out, calls = await self.run_command_hook(
            mock_bot, admin_bot.get_user_groups, ""
        )
        assert out == [
            ("return", "User nick!user@host is in groups: ['bar', 'foo']")
        ]
        assert calls == []

    async def test_self_no_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                members=[GroupMember(mask="other!*@*")],
            )
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_groups, ""
        ) == (
            [("return", "User nick!user@host is in no permission groups")],
            [],
        )

    async def test_other_connection(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add(
            Group(
                connection="otherconn",
                name="foo",
                members=[GroupMember(mask="nick!*@*")],
            )
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_groups, ""
        ) == (
            [("return", "User nick!user@host is in no permission groups")],
            [],
        )

    async def test_other_no_perm(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                members=[GroupMember(mask="other!*@*")],
            )
        )
        assert await self.run_command_hook(
            mock_bot,
            admin_bot.get_user_groups,
            "other!user@host",
            has_perm_return=False,
        ) == (
            [
                (
                    "notice_or_pm",
                    (
                        "nick",
                        "Sorry, you are not allowed to use this command on another user",
                    ),
                )
            ],
            [],
        )

    async def test_other_single_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[GroupMember(mask="other!*@*")],
                ),
                Group(
                    connection="testconn",
                    name="bar",
                    members=[GroupMember(mask="nick!*@*")],
                ),
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.get_user_groups, "other!user@host"
        ) == ([("return", "User other!user@host is in groups: ['foo']")], [])


@pytest.mark.usefixtures("setup_db")
class TestRemovePermissionUser(CommandTest):
    async def test_unknown_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                members=[GroupMember(mask="other!*@*")],
            )
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.remove_permission_user, "other!user@host bar"
        ) == ([("notice_or_pm", ("nick", "Unknown group 'bar'"))], [])
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "other!*@*", False)
        ]

    @pytest.mark.parametrize("text", ["other!user@host", "other!user@host foo"])
    async def test_no_match(
        self, mock_db: MockDB, mock_bot: MockBot, text: str
    ) -> None:
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                members=[GroupMember(mask="a!b@c")],
            )
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.remove_permission_user, text
        ) == (
            [
                (
                    "message",
                    (
                        "#chan",
                        "(nick) No masks with elevated permissions matched other!user@host",
                    ),
                )
            ],
            [],
        )
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "a!b@c", False)
        ]

    async def test_single_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="foo",
                    members=[GroupMember(mask="other!*@*")],
                ),
                Group(
                    connection="testconn",
                    name="bar",
                    members=[GroupMember(mask="other!*@*")],
                ),
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.remove_permission_user, "other!user@host foo"
        ) == (
            [("message", ("#chan", "(nick) Removed other!*@* from foo"))],
            [
                (
                    "admin_log",
                    ("nick used deluser remove other!*@* from foo.",),
                    {"console": True},
                )
            ],
        )
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "bar", "other!*@*", False)
        ]

    async def test_all_groups(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        mock_db.add_all(
            [
                Group(
                    connection="testconn",
                    name="bar",
                    members=[GroupMember(mask="other!*@*")],
                ),
                Group(
                    connection="testconn",
                    name="foo",
                    members=[
                        GroupMember(mask="*!*@host"),
                        GroupMember(mask="a!b@c"),
                    ],
                ),
            ]
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.remove_permission_user, "other!user@host"
        ) == (
            [
                ("message", ("#chan", "(nick) Removed other!*@* from bar")),
                ("message", ("#chan", "(nick) Removed *!*@host from foo")),
            ],
            [
                (
                    "admin_log",
                    ("nick used deluser remove other!*@* from bar.",),
                    {"console": True},
                ),
                (
                    "admin_log",
                    ("nick used deluser remove *!*@host from foo.",),
                    {"console": True},
                ),
            ],
        )
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "a!b@c", False)
        ]

    async def test_multiple_masks(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                members=[
                    GroupMember(mask="*!*@host"),
                    GroupMember(mask="other!*@*"),
                ],
            )
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.remove_permission_user, "other!user@host foo"
        ) == (
            [
                (
                    "message",
                    ("#chan", "(nick) Removed *!*@host and other!*@* from foo"),
                )
            ],
            [
                (
                    "admin_log",
                    (
                        "nick used deluser remove *!*@host and other!*@* from foo.",
                    ),
                    {"console": True},
                )
            ],
        )
        assert mock_db.get_data(GroupMember) == []


@pytest.mark.usefixtures("setup_db")
class TestAddPermissionsUser(CommandTest):
    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("", "Not enough arguments"),
            ("other!user@host", "Not enough arguments"),
            ("other!user@host foo bar", "Too many arguments"),
            ("other foo", "The user must be in the format 'nick!user@host'"),
            (
                "other!user foo",
                "The user must be in the format 'nick!user@host'",
            ),
            (
                "user@host foo",
                "The user must be in the format 'nick!user@host'",
            ),
        ],
    )
    async def test_invalid_args(
        self, mock_db: MockDB, mock_bot: MockBot, text: str, message: str
    ) -> None:
        assert await self.run_command_hook(
            mock_bot, admin_bot.add_permissions_user, text
        ) == ([("notice_or_pm", ("nick", message))], [])
        assert mock_db.get_data(Group) == []
        assert mock_db.get_data(GroupMember) == []

    async def test_existing_group(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                members=[GroupMember(mask="a!b@c")],
            )
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.add_permissions_user, "other!*@host foo"
        ) == (
            [
                (
                    "message",
                    ("#chan", "(nick) User other!*@host added to group foo"),
                )
            ],
            [
                (
                    "admin_log",
                    ("nick used adduser to add other!*@host to foo.",),
                    {"console": True},
                )
            ],
        )
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "a!b@c", False),
            ("testconn", "foo", "other!*@host", False),
        ]

    async def test_new_group(self, mock_db: MockDB, mock_bot: MockBot) -> None:
        assert await self.run_command_hook(
            mock_bot, admin_bot.add_permissions_user, "other!*@host foo"
        ) == (
            [
                (
                    "message",
                    (
                        "#chan",
                        "(nick) Group foo created with user other!*@host",
                    ),
                )
            ],
            [
                (
                    "admin_log",
                    (
                        "nick used adduser to create group foo and add other!*@host to it.",
                    ),
                    {"console": True},
                )
            ],
        )
        assert mock_db.get_data(Group) == [("testconn", "foo", False)]
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "other!*@host", False)
        ]

    async def test_already_matched(
        self, mock_db: MockDB, mock_bot: MockBot
    ) -> None:
        mock_db.add(
            Group(
                connection="testconn",
                name="foo",
                members=[GroupMember(mask="*!*@host")],
            )
        )
        assert await self.run_command_hook(
            mock_bot, admin_bot.add_permissions_user, "other!user@host foo"
        ) == (
            [
                (
                    "message",
                    (
                        "#chan",
                        "(nick) User other!user@host is already matched in group foo",
                    ),
                )
            ],
            [],
        )
        assert mock_db.get_data(GroupMember) == [
            ("testconn", "foo", "*!*@host", False)
        ]
