from typing import Any

from typing_extensions import override

from cloudbot.config import CloudBotConfig, Config


class MockConfig(Config):
    def __init__(self, initial_data: dict[str, Any] | None = None) -> None:
        self._initial_data: dict[str, Any] = initial_data or {}
        super().__init__()

    @override
    def _load_config_sync(self) -> CloudBotConfig:
        return CloudBotConfig.model_validate(self._initial_data)

    @override
    def load_config_sync(self) -> None:
        self._api_keys.clear()

    @override
    def update(self, other: dict[str, Any]) -> None:
        self._initial_data.update(other)
        super().update(other)
