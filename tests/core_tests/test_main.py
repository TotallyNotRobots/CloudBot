import logging
from unittest.mock import patch

from cloudbot.__main__ import async_main


async def test_main() -> None:
    async def run() -> bool:
        return False

    with patch("cloudbot.__main__.CloudBot") as mocked_bot:
        mocked_bot().run = run
        await async_main()
        assert logging._srcfile is None
        assert not logging.logThreads
        assert not logging.logProcesses
