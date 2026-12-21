"""Async HTTP client for the Google Workspace Admin APIs.

One shared httpx.AsyncClient, OAuth2 refresh-token auth, retries with exponential
backoff for rate limits and server errors, and nextPageToken pagination.
"""

import asyncio
import os
import time
from typing import Any
from urllib.parse import quote

import httpx
from fastmcp.exceptions import ToolError
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

TOKEN_URL = "https://oauth2.googleapis.com/token"
DIRECTORY = "https://admin.googleapis.com/admin/directory/v1"
REPORTS = "https://admin.googleapis.com/admin/reports/v1"
DATA_TRANSFER = "https://admin.googleapis.com/admin/datatransfer/v1"
GROUPS_SETTINGS = "https://www.googleapis.com/groups/v1/groups"

ENV_CLIENT_ID = "GOOGLE_ADMIN_CLIENT_ID"
ENV_CLIENT_SECRET = "GOOGLE_ADMIN_CLIENT_SECRET"
ENV_REFRESH_TOKEN = "GOOGLE_ADMIN_REFRESH_TOKEN"
ENV_CUSTOMER_ID = "GOOGLE_ADMIN_CUSTOMER_ID"
DEFAULT_CUSTOMER_ID = "my_customer"

MAX_PAGES = 100
MAX_ATTEMPTS = 5
BODY_SNIPPET_CHARS = 500
# Google reports some rate limits as 403 with one of these reasons; any other 403 is a
# permission problem and must not be retried.
RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}
# Network failures where the request never reached Google, so even a write can be resent.
NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)


def seg(value: str) -> str:
    """Percent-encode one URL path segment (keeps '@' so emails stay readable)."""
    return quote(value, safe="@")


class GoogleAPIError(ToolError):
    """A Google API call failed. The message is what the LLM sees."""

    def __init__(self, status: int, message: str, reason: str | None = None, attempts: int = 1):
        self.status = status
        self.message = message
        self.reason = reason
        self.attempts = attempts
        detail = f"Google API error {status}" if status else "Could not reach the Google API"
        if reason:
            detail += f" ({reason})"
        detail += f": {message}"
        if attempts > 1:
            detail += f" [gave up after {attempts} attempts; the API kept rate-limiting or failing]"
        super().__init__(detail)


class _Retryable(Exception):
    """Raised inside the retry loop for a response worth retrying."""

    def __init__(self, error: GoogleAPIError):
        self.error = error


def _parse_json(response: httpx.Response) -> dict[str, Any]:
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        raise GoogleAPIError(
            response.status_code,
            "response was not JSON (often a gateway or proxy error page): "
            + response.text[:BODY_SNIPPET_CHARS],
        ) from None


# Google tags every object with its type and a cache version (calendar resources spell it
# "etags"). No tool uses them, and they are about half of a typical response.
API_METADATA_KEYS = {"kind", "etag", "etags"}


def _strip_metadata(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_metadata(v) for k, v in value.items() if k not in API_METADATA_KEYS}
    if isinstance(value, list):
        return [_strip_metadata(item) for item in value]
    return value


def _error_from_response(response: httpx.Response) -> GoogleAPIError:
    try:
        error = response.json().get("error", {})
    except ValueError:
        return GoogleAPIError(response.status_code, response.text[:BODY_SNIPPET_CHARS])
    if isinstance(error, str):  # OAuth token endpoint: {"error": "invalid_grant", ...}
        return GoogleAPIError(
            response.status_code, response.json().get("error_description", ""), error
        )
    reasons = [e.get("reason") for e in error.get("errors", []) if e.get("reason")]
    return GoogleAPIError(
        response.status_code,
        error.get("message", response.text[:BODY_SNIPPET_CHARS]),
        reasons[0] if reasons else error.get("status"),
    )


def _is_retryable(method: str, response: httpx.Response, error: GoogleAPIError) -> bool:
    """Rate-limit rejections are always safe to retry: Google refused the request. A 5xx
    is retried only for GET, because a write may have been applied before it failed."""
    if response.status_code == 429:
        return True
    if response.status_code == 403:
        return error.reason in RATE_LIMIT_REASONS
    return response.status_code >= 500 and method == "GET"


class GoogleAdminClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        customer_id: str = DEFAULT_CUSTOMER_ID,
    ):
        self.customer_id = customer_id
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._http = httpx.AsyncClient(timeout=60.0)
        self._access_token: str | None = None
        self._expires_at = 0.0
        self._token_lock = asyncio.Lock()

    @classmethod
    def from_env(cls) -> "GoogleAdminClient":
        names = (ENV_CLIENT_ID, ENV_CLIENT_SECRET, ENV_REFRESH_TOKEN)
        missing = [name for name in names if not os.environ.get(name)]
        if missing:
            raise ToolError(
                f"Missing environment variables: {', '.join(missing)}. Set the OAuth client ID "
                "and secret from Google Cloud, then run `mcp-google-admin auth` to get a "
                "refresh token."
            )
        return cls(
            os.environ[ENV_CLIENT_ID],
            os.environ[ENV_CLIENT_SECRET],
            os.environ[ENV_REFRESH_TOKEN],
            os.environ.get(ENV_CUSTOMER_ID) or DEFAULT_CUSTOMER_ID,
        )

    def customer_param(self) -> dict[str, str]:
        """customerId query param for Reports and Data Transfer, which default to the
        admin's own account and don't document the my_customer alias."""
        if self.customer_id == DEFAULT_CUSTOMER_ID:
            return {}
        return {"customerId": self.customer_id}

    async def _token(self, force_refresh: bool = False) -> str:
        async with self._token_lock:
            if force_refresh or not self._access_token or time.monotonic() >= self._expires_at:
                response = await self._http.post(
                    TOKEN_URL,
                    data={
                        "grant_type": "refresh_token",
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                        "refresh_token": self._refresh_token,
                    },
                )
                if response.is_error:
                    error = _error_from_response(response)
                    raise GoogleAPIError(
                        response.status_code,
                        f"could not refresh the OAuth access token: {error.message}. If the "
                        "refresh token was revoked or expired, run `mcp-google-admin auth` again.",
                        error.reason,
                    )
                data = _parse_json(response)
                self._access_token = data["access_token"]
                # Refresh a minute early so a token never expires mid-request.
                self._expires_at = time.monotonic() + data.get("expires_in", 3600) - 60
            return self._access_token

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        response = await self._http.request(
            method, url, headers={"Authorization": f"Bearer {await self._token()}"}, **kwargs
        )
        if response.status_code == 401:  # token revoked or expired early: refresh once
            token = await self._token(force_refresh=True)
            response = await self._http.request(
                method, url, headers={"Authorization": f"Bearer {token}"}, **kwargs
            )
        return response

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        kwargs = {"params": params, "json": json}
        # A write that timed out may already have happened, so only retry it when the
        # connection was never made.
        network_retry = httpx.TransportError if method == "GET" else NOT_SENT_ERRORS
        try:
            async for attempt in AsyncRetrying(
                retry=retry_if_exception_type((_Retryable, network_retry)),
                stop=stop_after_attempt(MAX_ATTEMPTS),
                wait=wait_exponential_jitter(initial=1, max=30),
            ):
                with attempt:
                    response = await self._send(method, url, **kwargs)
                    if response.is_error:
                        error = _error_from_response(response)
                        if _is_retryable(method, response, error):
                            raise _Retryable(error)
                        raise error
                    return _strip_metadata(_parse_json(response))
        except RetryError as exhausted:
            last = exhausted.last_attempt.exception()
            if isinstance(last, _Retryable):
                raise GoogleAPIError(
                    last.error.status, last.error.message, last.error.reason, MAX_ATTEMPTS
                ) from None
            raise GoogleAPIError(
                0, f"network error: {last!r}", "transport_error", MAX_ATTEMPTS
            ) from None
        except httpx.TransportError as error:  # a write that failed mid-flight
            raise GoogleAPIError(
                0,
                f"network error during {method}: {error!r}. The change may or may not have "
                "been applied; check its current state before trying again.",
                "transport_error",
            ) from None
        raise AssertionError("unreachable")  # pragma: no cover

    async def get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self.request("GET", url, params=params)

    async def post(self, url: str, json: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self.request("POST", url, json=json)

    async def patch(self, url: str, json: dict[str, Any]) -> dict[str, Any]:
        return await self.request("PATCH", url, json=json)

    async def delete(self, url: str) -> dict[str, Any]:
        return await self.request("DELETE", url)

    async def list_pages(
        self,
        url: str,
        items_key: str,
        *,
        params: dict[str, Any] | None = None,
        max_results: int | None = None,
        page_token: str | None = None,
        fetch_all: bool = False,
    ) -> dict[str, Any]:
        """Fetch one page, or every page up to MAX_PAGES when fetch_all is set.

        Returns {items_key: [...], "count": n} plus "next_page_token" when more results
        exist, and any "warnings" the API attached (Reports uses these for missing data).
        """
        query = {k: v for k, v in (params or {}).items() if v is not None}
        if max_results is not None:
            query["maxResults"] = max_results
        if page_token:
            query["pageToken"] = page_token

        items: list[Any] = []
        warnings: list[Any] = []
        for _ in range(MAX_PAGES):
            data = await self.get(url, query)
            items.extend(data.get(items_key, []))
            warnings.extend(data.get("warnings", []))
            next_token = data.get("nextPageToken")
            if not fetch_all or not next_token:
                break
            query["pageToken"] = next_token

        result: dict[str, Any] = {items_key: items, "count": len(items)}
        if next_token:
            result["next_page_token"] = next_token
            if fetch_all:
                result["note"] = f"Stopped after {MAX_PAGES} pages; pass next_page_token to go on."
        if warnings:
            result["warnings"] = warnings
        return result

    async def user_id(self, user_key: str) -> str:
        """Resolve an email or alias to the user's numeric ID."""
        user = await self.get(f"{DIRECTORY}/users/{seg(user_key)}")
        return user["id"]
