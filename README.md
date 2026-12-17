# mcp-google-admin

An MCP server that lets an LLM administer a Google Workspace account through the Admin SDK: users, groups and group settings, org units, mobile and ChromeOS devices, admin roles, calendar resources, data transfers, and audit and usage reports.

It wraps four Google APIs: Directory, Reports, Groups Settings, and Data Transfer. It authenticates as a Workspace admin with OAuth2 (client ID, client secret, and refresh token).

## Setup

### 1. Create the OAuth client (once)

Sign in to the Google Cloud console as a Workspace super admin.

1. Create or pick a project at https://console.cloud.google.com.
2. In **APIs & Services → Library**, enable **Admin SDK API** and **Groups Settings API**.
3. In **Google Auth Platform → Branding**, set an app name and support email.
4. In **Google Auth Platform → Audience**, choose **Internal**. That limits the app to your Workspace, needs no verification, and its refresh tokens don't expire after 7 days.
5. In **Google Auth Platform → Clients → Create client**, choose **Desktop app**. Keep the client ID and secret.

### 2. Install

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```bash
cd /path/to/mcp_google_admin
uv sync
```

### 3. Get a refresh token (once)

Run this in a terminal, with the client ID and secret from step 1:

```bash
GOOGLE_ADMIN_CLIENT_ID=... GOOGLE_ADMIN_CLIENT_SECRET=... uv run mcp-google-admin auth
```

A browser opens on Google's consent page. Sign in as the admin the server should act as and approve the scopes. The terminal then prints `GOOGLE_ADMIN_REFRESH_TOKEN=...`. Treat it like a password: anyone holding it, plus the client secret, has that admin's access.

If your org restricts third-party apps and the sign-in is blocked, trust the app in **Admin console → Security → Access and data control → API controls → Manage app access**.

### 4. Add the server to Claude

**Claude Desktop:** edit `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "google-admin": {
      "command": "uv",
      "args": ["--directory", "/path/to/mcp_google_admin", "run", "mcp-google-admin"],
      "env": {
        "GOOGLE_ADMIN_CLIENT_ID": "...",
        "GOOGLE_ADMIN_CLIENT_SECRET": "...",
        "GOOGLE_ADMIN_REFRESH_TOKEN": "..."
      }
    }
  }
}
```

Restart Claude Desktop afterwards.

**Claude Code:**

```bash
claude mcp add google-admin --scope user \
  -e GOOGLE_ADMIN_CLIENT_ID=... \
  -e GOOGLE_ADMIN_CLIENT_SECRET=... \
  -e GOOGLE_ADMIN_REFRESH_TOKEN=... \
  -- uv --directory /path/to/mcp_google_admin run mcp-google-admin
```

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `GOOGLE_ADMIN_CLIENT_ID` | yes | OAuth client ID (Desktop app) |
| `GOOGLE_ADMIN_CLIENT_SECRET` | yes | OAuth client secret |
| `GOOGLE_ADMIN_REFRESH_TOKEN` | yes | From `mcp-google-admin auth` |
| `GOOGLE_ADMIN_CUSTOMER_ID` | no | Workspace customer ID. Default `my_customer`, meaning the signed-in admin's own account |

## OAuth scopes

`mcp-google-admin auth` requests these scopes, all under `https://www.googleapis.com/auth/`:

`admin.directory.user`, `admin.directory.user.security`, `admin.directory.group`, `admin.directory.orgunit`, `admin.directory.device.mobile`, `admin.directory.device.chromeos`, `admin.directory.rolemanagement`, `admin.directory.customer.readonly`, `admin.directory.domain.readonly`, `admin.directory.userschema.readonly`, `admin.directory.resource.calendar`, `admin.reports.audit.readonly`, `admin.reports.usage.readonly`, `admin.datatransfer`, `apps.groups.settings`

The admin who signs in also needs the matching admin privileges. A super admin has all of them.

## Tools

Read tools (`get_*`) are marked read-only. Write tools (`manage_*`) are marked destructive, and the risky actions refuse to run until their `confirm_*` parameter is true.

| Area | Read | Write |
|---|---|---|
| Users | `get_users`, `get_user_access` | `manage_users`, `manage_user_aliases`, `manage_user_security` |
| Groups | `get_groups`, `get_group_members`, `get_group_settings` | `manage_groups`, `manage_group_members`, `manage_group_settings` |
| Org units | `get_org_units` | `manage_org_units` |
| Devices | `get_mobile_devices`, `get_chromeos_devices`, `get_chromeos_command_result` | `manage_mobile_devices`, `manage_chromeos_devices` |
| Admin roles | `get_admin_roles`, `get_admin_privileges`, `get_role_assignments` | `manage_role_assignments`, `manage_admin_roles` |
| Account | `get_account_info`, `get_user_schemas` | — |
| Reports | `get_activity_report`, `get_usage_report` | — |
| Data transfer | `get_data_transfers`, `get_transfer_applications` | `manage_data_transfers` |
| Calendar resources | `get_calendar_resources` | `manage_calendar_resources` |

Actions that need confirmation: deleting users, groups, org units, roles and calendar resources; wiping, deleting, deprovisioning or powerwashing devices; removing group members; turning off 2-step verification; granting or revoking super admin; removing role assignments; starting a data transfer.

## Behavior notes

- **Pagination:** Google uses page tokens. List tools take `max_results` and `page_token`, and return `next_page_token` when more results exist. `fetch_all=true` follows every page, up to 100 pages.
- **Retries:** Rate-limit responses are retried up to 5 times with exponential backoff. That means 429, and 403 with reason `rateLimitExceeded`, `userRateLimitExceeded` or `quotaExceeded`. Reads are also retried on 5xx and network errors. Writes are not, because the change may already have been applied; they're retried only when the connection never opened. Other 403s are permission errors and fail immediately. Errors say when retries were exhausted.
- **Groups Settings** answers in XML unless asked for JSON (the server always sends `alt=json`). Its yes/no values are the strings `"true"` and `"false"`.
- **User search** can lag up to 36 hours behind changes. Fetching one user by email is always current.
- **Usage reports** are dated in Pacific time and lag a few days. Missing data comes back as `warnings`, not as an error.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format .
```
