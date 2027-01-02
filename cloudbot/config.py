import logging
import re
import sys
import time
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import Annotated, Any, Final, NoReturn, NotRequired, TypeAlias

import anyio.to_thread
from annotated_types import Gt, Lt
from pydantic import AliasChoices, BaseModel, Field, field_validator
from typing_extensions import TypedDict, deprecated, override

from cloudbot.util.mapping import KeyFoldDict

logger = logging.getLogger("cloudbot")


class ChannelConfig(TypedDict):
    name: str
    key: NotRequired[str]


ConfigChannelList: TypeAlias = list[str | list[str] | ChannelConfig]


class ConfigBase(BaseModel, Mapping[str, Any], extra="allow"):
    @override
    @deprecated(
        "Accessing config values as a dictionary is deprecated, use attribute access instead",
        category=DeprecationWarning,
    )
    def get(self, key: str, default: Any | None = None, /) -> Any:
        return super().get(key, default)

    @deprecated(
        "Accessing config values as a dictionary is deprecated, use attribute access instead",
        category=DeprecationWarning,
    )
    def __getitem__(self, key: str) -> Any:
        if key in type(self).model_fields:
            return getattr(self, key)

        if self.model_extra is not None:
            return self.model_extra[key]

        raise KeyError(key)

    def __len__(self) -> int:
        return len(self.model_fields_set)

    @override
    # pyrefly: ignore[bad-override]
    def __iter__(self) -> Generator[str]:
        yield from self.model_fields_set


Port: TypeAlias = Annotated[int, Gt(0), Lt(65536)]


class ConnectionConfig(ConfigBase):
    ssl: bool = False
    ignore_cert: bool = False
    timeout: int = 300
    server: str = ""
    port: Port = 6667
    bind_addr: str = ""
    bind_port: int | str = 0
    password: str | None = None
    client_cert: str | None = None


class GroupConfig(ConfigBase):
    users: list[str] = Field(default_factory=list)
    perms: list[str] = Field(default_factory=list)


PermissionsConfig: TypeAlias = dict[str, GroupConfig]


class PingSettings(ConfigBase):
    warn: int = 120
    interval: int = 60
    timeout: int = 300


class NickServConfig(ConfigBase):
    enabled: bool = True
    nickserv_password: str = ""
    nickserv_name: str = "nickserv"
    nickserv_user: str = ""
    nickserv_command: str = "IDENTIFY"


class SaslConfig(ConfigBase):
    enabled: bool = True
    mechanism: str = "PLAIN"
    user: str | None = None
    password: str | None = Field(
        default=None, validation_alias=AliasChoices("password", "pass")
    )


class AclConfig(ConfigBase):
    deny_except: list[str] | None = Field(
        default=None,
        validation_alias=AliasChoices("deny_except", "deny-except"),
    )
    allow_except: list[str] | None = Field(
        default=None,
        validation_alias=AliasChoices("allow_except", "allow-except"),
    )


class RatelimitConfig(ConfigBase):
    tokens: float = 17.5
    restore_rate: float = 2.5
    message_cost: float = 5
    strict: bool = True


class DuckhuntBotConfig(ConfigBase):
    minimum_messages: int = 10
    minimum_users: int = 5


class DuckhuntConnConfig(ConfigBase):
    minimum_messages: int | None = None
    minimum_users: int | None = None


class PluginConnConfig(ConfigBase):
    duckhunt: DuckhuntConnConfig = Field(default_factory=DuckhuntConnConfig)


class ConnConfig(ConfigBase):
    name: str
    nick: str
    type: str = "irc"
    channels: ConfigChannelList = Field(default_factory=list)
    command_prefix: str = "."
    enabled: bool = True
    connection: ConnectionConfig = Field(default_factory=ConnectionConfig)
    log_channel: str | None = None
    permissions: PermissionsConfig = Field(default_factory=dict)
    join_throttle: float = 0.4
    ping_settings: PingSettings = Field(default_factory=PingSettings)
    user: str = "cloudbot"
    realname: str = "CloudBot - {repo_link}"
    invite_join: bool = True
    require_registered_channels: bool = False
    nickserv: NickServConfig | None = None
    oper_pw: str | bool | None = False
    oper_user: str | bool | None = False
    mode: str | None = None
    strip_newlines: bool = True
    max_line_length: int = 510
    encoding: str = "utf-8"
    encoding_errors: str = "replace"
    strip_cmd_chars: str = "!.@;$"
    auto_rejoin: bool = False
    sasl: SaslConfig | None = None
    reply_ping: bool = True
    avoid_notices: bool = False
    acls: dict[str, AclConfig] = Field(default_factory=dict)
    disabled_commands: list[str] = Field(default_factory=list)
    ratelimit: RatelimitConfig = Field(default_factory=RatelimitConfig)
    plugins: PluginConnConfig = Field(default_factory=PluginConnConfig)
    allow_partial_commands: bool | None = None


class ReloadingConfig(ConfigBase):
    plugin_reloading: bool = False
    config_reloading: bool = True


class PluginLoadingConfig(ConfigBase):
    use_whitelist: bool = False
    whitelist: list[str] = Field(default_factory=list)
    blacklist: list[str] = Field(default_factory=list)


class LoggingConfig(ConfigBase):
    show_plugin_loading: bool = True
    show_motd: bool = True
    show_server_info: bool = True
    raw_file_log: bool = False
    file_log: bool = False
    file_debug: bool = False
    console_debug: bool = False
    console_log_info: bool = True


class CryptocurrencyPluginConfig(ConfigBase):
    show_btc: bool = False


class KeenablePluginConfig(ConfigBase):
    keyless: bool = False


class PluginConfig(ConfigBase):
    cryptocurrency: CryptocurrencyPluginConfig = Field(
        default_factory=CryptocurrencyPluginConfig
    )
    duckhunt: DuckhuntBotConfig = Field(default_factory=DuckhuntBotConfig)
    keenable: KeenablePluginConfig = Field(default_factory=KeenablePluginConfig)


_bad_name_chars_re: Final = re.compile("[^A-Za-z0-9_]+")


def clean_conn_name(n: str) -> str:
    """Replace spaces with underscores, and remove any other unsupported characters"""
    return _bad_name_chars_re.sub("", n.replace(" ", "_"))


def _map_connections(connections: list[ConnConfig]) -> KeyFoldDict[ConnConfig]:
    out = KeyFoldDict[ConnConfig]()
    for config in connections:
        name = clean_conn_name(config.name)
        if not name:
            # An empty name is used in the database for rows which apply to
            # every connection
            raise ValueError(
                f"Connection name must contain at least one letter, number, or underscore: {config.name!r}"
            )

        if name in out:
            raise ValueError(
                f"Duplicate connection names found after sanitize: {config.name!r} and {out[name].name!r}"
            )

        out[name] = config

    return out


# The input can contain passwords, so it shouldn't be shown in errors
class CloudBotConfig(ConfigBase, hide_input_in_errors=True):
    thread_count: int | None = None
    db_thread_count: int = 5
    connections: list[ConnConfig] = Field(default_factory=list)
    api_keys: dict[str, str | None] = Field(default_factory=dict)
    old_database: str | None = None
    migrate_db: bool = False
    reloading: ReloadingConfig = Field(default_factory=ReloadingConfig)
    repo_link: str = "https://github.com/TotallyNotRobots/CloudBot/"
    user_agent: str = "CloudBot/3.0 - CloudBot Refresh <{repo_link}>"
    database: str = "sqlite:///cloudbot.db"
    upgrade_schema: bool = False
    plugin_loading: PluginLoadingConfig | None = None
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    location_bias_cc: str | None = None
    plugins: PluginConfig = Field(default_factory=PluginConfig)
    allow_partial_commands: bool = True

    @field_validator("connections")
    @classmethod
    def _check_connection_names(
        cls, value: list[ConnConfig]
    ) -> list[ConnConfig]:
        _map_connections(value)
        return value

    @property
    def connection_map(self) -> KeyFoldDict[ConnConfig]:
        """The config for each connection, using the cleaned connection names"""
        return _map_connections(self.connections)


class Config(Mapping[str, Any]):
    def __init__(self, *, filename: str = "config.json") -> None:
        super().__init__()
        self.filename: str = filename
        self.path: Path = Path(self.filename).resolve()

        self._api_keys: dict[str, str | None] = {}

        # populate self with config data
        try:
            self._config: CloudBotConfig = self._load_config_sync()
        except FileNotFoundError:
            self._exit_missing_config()

    @property
    def config(self) -> CloudBotConfig:
        return self._config

    def update(self, other: dict[str, Any]) -> None:
        data = self._config.model_dump()
        data.update(other)
        self._config = CloudBotConfig.model_validate(data)

    @deprecated("Use .config to access the config", category=DeprecationWarning)
    def __getitem__(self, key: str) -> Any:
        # pyrefly: ignore[deprecated]
        return self.config[key]

    def __iter__(self) -> Generator[str]:
        return iter(self.config)

    def __len__(self) -> int:
        return len(self.config)

    def get_api_key(self, name: str, default: str | None = None) -> str | None:
        try:
            return self._api_keys[name]
        except LookupError:
            value = self.config.api_keys.get(name, default)

            self._api_keys[name] = value
            return value

    @staticmethod
    def _exit_missing_config() -> NoReturn:
        """Show an error and die, the bot can't start without a config"""
        logger.critical("No config file found, bot shutting down!")
        print("No config file found! Bot shutting down in five seconds.")
        print("Copy 'config.default.json' to 'config.json' for defaults.")
        print(
            "For help, see htps://github.com/TotallyNotRobots/CloudBot. "
            "Thank you for using CloudBot!"
        )
        time.sleep(5)
        sys.exit()

    def _load_config_sync(self) -> CloudBotConfig:
        out = CloudBotConfig.model_validate_json(
            self.path.read_text(encoding="utf-8")
        )
        logger.debug("Config loaded from file.")
        return out

    async def load_config(self) -> None:
        """(re)loads the bot config from the config file, without blocking the event loop

        If the file is missing or invalid, this raises and the current values are kept.
        """
        await anyio.to_thread.run_sync(self.load_config_sync)

    def load_config_sync(self) -> None:
        """(re)loads the bot config from the config file

        This method uses blocking I/O, so can only be called from worker threads

        If the file is missing or invalid, this raises and the current values are kept.
        """
        self._config = self._load_config_sync()
        self._api_keys.clear()
