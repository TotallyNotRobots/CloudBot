from __future__ import annotations

import asyncio
import threading

import pytest

from cloudbot.util import async_util


class TestRunFuncWithArgs:
    async def test_sync_function(self) -> None:
        def func(a: int, b: str) -> tuple[int, str, int]:
            return a, b, threading.get_ident()

        a, b, thread_id = await async_util.run_func_with_args(
            asyncio.get_running_loop(), func, {"a": 1, "b": "foo", "c": None}
        )

        assert (a, b) == (1, "foo")
        # Blocking functions must not run on the event loop's thread
        assert thread_id != threading.get_ident()

    async def test_async_function(self) -> None:
        async def func(a: int, b: str) -> tuple[int, str, int]:
            return a, b, threading.get_ident()

        result = await async_util.run_func_with_args(
            asyncio.get_running_loop(), func, {"a": 1, "b": "foo", "c": None}
        )

        assert result == (1, "foo", threading.get_ident())

    async def test_coroutine_object(self) -> None:
        async def func() -> None:
            raise NotImplementedError

        coro = func()
        try:
            with pytest.raises(TypeError, match="coroutine function"):
                await async_util.run_func_with_args(
                    asyncio.get_running_loop(),
                    coro,  # pyrefly: ignore[bad-argument-type]
                    {},
                )
        finally:
            coro.close()
