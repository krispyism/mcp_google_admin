import json

import pytest
import respx
from tenacity import wait_none

from mcp_google_admin import client as client_module
from mcp_google_admin import server
from mcp_google_admin.client import TOKEN_URL


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("GOOGLE_ADMIN_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_ADMIN_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("GOOGLE_ADMIN_REFRESH_TOKEN", "refresh-token")
    monkeypatch.delenv("GOOGLE_ADMIN_CUSTOMER_ID", raising=False)
    monkeypatch.setattr(client_module, "wait_exponential_jitter", lambda **_: wait_none())
    monkeypatch.setattr(server, "_client", None)


@pytest.fixture
def api():
    with respx.mock(assert_all_called=False) as mock:
        mock.post(TOKEN_URL).respond(json={"access_token": "access-token", "expires_in": 3600})
        yield mock


def sent_json(route) -> dict:
    return json.loads(route.calls.last.request.content)


def sent_params(route) -> dict:
    return dict(route.calls.last.request.url.params)
