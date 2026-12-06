import json
import logging
import sys
import time
from collections import OrderedDict
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import Any, NotRequired, TypedDict, cast

from pydantic import BaseModel, Field
from typing_extensions import override

logger = logging.getLogger("cloudbot")


class ChannelConfig(TypedDict):
    name: str
    key: NotRequired[str]


ConfigChannelList = list[str | list[str] | ChannelConfig]


class ConfigBase(BaseModel, Mapping[str, Any], extra="allow"):
    # @deprecated("Accessing config values as a dictionary is deprecated, use attribute access instead", DeprecationWarning)
    def __getitem__(self, key: str) -> Any:
        try:
            return getattr(self, key)
        except AttributeError as e:
            if self.model_extra is not None:
                return self.model_extra[key]

            raise KeyError(key) from e

    def __len__(self) -> int:
        out = len(type(self).model_fields)
        if self.model_extra is not None:
            out += len(self.model_extra)

        return out

    @override
    # pyrefly: ignore[bad-override]
    def __iter__(self) -> Generator[str]:
        yield from type(self).model_fields
        if self.model_extra is not None:
            yield from self.model_extra


class ConnConfig(ConfigBase):
    name: str
    nick: str
    type: str = "irc"
    channels: ConfigChannelList = Field(default_factory=list)


class CloudBotConfig(ConfigBase):
    connections: list[ConnConfig] = Field(default_factory=list)


class Config(Mapping[str, Any]):
    def __init__(self, *, filename: str = "config.json") -> None:
        super().__init__()
        self.filename = filename
        self.path = Path(self.filename).resolve()

        self._api_keys: dict[str, str | None] = {}

        # populate self with config data
        self._config = self.load_config()

    @property
    def config(self) -> CloudBotConfig:
        return self._config

    def update(self, other: dict[str, Any]) -> None:
        data = self._config.model_dump()
        data.update(other)
        self._config = CloudBotConfig.model_validate(data)

    # @deprecated("Use .config to access the config", category=DeprecationWarning)
    def __getitem__(self, key: str) -> Any:
        return self.config[key]

    def __iter__(self) -> Generator[str]:
        return iter(self.config)

    def __len__(self) -> int:
        return len(self.config)

    def get_api_key(self, name: str, default: str | None = None) -> str | None:
        try:
            return self._api_keys[name]
        except LookupError:
            value = cast(
                "str | None", self.get("api_keys", {}).get(name, default)
            )

            self._api_keys[name] = value
            return value

    def load_config(self) -> CloudBotConfig:
        """(re)loads the bot config from the config file"""
        self._api_keys.clear()
        if not self.path.exists():
            # if there is no config, show an error and die
            logger.critical("No config file found, bot shutting down!")
            print("No config file found! Bot shutting down in five seconds.")
            print("Copy 'config.default.json' to 'config.json' for defaults.")
            print(
                "For help, see htps://github.com/TotallyNotRobots/CloudBot. "
                "Thank you for using CloudBot!"
            )
            time.sleep(5)
            sys.exit()

        with self.path.open(encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=OrderedDict)

        out = CloudBotConfig.model_validate(data)
        logger.debug("Config loaded from file.")
        return out
