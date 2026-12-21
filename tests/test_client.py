import httpx
import pytest
from conftest import sent_params
from fastmcp.exceptions import ToolError

from mcp_google_admin import client as client_module
from mcp_google_admin.client import DIRECTORY, GoogleAdminClient, GoogleAPIError
from mcp_google_admin.server import get_client

URL = f"{DIRECTORY}/users"


def google_error(status, reason, message="boom"):
    return httpx.Response(
        status, json={"error": {"code": status, "message": message, "errors": [{"reason": reason}]}}
    )


async def test_two_calls_send_bearer_and_refresh_token_once(api):
    route = api.get(URL).respond(json={"users": []})
    client = get_client()
    await client.get(URL)
    await client.get(URL)
    assert route.calls.last.request.headers["Authorization"] == "Bearer access-token"
    assert api.routes[0].call_count == 1  # token endpoint


async def test_429_is_retried_then_succeeds(api):
    route = api.get(URL).mock(
        side_effect=[google_error(429, "rateLimitExceeded"), httpx.Response(200, json={"ok": 1})]
    )
    assert await get_client().get(URL) == {"ok": 1}
    assert route.call_count == 2


async def test_403_with_rate_limit_reason_is_retried(api):
    route = api.get(URL).mock(
        side_effect=[google_error(403, "userRateLimitExceeded"), httpx.Response(200, json={})]
    )
    await get_client().get(URL)
    assert route.call_count == 2


async def test_403_forbidden_fails_without_retry(api):
    route = api.get(URL).mock(return_value=google_error(403, "forbidden", "Not Authorized"))
    with pytest.raises(GoogleAPIError, match=r"403 \(forbidden\): Not Authorized") as caught:
        await get_client().get(URL)
    assert route.call_count == 1
    assert "gave up" not in str(caught.value)


async def test_persistent_503_reports_retries_exhausted(api):
    route = api.get(URL).mock(return_value=google_error(503, "backendError", "try later"))
    with pytest.raises(GoogleAPIError, match=r"gave up after 5 attempts") as caught:
        await get_client().get(URL)
    assert route.call_count == client_module.MAX_ATTEMPTS
    assert caught.value.status == 503
    assert str(caught.value).count("Google API error") == 1


async def test_html_success_body_returns_status_and_snippet(api):
    api.get(URL).respond(200, text="<html>Gateway page</html>")
    with pytest.raises(GoogleAPIError, match=r"not JSON.*Gateway page"):
        await get_client().get(URL)


async def test_html_error_body_reports_snippet_after_retries(api):
    api.get(URL).respond(502, text="<html>Bad Gateway</html>")
    with pytest.raises(GoogleAPIError, match=r"502.*Bad Gateway.*gave up"):
        await get_client().get(URL)


async def test_204_no_content_returns_empty_dict(api):
    api.delete(f"{URL}/a@x.com").respond(204)
    assert await get_client().delete(f"{URL}/a@x.com") == {}


async def test_401_refreshes_token_once_and_retries(api):
    route = api.get(URL).mock(side_effect=[httpx.Response(401), httpx.Response(200, json={"a": 1})])
    assert await get_client().get(URL) == {"a": 1}
    assert route.call_count == 2
    assert api.routes[0].call_count == 2  # initial token + forced refresh


async def test_rejected_refresh_token_says_to_rerun_auth(api):
    api.routes[0].respond(
        400,
        json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."},
    )
    with pytest.raises(GoogleAPIError, match=r"invalid_grant.*mcp-google-admin auth"):
        await get_client().get(URL)


async def test_transport_error_is_retried_then_succeeds(api):
    route = api.get(URL).mock(
        side_effect=[httpx.ConnectError("down"), httpx.Response(200, json={})]
    )
    await get_client().get(URL)
    assert route.call_count == 2


async def test_one_page_returns_next_token_and_honors_page_token(api):
    route = api.get(URL).respond(json={"users": [{"id": "1"}], "nextPageToken": "p3"})
    result = await get_client().list_pages(URL, "users", max_results=50, page_token="p2")
    assert sent_params(route) == {"maxResults": "50", "pageToken": "p2"}
    assert result == {"users": [{"id": "1"}], "count": 1, "next_page_token": "p3"}


async def test_fetch_all_follows_every_page(api):
    api.get(URL, params={"pageToken": "p2"}).respond(json={"users": [{"id": "2"}]})
    api.get(URL).respond(json={"users": [{"id": "1"}], "nextPageToken": "p2"})
    result = await get_client().list_pages(URL, "users", fetch_all=True)
    assert result == {"users": [{"id": "1"}, {"id": "2"}], "count": 2}


async def test_fetch_all_stops_at_max_pages(api, monkeypatch):
    monkeypatch.setattr(client_module, "MAX_PAGES", 3)
    route = api.get(URL).respond(json={"users": [{"id": "x"}], "nextPageToken": "again"})
    result = await get_client().list_pages(URL, "users", fetch_all=True)
    assert route.call_count == 3
    assert result["count"] == 3
    assert result["next_page_token"] == "again"
    assert "Stopped after 3 pages" in result["note"]


async def test_list_pages_passes_through_api_warnings(api):
    warning = {"code": "200", "message": "Data for date 2026-12-16 is not available"}
    api.get(URL).respond(json={"usageReports": [], "warnings": [warning]})
    result = await get_client().list_pages(URL, "usageReports")
    assert result["warnings"] == [warning]


def test_missing_env_vars_are_named(monkeypatch):
    monkeypatch.delenv("GOOGLE_ADMIN_REFRESH_TOKEN")
    with pytest.raises(ToolError, match=r"GOOGLE_ADMIN_REFRESH_TOKEN.*mcp-google-admin auth"):
        GoogleAdminClient.from_env()


def test_customer_param_omitted_for_my_customer(monkeypatch):
    assert GoogleAdminClient.from_env().customer_param() == {}
    monkeypatch.setenv("GOOGLE_ADMIN_CUSTOMER_ID", "C0123abc")
    assert GoogleAdminClient.from_env().customer_param() == {"customerId": "C0123abc"}


async def test_network_failure_after_retries_says_google_unreachable(api):
    api.get(URL).mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(GoogleAPIError, match=r"^Could not reach the Google API.*gave up after 5"):
        await get_client().get(URL)


async def test_post_5xx_is_not_retried(api):
    route = api.post(URL).mock(return_value=google_error(503, "backendError"))
    with pytest.raises(GoogleAPIError, match=r"503"):
        await get_client().post(URL, {"primaryEmail": "a@x.com"})
    assert route.call_count == 1


async def test_post_rate_limit_is_retried(api):
    route = api.post(URL).mock(
        side_effect=[google_error(429, "rateLimitExceeded"), httpx.Response(200, json={})]
    )
    await get_client().post(URL, {})
    assert route.call_count == 2


async def test_post_read_timeout_is_not_retried_and_says_check_state(api):
    route = api.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(GoogleAPIError, match=r"may or may not have been applied"):
        await get_client().post(URL, {})
    assert route.call_count == 1


async def test_post_connect_error_is_retried(api):
    route = api.post(URL).mock(
        side_effect=[httpx.ConnectError("down"), httpx.Response(200, json={})]
    )
    await get_client().post(URL, {})
    assert route.call_count == 2


async def test_kind_and_etag_are_stripped_at_every_level(api):
    api.get(URL).respond(
        json={
            "kind": "admin#directory#users",
            "etag": '"e1"',
            "users": [{"kind": "admin#directory#user", "etags": '"e2"', "id": "1"}],
        }
    )
    assert await get_client().get(URL) == {"users": [{"id": "1"}]}
