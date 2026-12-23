from __future__ import annotations

import asyncio
import importlib
import inspect
import random
from asyncio import AbstractEventLoop
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import anyio
import pytest
from typing_extensions import TypeVar

from cloudbot.event import CommandEvent, Event
from plugins import attacks, foods
from tests.util import HookResult, wrap_hook_response, wrap_hook_response_async
from tests.util.mock_conn import MockClient

if TYPE_CHECKING:
    from collections.abc import Callable

    from cloudbot.typedefs import AsyncCallable
    from tests.util.mock_bot import MockBotFactory

_T = TypeVar("_T")


async def _call(
    func: Callable[..., _T] | AsyncCallable[..., _T],
    event: Event,
    results: list[HookResult] | None = None,
) -> list[HookResult]:
    if inspect.iscoroutinefunction(func):
        return await wrap_hook_response_async(func, event, results=results)

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, wrap_hook_response, func, event, results
    )


async def _do_test(
    plugin_name,
    loader,
    data_name,
    cmd,
    loop: AbstractEventLoop,
    mock_bot_factory: MockBotFactory,
    text: str | None = "test _ data",
    *,
    is_nick_valid: Callable[[str], bool] | None = None,
    is_nick_valid_return: bool | None = None,
    nick: str | None = None,
    bot_nick=None,
) -> tuple[list[HookResult], MockClient]:
    plugin = importlib.import_module(f"plugins.{plugin_name}")
    bot = mock_bot_factory(base_dir=await anyio.Path.cwd(), loop=loop)
    conn = MockClient(bot=bot, nick=bot_nick or "TestBot")
    event = Event(
        hook=MagicMock(),
        bot=bot,
        conn=conn,
        channel="#foo",
        nick=nick or "foobar",
    )

    if loader:
        assert await _call(getattr(plugin, loader), event) == []

    if data_name:
        assert getattr(plugin, data_name)

    cmd_func = getattr(plugin, cmd)
    cmd_event = CommandEvent(
        text=text or "",
        cmd_prefix=".",
        hook=MagicMock(),
        triggered_command="foo",
        base_event=event,
    )

    if is_nick_valid is None and is_nick_valid_return is not None:
        is_nick_valid = MagicMock()
        is_nick_valid.return_value = is_nick_valid_return

    if is_nick_valid is not None:
        with patch.object(cmd_event, "is_nick_valid", new=is_nick_valid):
            res = await _call(cmd_func, cmd_event)
    else:
        res = await _call(cmd_func, cmd_event)

    return res, conn


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plugin_name", "loader", "data_name", "cmd"),
    [
        ("fmk", "load_fmk", "fmklist", "fmk"),
        ("kenm", "load_kenm", "kenm_data", "kenm"),
        ("topicchange", "load_topicchange", "topicchange_data", "topicchange"),
        ("cheer", "load_cheers", "cheers", "cheer"),
        ("lenny", "load_faces", "lenny_data", "lenny"),
        ("lenny", "load_faces", "lenny_data", "flenny"),
        ("penis", None, None, "penis"),
        ("reactions", "load_macros", "reaction_macros", "deal_with_it"),
        ("reactions", "load_macros", "reaction_macros", "face_palm"),
        ("reactions", "load_macros", "reaction_macros", "head_desk"),
        ("reactions", "load_macros", "reaction_macros", "my_fetish"),
    ],
)
async def test_message_reply(
    plugin_name, loader, data_name, cmd, mock_bot_factory: MockBotFactory
) -> None:
    res, conn = await _do_test(
        plugin_name,
        loader,
        data_name,
        cmd,
        asyncio.get_running_loop(),
        mock_bot_factory,
        None,
    )
    assert len(res) == 1
    assert res[0].return_type == "message"
    assert conn.mock_calls == []
    res, conn = await _do_test(
        plugin_name,
        loader,
        data_name,
        cmd,
        asyncio.get_running_loop(),
        mock_bot_factory,
    )
    assert len(res) == 1
    assert res[0].return_type == "message"
    assert conn.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plugin_name", "loader", "data_name", "cmd"),
    [
        ("eightball", "load_responses", "responses", "eightball"),
        ("foods", "load_foods", "basic_food_data", "potato"),
    ],
)
async def test_action_reply(
    plugin_name, loader, data_name, cmd, mock_bot_factory: MockBotFactory
) -> None:
    res, conn = await _do_test(
        plugin_name,
        loader,
        data_name,
        cmd,
        asyncio.get_running_loop(),
        mock_bot_factory,
    )
    assert len(res) == 1
    assert res[0].return_type == "action"
    assert conn.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", list(range(0, 100, 5)))
async def test_drinks(seed, mock_bot_factory: MockBotFactory) -> None:
    random.seed(seed)
    res, conn = await _do_test(
        "drinks",
        "load_drinks",
        "drink_data",
        "drink_cmd",
        asyncio.get_running_loop(),
        mock_bot_factory,
    )
    assert len(res) == 1
    assert res[0].return_type == "action"
    assert conn.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plugin_name", "loader", "data_name", "cmd"),
    [
        ("verysmart", "load_quotes", "vsquotes", "verysmart"),
        ("fortune", "load_fortunes", "fortunes", "fortune"),
        ("gnomeagainsthumanity", "shuffle_deck", "gnomecards", "CAHwhitecard"),
        ("gnomeagainsthumanity", "shuffle_deck", "gnomecards", "CAHblackcard"),
    ],
)
async def test_text_return(
    plugin_name, loader, data_name, cmd, mock_bot_factory: MockBotFactory
) -> None:
    res, conn = await _do_test(
        plugin_name,
        loader,
        data_name,
        cmd,
        asyncio.get_running_loop(),
        mock_bot_factory,
    )
    assert len(res) == 1
    assert res[0].return_type == "return"
    assert conn.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("food", [food.name for food in foods.BASIC_FOOD])
async def test_foods(food, mock_bot_factory: MockBotFactory) -> None:
    res, conn = await _do_test(
        "foods",
        "load_foods",
        "basic_food_data",
        food,
        asyncio.get_running_loop(),
        mock_bot_factory,
    )
    assert len(res) == 1
    assert res[0].return_type == "action"
    assert conn.mock_calls == []
    res, conn = await _do_test(
        "foods",
        "load_foods",
        "basic_food_data",
        food,
        asyncio.get_running_loop(),
        mock_bot_factory,
        None,
    )
    assert len(res) == 1
    assert res[0].return_type == "action"
    assert conn.mock_calls == []
    res, conn = await _do_test(
        "foods",
        "load_foods",
        "basic_food_data",
        food,
        asyncio.get_running_loop(),
        mock_bot_factory,
        is_nick_valid_return=False,
    )
    assert len(res) == 1
    assert res[0].return_type == "return"
    assert conn.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("attack", [*attacks.ATTACKS])
async def test_attacks(attack, mock_bot_factory: MockBotFactory) -> None:
    res, conn = await _do_test(
        "attacks",
        "load_attacks",
        "attack_data",
        attack.name,
        asyncio.get_running_loop(),
        mock_bot_factory,
    )

    assert len(res) == 1

    if attack.response == attacks.RespType.ACTION:
        assert res[0].return_type == "action"
    else:
        assert res[0].return_type == "message"

    assert conn.mock_calls == []

    res, conn = await _do_test(
        "attacks",
        "load_attacks",
        "attack_data",
        attack.name,
        asyncio.get_running_loop(),
        mock_bot_factory,
    )

    assert len(res) == 1

    if attack.response == attacks.RespType.ACTION:
        assert res[0].return_type == "action"
    else:
        assert res[0].return_type == "message"

    assert conn.mock_calls == []

    res, conn = await _do_test(
        "attacks",
        "load_attacks",
        "attack_data",
        attack.name,
        asyncio.get_running_loop(),
        mock_bot_factory,
        "yourself",
        bot_nick="foobot",
    )

    assert len(res) == 1

    if attack.response == attacks.RespType.ACTION:
        assert res[0].return_type == "action"
    else:
        assert res[0].return_type == "message"

    assert conn.mock_calls == []

    if not attack.require_target:
        res, conn = await _do_test(
            "attacks",
            "load_attacks",
            "attack_data",
            attack.name,
            asyncio.get_running_loop(),
            mock_bot_factory,
            None,
        )

        assert len(res) == 1

        if attack.response == attacks.RespType.ACTION:
            assert res[0].return_type == "action"
        else:
            assert res[0].return_type == "message"

        assert conn.mock_calls == []

    res, conn = await _do_test(
        "attacks",
        "load_attacks",
        "attack_data",
        attack.name,
        asyncio.get_running_loop(),
        mock_bot_factory,
        is_nick_valid_return=False,
    )
    assert len(res) == 1
    assert res[0].return_type == "return"
    assert conn.mock_calls == []
