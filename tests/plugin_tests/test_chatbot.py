from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from plugins import chatbot

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBotFactory


async def test_make_api(mock_bot_factory: MockBotFactory) -> None:
    mock_bot = mock_bot_factory(
        config={"api_keys": {"cleverbot": "testapikey"}}
    )
    chatbot.make_api(mock_bot)
    assert chatbot.container.api is not None
    assert chatbot.container.api.key == "testapikey"


def test_chitchat() -> None:
    chatbot.container.api = None

    assert (
        chatbot.chitchat("foobar")
        == "Please add an API key from http://www.cleverbot.com/api to enable this feature."
    )

    mock_api = MagicMock()
    chatbot.container.api = mock_api

    chatbot.chitchat("foobar123")

    mock_api.say.assert_called_with("foobar123")
