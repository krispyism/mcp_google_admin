"""Admin roles: roles, the privilege catalog, and who holds which role."""

from typing import Any, Literal

from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import READ_ONLY, WRITE, check_params, require_confirmation
from mcp_google_admin.tools.orgunits import org_unit_url

PRIVILEGE_KEYS = {"privilegeName", "serviceId"}


def _customer_url(customer_id: str, path: str) -> str:
    return f"{DIRECTORY}/customer/{customer_id}/{path}"


@mcp.tool(annotations=READ_ONLY)
async def get_admin_roles(
    role_id: str | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get one admin role with its privileges, or list all roles (built-in system roles
    such as _SEED_ADMIN_ROLE for super admin, plus custom roles).

    - role_id: returns that role. Can't be combined with the pagination parameters.
    - Pagination: max_results 1-100, page_token, or fetch_all=true.
    """
    client = get_client()
    if role_id:
        check_params(
            "Looking up one role (role_id)",
            {"max_results": max_results, "page_token": page_token, "fetch_all": fetch_all},
        )
        return await client.get(_customer_url(client.customer_id, f"roles/{seg(role_id)}"))
    return await client.list_pages(
        _customer_url(client.customer_id, "roles"),
        "items",
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_admin_privileges() -> dict[str, Any]:
    """List every privilege that can go into a custom admin role, with its serviceId,
    privilegeName and child privileges. Use these pairs in manage_admin_roles."""
    client = get_client()
    return await client.get(_customer_url(client.customer_id, "roles/ALL/privileges"))


@mcp.tool(annotations=READ_ONLY)
async def get_role_assignments(
    user_key: str | None = None,
    role_id: str | None = None,
    include_indirect: bool = False,
    max_results: int = 200,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """List admin role assignments: who (assignedTo user ID) holds which role (roleId),
    and where (scopeType CUSTOMER = whole account, ORG_UNIT = one org unit, orgUnitId).

    - user_key: only this user's assignments (email or ID).
    - role_id: only assignments of this role.
    - include_indirect: also include roles the user holds through a group (needs user_key).
    - Pagination: max_results 1-200 (default 200), page_token, or fetch_all=true.
    Resolve assignedTo IDs to people with get_users user_key=<ID>.
    """
    if include_indirect and not user_key:
        raise ToolError("include_indirect requires user_key.")
    client = get_client()
    return await client.list_pages(
        _customer_url(client.customer_id, "roleassignments"),
        "items",
        params={
            "userKey": user_key,
            "roleId": role_id,
            "includeIndirectRoleAssignments": "true" if include_indirect else None,
        },
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


ASSIGNMENT_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "assign": ({"user_key", "role_id"}, {"org_unit_path"}),
    "unassign": ({"assignment_id"}, {"confirm_unassign"}),
}


@mcp.tool(annotations=WRITE)
async def manage_role_assignments(
    action: Literal["assign", "unassign"],
    user_key: str | None = None,
    role_id: str | None = None,
    org_unit_path: str | None = None,
    assignment_id: str | None = None,
    confirm_unassign: bool = False,
) -> dict[str, Any]:
    """Give a user an admin role, or take one away.

    - assign: user_key (email or ID) and role_id (from get_admin_roles). Applies to the
      whole account unless org_unit_path limits it to one org unit (and its children).
    - unassign: assignment_id (roleAssignmentId from get_role_assignments),
      confirm_unassign=true.
    For super admin specifically, manage_users action=make_super_admin also works.
    """
    required, optional = ASSIGNMENT_ACTIONS[action]
    check_params(
        f"action={action}",
        {
            "user_key": user_key,
            "role_id": role_id,
            "org_unit_path": org_unit_path,
            "assignment_id": assignment_id,
            "confirm_unassign": confirm_unassign,
        },
        required,
        optional,
    )
    client = get_client()
    if action == "unassign":
        require_confirmation(
            "confirm_unassign", confirm_unassign, f"remove role assignment {assignment_id}"
        )
        await client.delete(
            _customer_url(client.customer_id, f"roleassignments/{seg(assignment_id)}")
        )
        return {"unassigned": assignment_id}

    body: dict[str, Any] = {
        "roleId": role_id,
        "assignedTo": await client.user_id(user_key),
        "scopeType": "CUSTOMER",
    }
    if org_unit_path:
        org_unit = await client.get(org_unit_url(client.customer_id, org_unit_path))
        body["scopeType"] = "ORG_UNIT"
        body["orgUnitId"] = org_unit["orgUnitId"].removeprefix("id:")
    return await client.post(_customer_url(client.customer_id, "roleassignments"), body)


ROLE_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "create": ({"name", "privileges"}, {"description"}),
    "update": ({"role_id"}, {"name", "description", "privileges"}),
    "delete": ({"role_id"}, {"confirm_delete"}),
}


@mcp.tool(annotations=WRITE)
async def manage_admin_roles(
    action: Literal["create", "update", "delete"],
    role_id: str | None = None,
    name: str | None = None,
    description: str | None = None,
    privileges: list[dict[str, str]] | None = None,
    confirm_delete: bool = False,
) -> dict[str, Any]:
    """Create, update or delete a custom admin role. System roles can't be changed.

    - create: name and privileges; optional description.
    - update: role_id plus any of name, description, privileges (replaces the whole list).
    - delete: role_id, confirm_delete=true. Fails while the role is still assigned.
    privileges is a list of {"privilegeName": ..., "serviceId": ...} pairs from
    get_admin_privileges, e.g. {"privilegeName": "USERS_RETRIEVE", "serviceId": "00haapch16h1ysv"}.
    """
    required, optional = ROLE_ACTIONS[action]
    check_params(
        f"action={action}",
        {
            "role_id": role_id,
            "name": name,
            "description": description,
            "privileges": privileges,
            "confirm_delete": confirm_delete,
        },
        required,
        optional,
    )
    client = get_client()
    role_url = _customer_url(client.customer_id, f"roles/{seg(role_id)}") if role_id else None

    if action == "delete":
        require_confirmation("confirm_delete", confirm_delete, f"delete admin role {role_id}")
        await client.delete(role_url)
        return {"deleted": role_id}

    if privileges == []:
        raise ToolError("privileges can't be empty; a role needs at least one privilege.")
    for index, privilege in enumerate(privileges or []):
        if not privilege.keys() >= PRIVILEGE_KEYS:
            raise ToolError(
                f"privileges[{index}] must have keys privilegeName and serviceId "
                f"(got {sorted(privilege)}). Look them up with get_admin_privileges."
            )
    fields = {"roleName": name, "roleDescription": description, "rolePrivileges": privileges}
    body = {k: v for k, v in fields.items() if v is not None}
    if action == "create":
        return await client.post(_customer_url(client.customer_id, "roles"), body)
    if not body:
        raise ToolError("action=update needs at least one of name, description, privileges.")
    return await client.patch(role_url, body)
