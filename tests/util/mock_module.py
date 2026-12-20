import inspect
from types import ModuleType
from typing import Any


class MockModule(ModuleType):
    def __init__(self, name: str | None = None, **kwargs: Any) -> None:
        super().__init__(name or "MockModule")
        for v in kwargs.values():
            if callable(v) or inspect.isclass(v):
                v.__module__ = self.__name__

        self.__dict__.update(kwargs)
