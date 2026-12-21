"""Reports: audit activity events and daily usage statistics (read-only)."""

from typing import Any, Literal

from mcp_google_admin.client import REPORTS, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import READ_ONLY, check_params

Application = Literal[
    "access_evaluation",
    "access_transparency",
    "admin",
    "admin_data_action",
    "assignments",
    "calendar",
    "chat",
    "chrome",
    "chrome_sync",
    "classroom",
    "cloud_search",
    "contacts",
    "context_aware_access",
    "data_migration",
    "data_studio",
    "directory_sync",
    "drive",
    "gcp",
    "gemini_in_workspace_apps",
    "gemini_notebook",
    "gmail",
    "gplus",
    "graduation",
    "groups",
    "groups_enterprise",
    "jamboard",
    "keep",
    "ldap",
    "login",
    "meet",
    "meet_hardware",
    "mobile",
    "profile",
    "rules",
    "saml",
    "takeout",
    "tasks",
    "token",
    "user_accounts",
    "vault",
    "voice",
    "workspace_studio",
]


@mcp.tool(annotations=READ_ONLY)
async def get_activity_report(
    application: Application,
    user_key: str = "all",
    event_name: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    actor_ip_address: str | None = None,
    filters: str | None = None,
    org_unit_id: str | None = None,
    group_id_filter: str | None = None,
    max_results: int = 1000,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get audit log events for one application, newest first.

    Common applications: login (sign-ins, failures, suspicious logins), admin (Admin
    console changes), drive (file views, edits, sharing), token (third-party app
    authorizations), groups, mobile, user_accounts (password and 2SV changes), saml,
    gmail, meet, calendar, chrome.
    - user_key: "all" (default) or a user's email/ID (not a deleted user).
    - event_name: one event, e.g. login_failure, login_success, suspicious_login (login);
      CREATE_USER, CHANGE_PASSWORD, GRANT_ADMIN_PRIVILEGE (admin); download, edit,
      change_user_access (drive); authorize (token).
    - start_time / end_time: RFC 3339, e.g. "2026-12-01T00:00:00Z". gmail requires both,
      no more than 30 days apart.
    - actor_ip_address: only events from this IPv4/IPv6 address.
    - filters: event parameter conditions, comma-separated, e.g.
      "doc_id==12345" or "login_type==exchange". Operators: == <> < <= > >=.
      Needs event_name. Limited to 250 filtered queries per minute.
    - org_unit_id / group_id_filter: only actors in this org unit ID / these group IDs
      (group IDs comma-separated, e.g. "id:abc123,id:def456").
    - Pagination: max_results 1-1000 (default 1000), page_token, or fetch_all=true.
    """
    client = get_client()
    return await client.list_pages(
        f"{REPORTS}/activity/users/{seg(user_key)}/applications/{application}",
        "items",
        params={
            **client.customer_param(),
            "eventName": event_name,
            "startTime": start_time,
            "endTime": end_time,
            "actorIpAddress": actor_ip_address,
            "filters": filters,
            "orgUnitID": org_unit_id,
            "groupIdFilter": group_id_filter,
        },
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_usage_report(
    date: str,
    user_key: str | None = None,
    parameters: str | None = None,
    filters: str | None = None,
    org_unit_id: str | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get daily usage statistics for the whole account, or per user.

    - date: "YYYY-MM-DD" in Pacific time. Data usually lags a few days: a date with no
      data yet fails with "Data for dates later than <date> is not yet available", and a
      date with partial data comes back with "warnings" naming the missing apps. Use an
      earlier date for complete numbers.
    - user_key: omit for account-wide totals; "all" for every user; or one user's email.
    - parameters: limit the stats returned, comma-separated "app:name", e.g.
      "accounts:num_users,accounts:num_30day_logins,gmail:num_emails_received,
      drive:num_items_created" (account) or "accounts:last_login_time,
      accounts:used_quota_in_mb,accounts:is_2sv_enrolled,gmail:last_interaction_time"
      (per user).
    - filters (per user only): e.g. "accounts:last_login_time<2026-06-01T00:00:00.000Z".
    - org_unit_id (per user only): only users in this org unit ID.
    - max_results (per user only): 1-1000, default 1000.
    - page_token / fetch_all: pagination.
    """
    client = get_client()
    if user_key is None:
        check_params(
            "The account-wide report (no user_key)",
            {"filters": filters, "org_unit_id": org_unit_id, "max_results": max_results},
        )
        url = f"{REPORTS}/usage/dates/{seg(date)}"
        params = {**client.customer_param(), "parameters": parameters}
    else:
        url = f"{REPORTS}/usage/users/{seg(user_key)}/dates/{seg(date)}"
        params = {
            **client.customer_param(),
            "parameters": parameters,
            "filters": filters,
            "orgUnitID": org_unit_id,
        }
    return await client.list_pages(
        url,
        "usageReports",
        params=params,
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )
