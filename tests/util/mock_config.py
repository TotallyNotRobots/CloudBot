from typing_extensions import override

from cloudbot.config import Config


class MockConfig(Config):
    @override
    def load_config(self) -> None:
        self._api_keys.clear()
