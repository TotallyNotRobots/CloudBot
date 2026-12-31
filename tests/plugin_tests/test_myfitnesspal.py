from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from requests import HTTPError

from plugins import myfitnesspal

if TYPE_CHECKING:
    from responses import RequestsMock


class TestErrors:
    @pytest.mark.parametrize("status", [404, 500])
    def test_status(self, mock_requests: RequestsMock, status: int) -> None:
        mock_requests.add(
            "GET", "http://www.myfitnesspal.com/food/diary/foo", status=status
        )
        reply = MagicMock()
        with pytest.raises(HTTPError):
            myfitnesspal.mfp("foo", reply)

        reply.assert_called_once_with(f"Failed to fetch info ({status})")
