"""Groups: groups, membership, aliases and Groups Settings (access and moderation)."""

from typing import Any, Literal

from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY, GROUPS_SETTINGS, GoogleAPIError, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import (
    READ_ONLY,
    WRITE,
    check_params,
    merge_fields,
    require_confirmation,
)

Role = Literal["OWNER", "MANAGER", "MEMBER"]

# Current (non-deprecated) Groups Settings fields and their allowed values. None means
# free text. Booleans are the strings "true"/"false" in this API.
GROUP_SETTINGS: dict[str, tuple[str, ...] | None] = {
    "whoCanJoin": (
        "ANYONE_CAN_JOIN",
        "ALL_IN_DOMAIN_CAN_JOIN",
        "INVITED_CAN_JOIN",
        "CAN_REQUEST_TO_JOIN",
    ),
    "whoCanViewMembership": (
        "ALL_IN_DOMAIN_CAN_VIEW",
        "ALL_MEMBERS_CAN_VIEW",
        "ALL_MANAGERS_CAN_VIEW",
    ),
    "whoCanViewGroup": (
        "ANYONE_CAN_VIEW",
        "ALL_IN_DOMAIN_CAN_VIEW",
        "ALL_MEMBERS_CAN_VIEW",
        "ALL_MANAGERS_CAN_VIEW",
    ),
    "whoCanPostMessage": (
        "NONE_CAN_POST",
        "ALL_MANAGERS_CAN_POST",
        "ALL_MEMBERS_CAN_POST",
        "ALL_OWNERS_CAN_POST",
        "ALL_IN_DOMAIN_CAN_POST",
        "ANYONE_CAN_POST",
    ),
    "whoCanDiscoverGroup": (
        "ANYONE_CAN_DISCOVER",
        "ALL_IN_DOMAIN_CAN_DISCOVER",
        "ALL_MEMBERS_CAN_DISCOVER",
    ),
    "whoCanContactOwner": (
        "ALL_IN_DOMAIN_CAN_CONTACT",
        "ALL_MANAGERS_CAN_CONTACT",
        "ALL_MEMBERS_CAN_CONTACT",
        "ANYONE_CAN_CONTACT",
        "ALL_OWNERS_CAN_CONTACT",
    ),
    "whoCanLeaveGroup": ("ALL_MANAGERS_CAN_LEAVE", "ALL_MEMBERS_CAN_LEAVE", "NONE_CAN_LEAVE"),
    "whoCanModerateMembers": ("ALL_MEMBERS", "OWNERS_AND_MANAGERS", "OWNERS_ONLY", "NONE"),
    "whoCanModerateContent": ("ALL_MEMBERS", "OWNERS_AND_MANAGERS", "OWNERS_ONLY", "NONE"),
    "whoCanAssistContent": (
        "ALL_MEMBERS",
        "OWNERS_AND_MANAGERS",
        "MANAGERS_ONLY",
        "OWNERS_ONLY",
        "NONE",
    ),
    "whoCanAddExternalMembers": (
        "ONLY_ADMINS_CAN_ADD_EXTERNAL_MEMBERS",
        "END_USERS_CAN_ADD_EXTERNAL_MEMBERS",
    ),
    "messageModerationLevel": (
        "MODERATE_ALL_MESSAGES",
        "MODERATE_NON_MEMBERS",
        "MODERATE_NEW_MEMBERS",
        "MODERATE_NONE",
    ),
    "spamModerationLevel": ("ALLOW", "MODERATE", "SILENTLY_MODERATE", "REJECT"),
    "replyTo": (
        "REPLY_TO_CUSTOM",
        "REPLY_TO_SENDER",
        "REPLY_TO_LIST",
        "REPLY_TO_OWNER",
        "REPLY_TO_IGNORE",
        "REPLY_TO_MANAGERS",
    ),
    "default_sender": ("DEFAULT_SELF", "GROUP"),
    "allowExternalMembers": ("true", "false"),
    "allowWebPosting": ("true", "false"),
    "archiveOnly": ("true", "false"),
    "isArchived": ("true", "false"),
    "enableCollaborativeInbox": ("true", "false"),
    "favoriteRepliesOnTop": ("true", "false"),
    "includeCustomFooter": ("true", "false"),
    "includeInGlobalAddressList": ("true", "false"),
    "membersCanPostAsTheGroup": ("true", "false"),
    "sendMessageDenyNotification": ("true", "false"),
    "customFooterText": None,
    "customReplyTo": None,
    "defaultMessageDenyNotificationText": None,
    "primaryLanguage": None,
}


@mcp.tool(annotations=READ_ONLY)
async def get_groups(
    group_key: str | None = None,
    query: str | None = None,
    domain: str | None = None,
    member_key: str | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get one group, or search/list groups.

    - group_key: group email, alias or ID. Returns that group (name, description,
      directMembersCount, aliases). Can't be combined with the list parameters.
    - query: e.g. "email:sales*", "name:'Sales Team'", "memberKey=jane@example.com".
      Operators: = exact, : contains, :prefix* starts with.
    - domain: only groups in this domain (default: every domain in the account).
    - member_key: only groups this user or group email belongs to directly.
    - Pagination: max_results 1-200 (default 200), page_token, or fetch_all=true.
    """
    client = get_client()
    if group_key:
        check_params(
            "Looking up one group (group_key)",
            {
                "query": query,
                "domain": domain,
                "member_key": member_key,
                "max_results": max_results,
                "page_token": page_token,
                "fetch_all": fetch_all,
            },
        )
        return await client.get(f"{DIRECTORY}/groups/{seg(group_key)}")

    if domain:
        scope = {"domain": domain}
    elif member_key:
        scope = {}  # userKey alone lists that member's groups across the account
    else:
        scope = {"customer": client.customer_id}
    return await client.list_pages(
        f"{DIRECTORY}/groups",
        "groups",
        params={**scope, "query": query, "userKey": member_key},
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_group_members(
    group_key: str,
    member_key: str | None = None,
    roles: list[Role] | None = None,
    include_derived_membership: bool = False,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """List a group's members, or check whether one user is a member.

    - member_key: a user's email, alias or ID (not a group). Returns {"is_member": bool}
      counting nested membership, plus "role" when the membership is direct. Nested
      checks only work when the user and group are in the same domain (otherwise the API
      answers "Invalid input"); list the members with include_derived_membership instead.
      Can't be combined with the list parameters.
    - roles: only members with these roles (OWNER, MANAGER, MEMBER).
    - include_derived_membership: also list users who belong through nested groups.
    - Pagination: max_results 1-200 (default 200), page_token, or fetch_all=true.
    Each member has email, role, type (USER, GROUP, CUSTOMER, EXTERNAL) and status.
    """
    client = get_client()
    base = f"{DIRECTORY}/groups/{seg(group_key)}"
    if member_key:
        check_params(
            "Checking one member (member_key)",
            {
                "roles": roles,
                "include_derived_membership": include_derived_membership,
                "max_results": max_results,
                "page_token": page_token,
                "fetch_all": fetch_all,
            },
        )
        check = await client.get(f"{base}/hasMember/{seg(member_key)}")
        result: dict[str, Any] = {"group": group_key, "member": member_key}
        result["is_member"] = check.get("isMember", False)
        if result["is_member"]:
            try:
                member = await client.get(f"{base}/members/{seg(member_key)}")
                result["role"] = member.get("role")
                result["direct"] = True
            except GoogleAPIError as error:
                if error.status != 404:
                    raise
                result["direct"] = False  # member only through a nested group
        return result

    return await client.list_pages(
        f"{base}/members",
        "members",
        params={
            "roles": ",".join(roles) if roles else None,
            "includeDerivedMembership": "true" if include_derived_membership else None,
        },
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_group_settings(group_email: str) -> dict[str, Any]:
    """Get a group's access and moderation settings (who can join, view, post, moderate;
    external members; reply-to; archiving). Values are strings; booleans are
    "true"/"false". Change them with manage_group_settings."""
    return await get_client().get(f"{GROUPS_SETTINGS}/{seg(group_email)}", {"alt": "json"})


GROUP_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "create": ({"email"}, {"name", "description", "extra_fields"}),
    "update": ({"group_key"}, {"email", "name", "description", "extra_fields"}),
    "delete": ({"group_key"}, {"confirm_delete"}),
    "add_alias": ({"group_key", "alias"}, set()),
    "remove_alias": ({"group_key", "alias"}, set()),
}


@mcp.tool(annotations=WRITE)
async def manage_groups(
    action: Literal["create", "update", "delete", "add_alias", "remove_alias"],
    group_key: str | None = None,
    email: str | None = None,
    name: str | None = None,
    description: str | None = None,
    alias: str | None = None,
    extra_fields: dict[str, Any] | None = None,
    confirm_delete: bool = False,
) -> dict[str, Any]:
    """Create, update or delete a group, or add/remove a group alias.

    - create: email; optional name (max 75 chars), description (max 4096 chars).
    - update: group_key plus any of email (renames the group), name, description.
    - delete: group_key, confirm_delete=true. Deletion is permanent.
    - add_alias / remove_alias: group_key, alias.
    For access and posting permissions use manage_group_settings; for members use
    manage_group_members. extra_fields takes other Directory API group fields.
    """
    required, optional = GROUP_ACTIONS[action]
    check_params(
        f"action={action}",
        {
            "group_key": group_key,
            "email": email,
            "name": name,
            "description": description,
            "alias": alias,
            "extra_fields": extra_fields,
            "confirm_delete": confirm_delete,
        },
        required,
        optional,
    )
    client = get_client()
    group_url = f"{DIRECTORY}/groups/{seg(group_key)}" if group_key else None

    if action in ("create", "update"):
        body = merge_fields(
            {"email": email, "name": name, "description": description}, extra_fields
        )
        if action == "create":
            return await client.post(f"{DIRECTORY}/groups", body)
        if not body:
            raise ToolError("action=update needs at least one field to change.")
        return await client.patch(group_url, body)

    if action == "delete":
        require_confirmation(
            "confirm_delete", confirm_delete, f"permanently delete the group {group_key}"
        )
        await client.delete(group_url)
        return {"deleted": group_key}

    if action == "add_alias":
        return await client.post(f"{group_url}/aliases", {"alias": alias})
    await client.delete(f"{group_url}/aliases/{seg(alias)}")
    return {"removed_alias": alias, "group": group_key}


MEMBER_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "add": (set(), {"role"}),
    "update_role": ({"role"}, set()),
    "remove": (set(), {"confirm_remove"}),
}


@mcp.tool(annotations=WRITE)
async def manage_group_members(
    action: Literal["add", "update_role", "remove"],
    group_key: str,
    member_emails: list[str],
    role: Role | None = None,
    confirm_remove: bool = False,
) -> dict[str, Any]:
    """Add members, change their role, or remove them. Works on one or more emails
    (users or groups); state the count to the user before acting on several.

    - add: role optional (default MEMBER).
    - update_role: role required.
    - remove: confirm_remove=true.
    Each email is processed separately; the result lists "succeeded" and "failed" (with
    the error, e.g. already a member or not found).
    """
    if not member_emails:
        raise ToolError("member_emails must list at least one email.")
    required, optional = MEMBER_ACTIONS[action]
    check_params(
        f"action={action}", {"role": role, "confirm_remove": confirm_remove}, required, optional
    )
    if action == "remove":
        require_confirmation(
            "confirm_remove",
            confirm_remove,
            f"remove {len(member_emails)} member(s) from {group_key}",
        )

    client = get_client()
    base = f"{DIRECTORY}/groups/{seg(group_key)}/members"
    succeeded: list[str] = []
    failed: list[dict[str, str]] = []
    for email in member_emails:
        try:
            if action == "add":
                await client.post(base, {"email": email, "role": role or "MEMBER"})
            elif action == "update_role":
                await client.patch(f"{base}/{seg(email)}", {"role": role})
            else:
                await client.delete(f"{base}/{seg(email)}")
            succeeded.append(email)
        except GoogleAPIError as error:
            failed.append({"email": email, "error": str(error)})
    return {"action": action, "group": group_key, "succeeded": succeeded, "failed": failed}


@mcp.tool(annotations=WRITE)
async def manage_group_settings(
    group_email: str, settings: dict[str, str | bool]
) -> dict[str, Any]:
    """Change a group's access and moderation settings. Pass only the settings to change.

    Settings and allowed values:
    - whoCanJoin: ANYONE_CAN_JOIN, ALL_IN_DOMAIN_CAN_JOIN, INVITED_CAN_JOIN, CAN_REQUEST_TO_JOIN
    - whoCanViewMembership: ALL_IN_DOMAIN_CAN_VIEW, ALL_MEMBERS_CAN_VIEW, ALL_MANAGERS_CAN_VIEW
    - whoCanViewGroup: ANYONE_CAN_VIEW, ALL_IN_DOMAIN_CAN_VIEW, ALL_MEMBERS_CAN_VIEW,
      ALL_MANAGERS_CAN_VIEW
    - whoCanPostMessage: NONE_CAN_POST, ALL_MANAGERS_CAN_POST, ALL_MEMBERS_CAN_POST,
      ALL_OWNERS_CAN_POST, ALL_IN_DOMAIN_CAN_POST, ANYONE_CAN_POST
    - whoCanDiscoverGroup: ANYONE_CAN_DISCOVER, ALL_IN_DOMAIN_CAN_DISCOVER, ALL_MEMBERS_CAN_DISCOVER
    - whoCanContactOwner: ALL_IN_DOMAIN_CAN_CONTACT, ALL_MANAGERS_CAN_CONTACT,
      ALL_MEMBERS_CAN_CONTACT, ANYONE_CAN_CONTACT, ALL_OWNERS_CAN_CONTACT
    - whoCanLeaveGroup: ALL_MANAGERS_CAN_LEAVE, ALL_MEMBERS_CAN_LEAVE, NONE_CAN_LEAVE
    - whoCanModerateMembers, whoCanModerateContent: ALL_MEMBERS, OWNERS_AND_MANAGERS,
      OWNERS_ONLY, NONE
    - whoCanAssistContent: ALL_MEMBERS, OWNERS_AND_MANAGERS, MANAGERS_ONLY, OWNERS_ONLY, NONE
    - whoCanAddExternalMembers: ONLY_ADMINS_CAN_ADD_EXTERNAL_MEMBERS,
      END_USERS_CAN_ADD_EXTERNAL_MEMBERS (ignored unless allowExternalMembers is true)
    - messageModerationLevel: MODERATE_ALL_MESSAGES, MODERATE_NON_MEMBERS,
      MODERATE_NEW_MEMBERS, MODERATE_NONE
    - spamModerationLevel: ALLOW, MODERATE, SILENTLY_MODERATE, REJECT
    - replyTo: REPLY_TO_CUSTOM (needs customReplyTo), REPLY_TO_SENDER, REPLY_TO_LIST,
      REPLY_TO_OWNER, REPLY_TO_IGNORE, REPLY_TO_MANAGERS
    - default_sender: DEFAULT_SELF, GROUP
    - true/false: allowExternalMembers, allowWebPosting, archiveOnly, isArchived,
      enableCollaborativeInbox, favoriteRepliesOnTop, includeCustomFooter,
      includeInGlobalAddressList, membersCanPostAsTheGroup, sendMessageDenyNotification
    - free text: customFooterText, customReplyTo, defaultMessageDenyNotificationText,
      primaryLanguage
    Name, email and description are changed with manage_groups.
    """
    if not settings:
        raise ToolError("settings must include at least one setting to change.")
    body: dict[str, str] = {}
    problems: list[str] = []
    for key, value in settings.items():
        if key not in GROUP_SETTINGS:
            problems.append(f"unknown setting {key!r}")
            continue
        text = str(value).lower() if isinstance(value, bool) else value
        allowed = GROUP_SETTINGS[key]
        if allowed is not None and text not in allowed:
            problems.append(f"{key} must be one of {', '.join(allowed)} (got {value!r})")
            continue
        body[key] = text
    if problems:
        raise ToolError(
            "Invalid settings: "
            + "; ".join(problems)
            + f". Valid settings: {', '.join(sorted(GROUP_SETTINGS))}."
        )
    return await get_client().request(
        "PATCH", f"{GROUPS_SETTINGS}/{seg(group_email)}", params={"alt": "json"}, json=body
    )
