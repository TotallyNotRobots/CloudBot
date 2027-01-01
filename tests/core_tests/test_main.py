from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest

from cloudbot.__main__ import main, restart_bot

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.util.mock_bot import CloudBotLogCaptureFixture


class TestMain:
    @pytest.fixture
    def bot_cls(self) -> Generator[MagicMock]:
        with (
            patch("cloudbot.__main__.CloudBot") as mocked,
            patch("cloudbot.__main__.db_init", return_value=True),
        ):
            mocked.return_value.run_forever.return_value = False
            yield mocked

    @pytest.fixture(autouse=True)
    def restart(self) -> Generator[MagicMock]:
        with patch("cloudbot.__main__.restart_bot") as mocked:
            yield mocked

    def test_stopped(self, bot_cls: MagicMock, restart: MagicMock) -> None:
        assert main() == 0
        assert bot_cls.mock_calls == [
            call(base_dir=Path.cwd()),
            call().run_forever(),
        ]
        assert restart.mock_calls == []
        assert logging._srcfile is None
        assert not logging.logThreads
        assert not logging.logProcesses

    def test_restart(self, bot_cls: MagicMock, restart: MagicMock) -> None:
        bot_cls.return_value.run_forever.return_value = True
        assert main() == 0
        assert restart.mock_calls == [call(Path.cwd())]

    def test_db_init_failed(self, bot_cls: MagicMock) -> None:
        with patch("cloudbot.__main__.db_init", return_value=False):
            assert main() == 1

        assert bot_cls.mock_calls == []


class TestRestart:
    @pytest.fixture(autouse=True)
    def execv(self, monkeypatch: pytest.MonkeyPatch) -> Generator[MagicMock]:
        monkeypatch.setattr(sys, "argv", ["/bot/cloudbot/__main__.py", "--foo"])
        monkeypatch.setattr(
            sys, "orig_argv", ["python3", "-m", "cloudbot", "--foo"]
        )
        with (
            patch("cloudbot.__main__.os.execv") as mocked,
            patch("cloudbot.__main__.logging.shutdown"),
        ):
            yield mocked

    def test_restarts(
        self, execv: MagicMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Restores the working directory after the test
        monkeypatch.chdir(Path.cwd())
        with patch("cloudbot.__main__.time.sleep"):
            restart_bot(tmp_path)

        assert Path.cwd() == tmp_path.resolve()
        assert execv.mock_calls == [
            call(sys.executable, [sys.executable, "-m", "cloudbot", "--foo"])
        ]

    @pytest.mark.parametrize(
        "interrupted", ["time.sleep", "logging.shutdown", "os.execv"]
    )
    def test_ctrl_c(
        self,
        execv: MagicMock,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog_bot: CloudBotLogCaptureFixture,
        interrupted: str,
    ) -> None:
        # Restores the working directory after the test
        monkeypatch.chdir(Path.cwd())
        with (
            patch("cloudbot.__main__.time.sleep"),
            patch(
                f"cloudbot.__main__.{interrupted}",
                side_effect=KeyboardInterrupt,
            ),
        ):
            restart_bot(tmp_path)

        assert execv.mock_calls == []
        assert (
            caplog_bot.messages[-1]
            == "Received stop signal, no longer restarting"
        )
