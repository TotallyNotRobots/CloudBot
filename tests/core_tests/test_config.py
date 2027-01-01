from __future__ import annotations

import threading
from typing import TYPE_CHECKING
from unittest.mock import patch

import anyio
import pytest
from pydantic import ValidationError

from cloudbot.config import Config

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


@pytest.fixture
def mock_sleep() -> Generator[None]:
    with patch("time.sleep"):
        yield


@pytest.mark.usefixtures("mock_sleep")
def test_missing_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config_file = tmp_path / "config.json"
    with pytest.raises(SystemExit):
        Config(filename=str(config_file))

    data = capsys.readouterr()
    assert data.out == (
        "No config file found! Bot shutting down in five "
        "seconds.\n"
        "Copy 'config.default.json' to "
        "'config.json' for defaults.\n"
        "For help, "
        "see htps://github.com/TotallyNotRobots/CloudBot. "
        "Thank you for "
        "using CloudBot!\n"
    )


@pytest.mark.usefixtures("mock_sleep")
def test_loads(tmp_path: Path) -> None:
    config_file = tmp_path / "config.json"
    config_file.write_text('{"a":1}')
    conf = Config(filename=str(config_file))
    with pytest.deprecated_call():
        assert dict(conf.config) == {"a": 1}


@pytest.mark.usefixtures("mock_sleep")
def test_len_extra_fields(tmp_path: Path) -> None:
    config_file = tmp_path / "config.json"
    config_file.write_text('{"a":1}')
    conf = Config(filename=str(config_file))
    assert list(conf) == ["a"]

    assert len(conf) == 1


class TestReload:
    @pytest.fixture
    def config_file(self, tmp_path: Path) -> Path:
        config_file = tmp_path / "config.json"
        config_file.write_text('{"repo_link": "old", "api_keys": {"a": "old"}}')
        return config_file

    @pytest.fixture
    def conf(self, config_file: Path) -> Config:
        conf = Config(filename=str(config_file))
        assert conf.get_api_key("a") == "old"
        return conf

    def test_new_values(self, conf: Config, config_file: Path) -> None:
        config_file.write_text('{"repo_link": "new", "api_keys": {"a": "new"}}')
        conf.load_config_sync()
        assert conf.config.repo_link == "new"
        assert conf.get_api_key("a") == "new"

    async def test_async(self, conf: Config, config_file: Path) -> None:
        """The async version does the same load, off of the event loop thread"""
        load_threads: list[int] = []
        load = conf.load_config_sync

        def load_config_sync() -> None:
            load_threads.append(threading.get_ident())
            load()

        await anyio.Path(config_file).write_text(
            '{"repo_link": "new", "api_keys": {"a": "new"}}'
        )
        with patch.object(conf, "load_config_sync", load_config_sync):
            await conf.load_config()

        assert len(load_threads) == 1
        assert load_threads[0] != threading.get_ident()
        assert conf.config.repo_link == "new"
        assert conf.get_api_key("a") == "new"

    async def test_async_missing_keeps_old_values(
        self, conf: Config, config_file: Path
    ) -> None:
        await anyio.Path(config_file).unlink()
        with pytest.raises(FileNotFoundError):
            await conf.load_config()

        assert conf.config.repo_link == "old"

    def test_missing_keeps_old_values(
        self, conf: Config, config_file: Path
    ) -> None:
        config_file.unlink()
        with patch("time.sleep") as sleep, pytest.raises(FileNotFoundError):
            conf.load_config_sync()

        assert sleep.mock_calls == []
        assert conf.config.repo_link == "old"
        assert conf.get_api_key("a") == "old"

    @pytest.mark.parametrize("text", ["", '{"repo_link": "ne'])
    def test_partial_file_keeps_old_values(
        self, conf: Config, config_file: Path, text: str
    ) -> None:
        config_file.write_text(text)
        with pytest.raises(ValidationError):
            conf.load_config_sync()

        assert conf.config.repo_link == "old"
        assert conf.get_api_key("a") == "old"
