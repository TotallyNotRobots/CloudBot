from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from requests import HTTPError

from plugins import wolframalpha

if TYPE_CHECKING:
    from responses import RequestsMock

    from tests.util.mock_bot import MockApiKeys


class TestErrors:
    @pytest.mark.parametrize("status", [403, 500])
    def test_status(
        self,
        mock_requests: RequestsMock,
        mock_api_keys: MockApiKeys,
        status: int,
    ) -> None:
        mock_requests.add(
            "GET", "http://api.wolframalpha.com/v2/query", status=status
        )
        reply = MagicMock()
        with pytest.raises(HTTPError):
            wolframalpha.wolframalpha("1 + 1", mock_api_keys, reply)

        reply.assert_called_once_with(f"Error getting query: {status}")
