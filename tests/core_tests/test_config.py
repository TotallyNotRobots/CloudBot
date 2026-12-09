from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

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
