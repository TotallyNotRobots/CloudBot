from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call

import pytest

from cloudbot import hook
from cloudbot.hook import CommandFuncHook, command
from cloudbot.plugin import Plugin
from cloudbot.plugin_hooks import CommandHook
from plugins import chain
from tests.util.mock_module import MockModule

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBotFactory
    from tests.util.mock_db import MockDB


@pytest.mark.asyncio
async def test_chainlist_empty(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(db=mock_db)
    mock_db.create_table(chain.Commands)
    chain.load_cache(mock_db.session())
    event = MagicMock()
    res = chain.chainlist(mock_bot, event)
    assert res is None
    assert event.mock_calls == []


@pytest.mark.asyncio
async def test_chainlist(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(db=mock_db)

    @command()
    def func() -> None:
        raise NotImplementedError

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        Plugin("test/foo.py", "foo.py", "foo", MockModule()),
        CommandFuncHook.get_hook(func, raise_on_missing=True),
    )
    db = mock_db.session()
    mock_db.create_table(chain.Commands)
    event = MagicMock()
    mock_db.add_row(chain.Commands, hook="foo.func", allowed=True)
    chain.load_cache(db)
    res = chain.chainlist(mock_bot, event)
    assert res is None
    assert event.mock_calls == [call.notice("func")]


@pytest.mark.asyncio
async def test_chainallow_bad_subcmd(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(db=mock_db)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("foo bar", db, notice_doc, mock_bot)
    assert res is None
    assert notice_doc.mock_calls == [call()]


@pytest.mark.asyncio
async def test_chainallow_add_no_args(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(db=mock_db)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("add", db, notice_doc, mock_bot)
    assert res is None
    assert notice_doc.mock_calls == [call()]


@pytest.mark.asyncio
async def test_chainallow_add_no_cmd(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(db=mock_db)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("add some.hook allow", db, notice_doc, mock_bot)
    assert res == "Unable to find command 'some.hook'"
    assert notice_doc.mock_calls == []


@pytest.mark.asyncio
async def test_chainallow_del_no_cmd(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    mock_bot = mock_bot_factory(db=mock_db)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("del some.hook", db, notice_doc, mock_bot)
    assert res == "Unable to find command 'some.hook'"
    assert notice_doc.mock_calls == []


@pytest.mark.asyncio
async def test_chainallow_del_hook_not_set(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("del foo.other_hook_func", db, notice_doc, mock_bot)
    assert res == "Deleted 0 rows."
    assert notice_doc.mock_calls == []

    assert mock_db.get_data(chain.Commands) == []


@pytest.mark.asyncio
async def test_chainallow_del_hook(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    mock_db.load_data(
        chain.Commands, [{"hook": "foo.other_hook_func", "allowed": False}]
    )

    db = mock_db.session()
    chain.load_cache(db)
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("del foo.other_hook_func", db, notice_doc, mock_bot)
    assert res == "Deleted 1 row."
    assert notice_doc.mock_calls == []
    assert mock_db.get_data(chain.Commands) == []


@pytest.fixture(autouse=True)
def reset_allowcache() -> None:
    chain.allow_cache.clear()


@pytest.mark.asyncio
async def test_chainallow_add_hook_no_arg(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("add foo.other_hook_func", db, notice_doc, mock_bot)
    assert res == "Added 'foo.other_hook_func' as an allowed command"
    assert notice_doc.mock_calls == []

    assert mock_db.get_data(chain.Commands) == [("foo.other_hook_func", True)]


@pytest.mark.asyncio
async def test_chainallow_add_hook_allow(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow(
        "add foo.other_hook_func allow", db, notice_doc, mock_bot
    )
    assert res == "Added 'foo.other_hook_func' as an allowed command"
    assert notice_doc.mock_calls == []

    assert mock_db.get_data(chain.Commands) == [("foo.other_hook_func", True)]


@pytest.mark.asyncio
async def test_chainallow_add_hook_allow_update(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    mock_db.load_data(
        chain.Commands, [{"hook": "foo.other_hook_func", "allowed": False}]
    )
    db = mock_db.session()
    chain.load_cache(db)

    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow(
        "add foo.other_hook_func allow", db, notice_doc, mock_bot
    )
    assert (
        res
        == "Updated state of 'foo.other_hook_func' in chainallow to allowed=True"
    )
    assert notice_doc.mock_calls == []

    assert mock_db.get_data(chain.Commands) == [("foo.other_hook_func", True)]


@pytest.mark.asyncio
async def test_chainallow_add_hook_deny(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow(
        "add foo.other_hook_func deny", db, notice_doc, mock_bot
    )
    assert res == "Added 'foo.other_hook_func' as a denied command"
    assert notice_doc.mock_calls == []

    assert mock_db.get_data(chain.Commands) == [("foo.other_hook_func", False)]


@pytest.mark.asyncio
async def test_chainallow_add_hook_bad_arg(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow(
        "add foo.other_hook_func foo", db, notice_doc, mock_bot
    )
    assert res is None
    assert notice_doc.mock_calls == [call()]

    assert mock_db.get_data(chain.Commands) == []


@pytest.mark.asyncio
async def test_chainallow_add_cmd(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow("add foo allow", db, notice_doc, mock_bot)
    assert res == "Added 'foo.hook_func' as an allowed command"
    assert notice_doc.mock_calls == []

    assert mock_db.get_data(chain.Commands) == [("foo.hook_func", True)]


@pytest.mark.asyncio
async def test_chainallow_add_partial_cmd(
    mock_db: MockDB, mock_bot_factory: MockBotFactory
) -> None:
    @hook.command("foo")
    def hook_func() -> None:
        raise NotImplementedError

    @hook.command("bar")
    def other_hook_func() -> None:
        raise NotImplementedError

    mock_bot = mock_bot_factory(db=mock_db)
    plugin = Plugin("plugins/foo.py", "foo.py", "foo", MockModule())
    mock_bot.plugin_manager.commands["foo"] = CommandHook(
        plugin, CommandFuncHook.get_hook(hook_func, raise_on_missing=True)
    )

    mock_bot.plugin_manager.commands["bar"] = CommandHook(
        plugin, CommandFuncHook.get_hook(other_hook_func, raise_on_missing=True)
    )

    mock_db.create_table(chain.Commands)
    db = mock_db.session()
    notice_doc = MagicMock(return_value=None)
    res = chain.chainallow(
        "add fo allow",  # codespell:ignore fo
        db,
        notice_doc,
        mock_bot,
    )
    assert res == "Added 'foo.hook_func' as an allowed command"
    assert notice_doc.mock_calls == []

    assert mock_db.get_data(chain.Commands) == [("foo.hook_func", True)]
