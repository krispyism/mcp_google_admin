"""Org units: the organizational unit tree that policies and admin roles apply to."""

from typing import Any, Literal
from urllib.parse import quote

from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import READ_ONLY, WRITE, check_params, require_confirmation


def org_unit_url(customer_id: str, path: str) -> str:
    """The API wants the path without its leading '/' (e.g. Sales/West)."""
    if path.strip("/") == "":
        raise ToolError(
            'The root org unit "/" can\'t be addressed by path. To see it, call get_org_units '
            'with parent_path="/" and scope="allIncludingParent".'
        )
    return f"{DIRECTORY}/customer/{customer_id}/orgunits/{quote(path.lstrip('/'), safe='/')}"


@mcp.tool(annotations=READ_ONLY)
async def get_org_units(
    org_unit_path: str | None = None,
    parent_path: str | None = None,
    scope: Literal["all", "children", "allIncludingParent"] = "all",
) -> dict[str, Any]:
    """Get one org unit, or list org units.

    - org_unit_path: path like "/Sales/West" (or an ID like "id:03ph8a2z1k"). Returns that
      unit (orgUnitId, name, description, parentOrgUnitPath). Can't be combined with
      parent_path.
    - parent_path: list units under this path (default: the root "/").
    - scope: "all" = every descendant, "children" = direct children only,
      "allIncludingParent" = descendants plus the parent itself.
    Not paginated: the whole tree comes back in one response.
    """
    client = get_client()
    if org_unit_path:
        check_params(
            "Looking up one org unit (org_unit_path)",
            {"parent_path": parent_path, "scope": None if scope == "all" else scope},
        )
        return await client.get(org_unit_url(client.customer_id, org_unit_path))
    return await client.get(
        f"{DIRECTORY}/customer/{client.customer_id}/orgunits",
        {"orgUnitPath": parent_path, "type": scope} if parent_path else {"type": scope},
    )


ORG_UNIT_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "create": ({"name"}, {"parent_path", "description"}),
    "update": ({"org_unit_path"}, {"name", "parent_path", "description"}),
    "delete": ({"org_unit_path"}, {"confirm_delete"}),
}


@mcp.tool(annotations=WRITE)
async def manage_org_units(
    action: Literal["create", "update", "delete"],
    org_unit_path: str | None = None,
    name: str | None = None,
    parent_path: str | None = None,
    description: str | None = None,
    confirm_delete: bool = False,
) -> dict[str, Any]:
    """Create, rename, move or delete an org unit.

    - create: name; optional parent_path (default "/"), description.
    - update: org_unit_path plus any of name (rename), parent_path (move under another
      unit), description. Renaming or moving changes the path of every unit below it.
    - delete: org_unit_path, confirm_delete=true. Fails unless the unit has no users,
      devices or child units; move those out first.
    To move a user into an org unit, use manage_users action=update with org_unit_path.
    """
    required, optional = ORG_UNIT_ACTIONS[action]
    check_params(
        f"action={action}",
        {
            "org_unit_path": org_unit_path,
            "name": name,
            "parent_path": parent_path,
            "description": description,
            "confirm_delete": confirm_delete,
        },
        required,
        optional,
    )
    client = get_client()
    fields = {"name": name, "parentOrgUnitPath": parent_path, "description": description}
    body = {k: v for k, v in fields.items() if v is not None}

    if action == "create":
        body.setdefault("parentOrgUnitPath", "/")
        return await client.post(f"{DIRECTORY}/customer/{client.customer_id}/orgunits", body)
    if action == "update":
        if not body:
            raise ToolError("action=update needs at least one of name, parent_path, description.")
        return await client.patch(org_unit_url(client.customer_id, org_unit_path), body)

    require_confirmation("confirm_delete", confirm_delete, f"delete the org unit {org_unit_path}")
    await client.delete(org_unit_url(client.customer_id, org_unit_path))
    return {"deleted": org_unit_path}
