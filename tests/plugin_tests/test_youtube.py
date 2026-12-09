from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from responses.matchers import query_param_matcher

from plugins import youtube
from tests.util import with_mock_api_keys

if TYPE_CHECKING:
    from responses import RequestsMock

    from tests.util.mock_bot import MockApiKeys

video_data: dict[str, Any] = {
    "kind": "youtube#videoListResponse",
    "etag": '"p4VTdlkQv3HQeTEaXgvLePAydmU/Lj2TyUBAY4pSJv0nR-wZBKBK9YU"',
    "pageInfo": {"totalResults": 1, "resultsPerPage": 1},
    "items": [
        {
            "kind": "youtube#video",
            "etag": '"p4VTdlkQv3HQeTEaXgvLePAydmU/8GTj_EHYgQmPYCDpJbQ4NM6r5B8"',
            "id": "phL7P6gtZRM",
            "snippet": {
                "publishedAt": "2019-10-10T15:00:09Z",
                "channelId": "UCRUULstZRWS1lDvJBzHnkXA",
                "title": "some title",
                "description": "a description",
                "thumbnails": {},
                "channelTitle": "a channel",
                "tags": ["a tag"],
                "categoryId": "24",
                "liveBroadcastContent": "none",
                "localized": {
                    "title": "some title",
                    "description": "a description",
                },
                "defaultAudioLanguage": "en",
            },
            "contentDetails": {
                "duration": "PT17M2S",
                "dimension": "2d",
                "definition": "hd",
                "caption": "true",
                "licensedContent": True,
                "projection": "rectangular",
            },
            "statistics": {
                "viewCount": "68905",
                "likeCount": "4633",
                "dislikeCount": "31",
                "favoriteCount": "0",
                "commentCount": "536",
            },
        }
    ],
}


class TestGetVideoDescription:
    base_url = "https://www.googleapis.com/youtube/v3/"
    api_url = f"{base_url}videos"

    def get_params(self, _id: str, key: str) -> dict[str, str]:
        return {
            "maxResults": "1",
            "id": _id,
            "part": "statistics,contentDetails,snippet",
            "key": key,
        }

    def test_no_key(self, mock_api_keys: MockApiKeys) -> None:
        # pyrefly: ignore[missing-attribute]
        mock_api_keys.config_manager.get_api_key.return_value = None

        with pytest.raises(youtube.NoApiKeyError):
            youtube.get_video_description("foobar")

    @with_mock_api_keys()
    def test_http_error(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(self.get_params(_id="foobar", key="APIKEY"))
            ],
            json={
                "error": {
                    "code": 500,
                    "errors": [{"domain": "foo", "reason": "bar"}],
                }
            },
            status=500,
        )

        with pytest.raises(youtube.APIError, match=r"API Error \(foo/bar\)"):
            youtube.get_video_description("foobar")

    @with_mock_api_keys()
    def test_success(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(
                    self.get_params(_id="phL7P6gtZRM", key="APIKEY")
                )
            ],
            json=video_data,
        )

        result = (
            "\x02some title\x02 - length \x0217m 2s\x02 - "
            "4,633 likes, 31 dislikes (\x0299.3\x02%) - "
            "\x0268,905\x02 views - \x02a channel\x02 on \x022019.10.10\x02"
        )

        assert youtube.get_video_description("phL7P6gtZRM") == result

    @with_mock_api_keys()
    def test_success_no_duration(self, mock_requests: RequestsMock) -> None:
        data = deepcopy(video_data)
        del data["items"][0]["contentDetails"]["duration"]

        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(
                    self.get_params(_id="phL7P6gtZRM", key="APIKEY")
                )
            ],
            json=data,
        )

        result = "\x02some title\x02"

        assert youtube.get_video_description("phL7P6gtZRM") == result

    @with_mock_api_keys()
    def test_success_no_likes(self, mock_requests: RequestsMock) -> None:
        data = deepcopy(video_data)
        del data["items"][0]["statistics"]["likeCount"]

        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(
                    self.get_params(_id="phL7P6gtZRM", key="APIKEY")
                )
            ],
            json=data,
        )

        result = (
            "\x02some title\x02 - length \x0217m 2s\x02 - \x0268,905\x02 views - "
            "\x02a channel\x02 on \x022019.10.10\x02"
        )

        assert youtube.get_video_description("phL7P6gtZRM") == result

    @with_mock_api_keys()
    def test_success_no_dislikes(self, mock_requests: RequestsMock) -> None:
        data = deepcopy(video_data)
        del data["items"][0]["statistics"]["dislikeCount"]

        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(
                    self.get_params(_id="phL7P6gtZRM", key="APIKEY")
                )
            ],
            json=data,
        )

        result = (
            "\x02some title\x02 - length \x0217m 2s\x02 - 4,633 likes - "
            "\x0268,905\x02 views - \x02a channel\x02 on "
            "\x022019.10.10\x02"
        )

        assert youtube.get_video_description("phL7P6gtZRM") == result

    @with_mock_api_keys()
    def test_success_nsfw(self, mock_requests: RequestsMock) -> None:
        data = deepcopy(video_data)
        data["items"][0]["contentDetails"]["contentRating"] = {
            "ytRating": "ytAgeRestricted"
        }

        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(
                    self.get_params(_id="phL7P6gtZRM", key="APIKEY")
                )
            ],
            json=data,
        )

        result = (
            "\x02some title\x02 - length \x0217m 2s\x02 - "
            "4,633 likes, 31 dislikes (\x0299.3\x02%) - "
            "\x0268,905\x02 views - \x02a channel\x02 on \x022019.10.10\x02 - "
            "\x0304NSFW\x0f"
        )

        assert youtube.get_video_description("phL7P6gtZRM") == result

    @with_mock_api_keys()
    def test_no_results(self, mock_requests: RequestsMock) -> None:
        data = deepcopy(video_data)
        del data["items"][0]

        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(
                    self.get_params(_id="phL7P6gtZRM", key="APIKEY")
                )
            ],
            json=data,
        )

        with pytest.raises(youtube.NoResultsError):
            youtube.get_video_description("phL7P6gtZRM")

    @with_mock_api_keys()
    def test_command_error_reply(self, mock_requests: RequestsMock) -> None:
        mock_requests.add(
            "GET",
            "https://www.googleapis.com/youtube/v3/search",
            json={
                "items": [{"id": {"videoId": "foobar"}}],
                "pageInfo": {"totalResults": 1},
            },
        )

        mock_requests.add(
            "GET",
            self.api_url,
            match=[
                query_param_matcher(self.get_params(_id="foobar", key="APIKEY"))
            ],
            json={
                "error": {
                    "code": 500,
                    "errors": [{"domain": "foo", "reason": "bar"}],
                }
            },
            status=500,
        )

        reply = MagicMock()

        with pytest.raises(youtube.APIError):
            youtube.youtube("test video", reply)

        reply.assert_called_with("API Error (foo/bar)")
