from __future__ import annotations

from typing import TYPE_CHECKING

from plugins import password

if TYPE_CHECKING:
    from tests.util.mock_bot import MockBot


async def test_load(mock_bot: MockBot) -> None:
    file = mock_bot.data_path / "password_words.txt"
    file.parent.mkdir()
    file.write_text("foo\nbar", encoding="utf-8")

    password.load_words(mock_bot)
    assert len(password.common_words) == 2
