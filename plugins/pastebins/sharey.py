from contextlib import suppress
from typing import Final

import requests
from pydantic import BaseModel, ValidationError
from requests import HTTPError, RequestException
from typing_extensions import override

from cloudbot import hook
from cloudbot.util.web import (
    Pastebin,
    ServiceError,
    ServiceHTTPError,
    Syntax,
    pastebins,
)

# Longer pastes are rejected, "Max paste: 1,000,000 chars"
# https://sharey.org/faq
MAX_PASTE_LENGTH: Final = 1_000_000
TRUNCATED_MESSAGE: Final = (
    f"\n[Truncated, the limit is {MAX_PASTE_LENGTH:,} characters]"
)


class ShareyPasteResponse(BaseModel, extra="forbid"):
    error: str | None = None
    url: str | None = None
    urls: list[str] | None = None


class ShareyPasteRequest(BaseModel, extra="forbid"):
    content: str
    expiry: str | None = None
    burn_after_view: bool | None = None
    password: str | None = None
    syntax: str | None = None


class ShareyApiError(ServiceError):
    pass


_sharey_syntax_map = {
    Syntax.MARKDOWN: "markdown",
    Syntax.PYTHON: "python",
    Syntax.TEXT: None,
}


class Sharey(Pastebin):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.url = base_url

    @override
    def paste(self, data: str | bytes, syntax: Syntax) -> str:
        request_data = ShareyPasteRequest(
            content=data, syntax=_sharey_syntax_map.get(syntax)
        )
        # The limit is in characters, so this has to be done after decoding
        if len(request_data.content) > MAX_PASTE_LENGTH:
            end = MAX_PASTE_LENGTH - len(TRUNCATED_MESSAGE)
            request_data.content = (
                request_data.content[:end] + TRUNCATED_MESSAGE
            )

        try:
            with requests.post(
                self.url,
                json=request_data.model_dump(
                    exclude_none=True, exclude_unset=True
                ),
            ) as response:
                try:
                    resp_data = ShareyPasteResponse.model_validate_json(
                        response.text
                    )
                except ValidationError:
                    response.raise_for_status()
                    # If raise_for_status() didn't raise, we got an invalid shape but still got a 200, so raise the validation error
                    raise

                if resp_data.error is None:
                    # Api reported success, so raise_for_status(), just to make sure
                    response.raise_for_status()
        except HTTPError as e:
            r = e.response
            if r is None:
                raise ServiceError(
                    e.request, "HTTP error with no response"
                ) from e

            raise ServiceHTTPError(r.reason, r) from e
        except RequestException as e:
            raise ServiceError(e.request, "Connection error occurred") from e
        except ValidationError as e:
            raise ServiceError(
                None, "Failed to validate sharey response"
            ) from e

        if resp_data.error is not None:
            raise ShareyApiError(None, resp_data.error)

        if resp_data.url is None:
            if resp_data.urls:
                return resp_data.urls[0]

            raise ShareyApiError(None, "Sharey API returned no URL")

        return resp_data.url


@hook.on_start()
def register() -> None:
    pastebins.register("sharey", Sharey("https://sharey.org/api/paste"))


@hook.on_stop()
def unregister() -> None:
    with suppress(KeyError):
        pastebins.remove("sharey")
