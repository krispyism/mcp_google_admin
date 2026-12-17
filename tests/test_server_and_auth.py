from urllib.parse import parse_qs, urlparse

import pytest
import respx
from fastmcp import Client

from mcp_google_admin.auth import SCOPES, build_auth_url, exchange_code
from mcp_google_admin.client import TOKEN_URL
from mcp_google_admin.server import mcp


async def test_tool_annotations_match_read_write_naming():
    async with Client(mcp) as client:
        tools = await client.list_tools()
    assert len(tools) == 32
    for tool in tools:
        hints = tool.annotations
        if tool.name.startswith("get_"):
            assert hints.read_only_hint is True, tool.name
        else:
            assert tool.name.startswith("manage_"), tool.name
            assert (hints.read_only_hint, hints.destructive_hint) == (False, True), tool.name


def test_auth_url_requests_offline_access_with_pkce():
    url = build_auth_url("cid", "http://127.0.0.1:5000", "challenge", "state1")
    query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert query["access_type"] == "offline"
    assert query["prompt"] == "consent"
    assert query["code_challenge_method"] == "S256"
    assert query["scope"].split() == SCOPES
    assert query["redirect_uri"] == "http://127.0.0.1:5000"


@respx.mock
def test_code_exchange_returns_refresh_token():
    route = respx.post(TOKEN_URL).respond(json={"access_token": "a", "refresh_token": "r"})
    assert exchange_code("cid", "secret", "code", "http://127.0.0.1:5000", "verifier") == "r"
    assert b"code_verifier=verifier" in route.calls.last.request.content


@respx.mock
def test_code_exchange_without_refresh_token_raises():
    respx.post(TOKEN_URL).respond(400, json={"error": "invalid_grant"})
    with pytest.raises(RuntimeError, match=r"invalid_grant"):
        exchange_code("cid", "secret", "code", "http://127.0.0.1:5000", "verifier")


def test_redirect_handler_captures_code_and_ignores_favicon():
    import threading
    import urllib.request
    from http.server import HTTPServer

    from mcp_google_admin.auth import _redirect_handler

    received: dict[str, str] = {}
    with HTTPServer(("127.0.0.1", 0), _redirect_handler(received)) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=lambda: [server.handle_request() for _ in range(2)])
        thread.start()
        try:
            urllib.request.urlopen(f"{base}/favicon.ico")
        except urllib.error.HTTPError as error:
            assert error.code == 404
        urllib.request.urlopen(f"{base}/?code=abc&state=s1")
        thread.join(timeout=5)
    assert received == {"code": "abc", "state": "s1"}
