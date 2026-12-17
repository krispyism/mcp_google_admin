"""Users: search, read, create, update, suspend, delete, aliases and sign-in security."""

import secrets
from typing import Any, Literal

from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import (
    READ_ONLY,
    WRITE,
    check_params,
    merge_fields,
    require_confirmation,
)

USER_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    # action: (required params, optional params)
    "create": (
        {"primary_email", "given_name", "family_name"},
        {"password", "org_unit_path", "change_password_at_next_login", "extra_fields"},
    ),
    "update": (
        {"user_key"},
        {
            "primary_email",
            "given_name",
            "family_name",
            "password",
            "org_unit_path",
            "change_password_at_next_login",
            "extra_fields",
        },
    ),
    "suspend": ({"user_key"}, set()),
    "unsuspend": ({"user_key"}, set()),
    "delete": ({"user_key"}, {"confirm_delete"}),
    "undelete": ({"user_key"}, {"org_unit_path"}),
    "make_super_admin": ({"user_key"}, {"confirm_super_admin"}),
    "revoke_super_admin": ({"user_key"}, {"confirm_super_admin"}),
}


@mcp.tool(annotations=READ_ONLY)
async def get_users(
    user_key: str | None = None,
    query: str | None = None,
    domain: str | None = None,
    show_deleted: bool = False,
    projection: Literal["basic", "full"] = "basic",
    order_by: Literal["email", "givenName", "familyName"] | None = None,
    sort_order: Literal["ASCENDING", "DESCENDING"] | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get one user, or search/list users in the Workspace account.

    - user_key: primary email, alias or numeric user ID. Returns that one user (includes
      aliases, org unit, suspension, admin and 2-step verification status). Can't be
      combined with the list parameters.
    - query: search clauses joined by spaces (AND). Operators: = exact, : contains word,
      :prefix* starts with. Fields: email, name, givenName, familyName, orgUnitPath (= only),
      orgTitle, orgName, manager, directManager, phone, externalId, addressCountry, and
      booleans isAdmin, isDelegatedAdmin, isSuspended, isArchived, isEnrolledIn2Sv,
      isEnforcedIn2Sv (= true/false only). Quote values with spaces in single quotes.
      Examples: "isSuspended=true", "orgUnitPath='/Sales/West'", "email:jane*",
      "name:'Jane Smith'". Search results can lag up to 36 hours behind changes.
    - domain: only users in this domain (default: every domain in the account).
    - show_deleted: list users deleted in the last 20 days instead (their numeric id is
      what manage_users action=undelete needs).
    - projection: "full" adds custom schema fields.
    - Pagination: max_results 1-500 (default 100); pass the returned next_page_token as
      page_token for the next page, or fetch_all=true to follow every page.
    """
    client = get_client()
    if user_key:
        check_params(
            "Looking up one user (user_key)",
            {
                "query": query,
                "domain": domain,
                "show_deleted": show_deleted,
                "order_by": order_by,
                "sort_order": sort_order,
                "max_results": max_results,
                "page_token": page_token,
                "fetch_all": fetch_all,
            },
        )
        return await client.get(f"{DIRECTORY}/users/{seg(user_key)}", {"projection": projection})

    scope = {"domain": domain} if domain else {"customer": client.customer_id}
    return await client.list_pages(
        f"{DIRECTORY}/users",
        "users",
        params={
            **scope,
            "query": query,
            "showDeleted": "true" if show_deleted else None,
            "projection": projection,
            "orderBy": order_by,
            "sortOrder": sort_order,
        },
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_user_access(user_key: str) -> dict[str, Any]:
    """List a user's third-party app access and app-specific passwords.

    Returns "oauth_tokens" (apps the user granted access to, with clientId, displayText
    and scopes; revoke with manage_user_security action=revoke_token) and
    "app_passwords" (with codeId and name; delete with action=delete_app_password).
    """
    client = get_client()
    base = f"{DIRECTORY}/users/{seg(user_key)}"
    tokens = await client.get(f"{base}/tokens")
    asps = await client.get(f"{base}/asps")
    return {"oauth_tokens": tokens.get("items", []), "app_passwords": asps.get("items", [])}


@mcp.tool(annotations=WRITE)
async def manage_users(
    action: Literal[
        "create",
        "update",
        "suspend",
        "unsuspend",
        "delete",
        "undelete",
        "make_super_admin",
        "revoke_super_admin",
    ],
    user_key: str | None = None,
    primary_email: str | None = None,
    given_name: str | None = None,
    family_name: str | None = None,
    password: str | None = None,
    org_unit_path: str | None = None,
    change_password_at_next_login: bool | None = None,
    extra_fields: dict[str, Any] | None = None,
    confirm_delete: bool = False,
    confirm_super_admin: bool = False,
) -> dict[str, Any]:
    """Create, update, suspend, delete or restore a user, or change super admin status.

    Actions and their parameters:
    - create: primary_email, given_name, family_name; optional password, org_unit_path
      (default "/"), change_password_at_next_login, extra_fields. If password is omitted a
      random one is generated, returned once as "temporary_password", and the user must
      change it at first sign-in.
    - update: user_key plus any of primary_email (renames the account; the old address
      becomes an alias), given_name, family_name, password, org_unit_path (moves the user),
      change_password_at_next_login, extra_fields.
    - suspend / unsuspend: user_key.
    - delete: user_key, confirm_delete=true. Restorable for 20 days with undelete.
    - undelete: user_key must be the numeric user ID (from get_users show_deleted=true);
      optional org_unit_path to restore into (default "/").
    - make_super_admin / revoke_super_admin: user_key, confirm_super_admin=true.

    extra_fields takes any other Directory API user fields, e.g. {"phones": [{"value":
    "+15551234567", "type": "work"}], "organizations": [{"title": "Engineer", "department":
    "R&D", "primary": true}], "recoveryEmail": "x@example.com", "includeInGlobalAddressList":
    false}. Don't repeat a field that has its own parameter.
    """
    required, optional = USER_ACTIONS[action]
    check_params(
        f"action={action}",
        {
            "user_key": user_key,
            "primary_email": primary_email,
            "given_name": given_name,
            "family_name": family_name,
            "password": password,
            "org_unit_path": org_unit_path,
            "change_password_at_next_login": change_password_at_next_login,
            "extra_fields": extra_fields,
            "confirm_delete": confirm_delete,
            "confirm_super_admin": confirm_super_admin,
        },
        required,
        optional,
    )
    client = get_client()
    user_url = f"{DIRECTORY}/users/{seg(user_key)}" if user_key else None

    if action in ("create", "update"):
        name = {"givenName": given_name, "familyName": family_name}
        body = merge_fields(
            {
                "primaryEmail": primary_email,
                "name": {k: v for k, v in name.items() if v is not None} or None,
                "password": password,
                "orgUnitPath": org_unit_path,
                "changePasswordAtNextLogin": change_password_at_next_login,
            },
            extra_fields,
        )
        if action == "update":
            if not body:
                raise ToolError("action=update needs at least one field to change.")
            return await client.patch(user_url, body)
        generated = None
        if "password" not in body:
            generated = secrets.token_urlsafe(12)
            body["password"] = generated
            body.setdefault("changePasswordAtNextLogin", True)
        created = await client.post(f"{DIRECTORY}/users", body)
        if generated:
            created["temporary_password"] = generated
        return created

    if action in ("suspend", "unsuspend"):
        return await client.patch(user_url, {"suspended": action == "suspend"})

    if action == "delete":
        require_confirmation("confirm_delete", confirm_delete, f"delete the user {user_key}")
        await client.delete(user_url)
        return {"deleted": user_key, "note": "Restorable for 20 days with action=undelete."}

    if action == "undelete":
        await client.post(f"{user_url}/undelete", {"orgUnitPath": org_unit_path or "/"})
        return {"undeleted": user_key, "org_unit_path": org_unit_path or "/"}

    # make_super_admin / revoke_super_admin
    grant = action == "make_super_admin"
    require_confirmation(
        "confirm_super_admin",
        confirm_super_admin,
        f"{'grant' if grant else 'revoke'} super admin for {user_key}",
    )
    await client.post(f"{user_url}/makeAdmin", {"status": grant})
    return {"user": user_key, "is_super_admin": grant}


@mcp.tool(annotations=WRITE)
async def manage_user_aliases(
    action: Literal["add", "remove"], user_key: str, alias: str
) -> dict[str, Any]:
    """Add or remove an email alias for a user. The alias must be on a domain the account
    owns. To list aliases, use get_users with user_key."""
    client = get_client()
    base = f"{DIRECTORY}/users/{seg(user_key)}/aliases"
    if action == "add":
        return await client.post(base, {"alias": alias})
    await client.delete(f"{base}/{seg(alias)}")
    return {"removed_alias": alias, "user": user_key}


SECURITY_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "sign_out": (set(), set()),
    "revoke_token": ({"client_id"}, {"confirm_revoke"}),
    "delete_app_password": ({"code_id"}, {"confirm_revoke"}),
    "turn_off_2sv": (set(), {"confirm_turn_off_2sv"}),
}


@mcp.tool(annotations=WRITE)
async def manage_user_security(
    action: Literal["sign_out", "revoke_token", "delete_app_password", "turn_off_2sv"],
    user_key: str,
    client_id: str | None = None,
    code_id: int | None = None,
    confirm_revoke: bool = False,
    confirm_turn_off_2sv: bool = False,
) -> dict[str, Any]:
    """Act on a user's sign-in security. Use get_user_access to find IDs.

    - sign_out: end all of the user's web and device sessions and reset sign-in cookies.
    - revoke_token: revoke one third-party app's access (client_id from get_user_access),
      confirm_revoke=true. The user can grant access again later.
    - delete_app_password: permanently delete an app-specific password (code_id from
      get_user_access), confirm_revoke=true. Apps using it stop signing in.
    - turn_off_2sv: turn off 2-step verification, e.g. when the user lost their device.
      Requires confirm_turn_off_2sv=true. Fails if 2SV is enforced for the user's org unit.
    """
    required, optional = SECURITY_ACTIONS[action]
    check_params(
        f"action={action}",
        {
            "client_id": client_id,
            "code_id": code_id,
            "confirm_revoke": confirm_revoke,
            "confirm_turn_off_2sv": confirm_turn_off_2sv,
        },
        required,
        optional,
    )
    client = get_client()
    base = f"{DIRECTORY}/users/{seg(user_key)}"
    if action == "sign_out":
        await client.post(f"{base}/signOut")
    elif action == "revoke_token":
        require_confirmation(
            "confirm_revoke", confirm_revoke, f"revoke app {client_id}'s access for {user_key}"
        )
        await client.delete(f"{base}/tokens/{seg(client_id)}")
    elif action == "delete_app_password":
        require_confirmation(
            "confirm_revoke", confirm_revoke, f"delete app password {code_id} of {user_key}"
        )
        await client.delete(f"{base}/asps/{code_id}")
    else:
        require_confirmation(
            "confirm_turn_off_2sv",
            confirm_turn_off_2sv,
            f"turn off 2-step verification for {user_key}",
        )
        await client.post(f"{base}/twoStepVerification/turnOff")
    return {"done": action, "user": user_key}
