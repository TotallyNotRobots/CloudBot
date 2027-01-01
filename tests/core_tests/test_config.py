from __future__ import annotations

import threading
from typing import TYPE_CHECKING
from unittest.mock import patch

import anyio
import pytest
from pydantic import ValidationError

from cloudbot.config import CloudBotConfig, Config, ConnConfig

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


class TestConnectionMap:
    def test_names(self) -> None:
        conns = [
            ConnConfig(name="foo", nick="a"),
            ConnConfig(name="My Net!", nick="b"),
        ]
        conn_map = CloudBotConfig(connections=conns).connection_map
        assert len(conn_map) == 2
        assert conn_map["FOO"] is conns[0]
        assert conn_map["my_net"] is conns[1]

    def test_changed_connections(self) -> None:
        conf = CloudBotConfig(connections=[ConnConfig(name="a", nick="nick")])
        assert set(conf.connection_map) == {"a"}
        conf.connections.append(ConnConfig(name="b", nick="nick"))
        assert set(conf.connection_map) == {"a", "b"}

    def test_result_not_shared(self) -> None:
        conf = CloudBotConfig(connections=[ConnConfig(name="a", nick="nick")])
        conf.connection_map.clear()
        assert set(conf.connection_map) == {"a"}

    @pytest.mark.parametrize("name", ["FOO", "foo!"])
    def test_duplicates(self, name: str) -> None:
        with pytest.raises(
            ValidationError,
            match=f"Duplicate connection names found after sanitize: '{name}' and 'foo'",
        ) as exc:
            CloudBotConfig.model_validate(
                {
                    "connections": [
                        {"name": "foo", "nick": "nick"},
                        {
                            "name": name,
                            "nick": "nick",
                            "connection": {"password": "secret"},
                        },
                    ]
                }
            )

        assert "secret" not in str(exc.value)

    @pytest.mark.parametrize("name", ["", "###"])
    def test_empty_name(self, name: str) -> None:
        conf = {"connections": [{"name": name, "nick": "nick"}]}
        with pytest.raises(
            ValidationError, match="Connection name must contain at least one"
        ):
            CloudBotConfig.model_validate(conf)


class TestThreadCount:
    @pytest.mark.parametrize("name", ["thread_count", "db_thread_count"])
    @pytest.mark.parametrize("value", [0, -1])
    def test_too_low(self, name: str, value: int) -> None:
        """Nothing would ever run with a limit of 0"""
        with pytest.raises(ValidationError, match="greater than 0"):
            CloudBotConfig.model_validate({name: value})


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

    def test_connection_map(self, conf: Config, config_file: Path) -> None:
        assert not conf.config.connection_map
        config_file.write_text('{"connections": [{"name": "a", "nick": "b"}]}')
        conf.load_config_sync()
        assert set(conf.config.connection_map) == {"a"}

    def test_duplicate_connections_keeps_old_values(
        self, conf: Config, config_file: Path
    ) -> None:
        config_file.write_text(
            '{"connections": [{"name": "a", "nick": "b"}, {"name": "A", "nick": "b"}]}'
        )
        with pytest.raises(ValidationError, match="Duplicate connection names"):
            conf.load_config_sync()

        assert conf.config.repo_link == "old"
        assert not conf.config.connections
