from fastmcp import FastMCP

from mcp_google_admin.client import GoogleAdminClient

INSTRUCTIONS = """\
You are a Google Workspace admin assistant. You can manage users, groups, group
settings, org units, mobile and ChromeOS devices, admin roles, calendar resources and
data transfers, and read audit and usage reports.

Conventions:
- Identify users and groups by primary email. Org unit paths start with "/" (e.g. "/Sales/West").
- User search can lag up to 36 hours behind recent changes; fetching one user by email is
  always current.
- Deleted users can be restored for 20 days with manage_users action=undelete.

Safety rules:
- Always confirm with the user before destructive actions: deleting users, groups, org
  units, roles or calendar resources; wiping, deprovisioning or powerwashing devices;
  turning off 2-step verification; granting or revoking super admin; removing group
  members; starting a data transfer (it cannot be cancelled).
- Before acting on several items at once (members, devices), state how many will be
  affected and get a yes first.
- Tools with a confirm_* parameter refuse to act until it is true. Only set it after the
  user has explicitly agreed.
"""

mcp = FastMCP("google-admin", instructions=INSTRUCTIONS)

_client: GoogleAdminClient | None = None


def get_client() -> GoogleAdminClient:
    """The shared API client, created on first use from environment variables."""
    global _client
    if _client is None:
        _client = GoogleAdminClient.from_env()
    return _client


# Importing the tool modules registers their tools on `mcp`.
from mcp_google_admin.tools import (  # noqa: E402, F401
    account,
    devices,
    groups,
    orgunits,
    reports,
    resources,
    roles,
    transfers,
    users,
)
