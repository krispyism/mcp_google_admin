"""One-time OAuth consent flow that prints a refresh token.

Run `mcp-google-admin auth` with GOOGLE_ADMIN_CLIENT_ID and GOOGLE_ADMIN_CLIENT_SECRET
set. It opens a browser to Google's consent page, catches the redirect on a local port,
and exchanges the code for a refresh token (PKCE, loopback redirect as Google requires
for Desktop app clients).
"""

import base64
import hashlib
import os
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from mcp_google_admin.client import ENV_CLIENT_ID, ENV_CLIENT_SECRET, ENV_REFRESH_TOKEN, TOKEN_URL

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_SCOPE_PREFIX = "https://www.googleapis.com/auth/"
SCOPES = [
    _SCOPE_PREFIX + name
    for name in (
        "admin.directory.user",
        "admin.directory.user.security",
        "admin.directory.group",
        "admin.directory.orgunit",
        "admin.directory.device.mobile",
        "admin.directory.device.chromeos",
        "admin.directory.rolemanagement",
        "admin.directory.customer.readonly",
        "admin.directory.domain.readonly",
        "admin.directory.userschema.readonly",
        "admin.directory.resource.calendar",
        "admin.reports.audit.readonly",
        "admin.reports.usage.readonly",
        "admin.datatransfer",
        "apps.groups.settings",
    )
]


def build_auth_url(client_id: str, redirect_uri: str, code_challenge: str, state: str) -> str:
    return (
        AUTH_URL
        + "?"
        + urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(SCOPES),
                "access_type": "offline",  # ask for a refresh token
                "prompt": "consent",  # always return one, even on re-authorization
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "state": state,
            }
        )
    )


def exchange_code(
    client_id: str, client_secret: str, code: str, redirect_uri: str, code_verifier: str
) -> str:
    response = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        },
    )
    data = response.json()
    if response.is_error or "refresh_token" not in data:
        raise RuntimeError(f"Token exchange failed ({response.status_code}): {data}")
    return data["refresh_token"]


def _redirect_handler(received: dict[str, str]) -> type[BaseHTTPRequestHandler]:
    """A request handler that stores the ?code= or ?error= Google redirects back with."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            if "code" in query or "error" in query:
                received.update(query)
                body = b"Authorization received. You can close this tab."
                self.send_response(200)
            else:  # e.g. /favicon.ico
                body = b""
                self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    return Handler


def run_auth_flow() -> None:
    client_id = os.environ.get(ENV_CLIENT_ID)
    client_secret = os.environ.get(ENV_CLIENT_SECRET)
    if not client_id or not client_secret:
        sys.exit(f"Set {ENV_CLIENT_ID} and {ENV_CLIENT_SECRET} first.")

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    state = secrets.token_urlsafe(16)

    result: dict[str, str] = {}
    with HTTPServer(("127.0.0.1", 0), _redirect_handler(result)) as server:
        redirect_uri = f"http://127.0.0.1:{server.server_port}"
        url = build_auth_url(client_id, redirect_uri, challenge.decode().rstrip("="), state)
        print("Opening your browser to sign in. If it doesn't open, visit:\n\n" + url + "\n")
        webbrowser.open(url)
        while not result:  # ignore stray requests such as /favicon.ico
            server.handle_request()

    if "error" in result:
        sys.exit(f"Authorization failed: {result['error']}")
    if result.get("state") != state:
        sys.exit("Authorization failed: state mismatch (possible stale or forged redirect).")

    refresh_token = exchange_code(client_id, client_secret, result["code"], redirect_uri, verifier)
    print(f"Success. Set this in your MCP config:\n\n{ENV_REFRESH_TOKEN}={refresh_token}\n")
