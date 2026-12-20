"""Calendar resources: bookable rooms and equipment, buildings, and room features."""

from typing import Any, Literal

from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import READ_ONLY, WRITE, check_params, require_confirmation

ResourceType = Literal["rooms", "buildings", "features"]

# resource_type: (URL path, list response key, fields required to create one)
RESOURCE_TYPES: dict[str, tuple[str, str, set[str]]] = {
    "rooms": ("resources/calendars", "items", {"resourceId", "resourceName"}),
    "buildings": ("resources/buildings", "buildings", {"buildingId", "buildingName", "floorNames"}),
    "features": ("resources/features", "features", {"name"}),
}


@mcp.tool(annotations=READ_ONLY)
async def get_calendar_resources(
    resource_type: ResourceType = "rooms",
    resource_id: str | None = None,
    query: str | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get one calendar resource, or list rooms/equipment, buildings or room features.

    - resource_type: "rooms" (bookable rooms and equipment), "buildings" or "features"
      (e.g. "Projector", "Whiteboard").
    - resource_id: the resourceId, buildingId or feature name. Returns that one item.
    - query (rooms only): e.g. "buildingId=hq", "resourceCategory=CONFERENCE_ROOM",
      "capacity=8", "resourceName:board*". = is exact match, : contains, :prefix* starts
      with. Combine clauses with AND. Google rejects OR and range operators (capacity>=10),
      so for "at least N seats" list the rooms and compare capacity yourself.
    - Pagination: max_results 1-500, page_token, or fetch_all=true.
    Room emails (resourceEmail) are what users invite to book a room.
    """
    path, items_key, _ = RESOURCE_TYPES[resource_type]
    client = get_client()
    base = f"{DIRECTORY}/customer/{client.customer_id}/{path}"
    if resource_id:
        check_params(
            "Looking up one resource (resource_id)",
            {
                "query": query,
                "max_results": max_results,
                "page_token": page_token,
                "fetch_all": fetch_all,
            },
        )
        return await client.get(f"{base}/{seg(resource_id)}")
    if query and resource_type != "rooms":
        raise ToolError("query only works with resource_type=rooms.")
    return await client.list_pages(
        base,
        items_key,
        params={"query": query},
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


RESOURCE_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "create": ({"fields"}, set()),
    "update": ({"resource_id", "fields"}, set()),
    "delete": ({"resource_id"}, {"confirm_delete"}),
}


@mcp.tool(annotations=WRITE)
async def manage_calendar_resources(
    action: Literal["create", "update", "delete"],
    resource_type: ResourceType,
    resource_id: str | None = None,
    fields: dict[str, Any] | None = None,
    confirm_delete: bool = False,
) -> dict[str, Any]:
    """Create, update or delete a room, building or room feature.

    - create: fields. Required keys by type:
      rooms: resourceId (your own unique ID), resourceName; optional resourceType,
        resourceCategory (CONFERENCE_ROOM or OTHER), capacity, buildingId, floorName,
        floorSection, featureInstances ([{"feature": {"name": "Projector"}}]),
        resourceDescription, userVisibleDescription.
      buildings: buildingId, buildingName, floorNames (list, e.g. ["1", "2"]); optional
        description, address.
      features: name.
    - update: resource_id and fields to change. For features the only field is name,
      which renames the feature.
    - delete: resource_id, confirm_delete=true. Deleting a room cancels nothing already
      booked but it can no longer be booked; a building or feature in use can't be deleted.
    """
    required, optional = RESOURCE_ACTIONS[action]
    check_params(
        f"action={action}",
        {"resource_id": resource_id, "fields": fields, "confirm_delete": confirm_delete},
        required,
        optional,
    )
    path, _, create_keys = RESOURCE_TYPES[resource_type]
    client = get_client()
    base = f"{DIRECTORY}/customer/{client.customer_id}/{path}"

    if action == "delete":
        require_confirmation(
            "confirm_delete", confirm_delete, f"delete {resource_type} item {resource_id}"
        )
        await client.delete(f"{base}/{seg(resource_id)}")
        return {"deleted": resource_id, "resource_type": resource_type}

    if action == "create":
        missing = sorted(create_keys - fields.keys())
        if missing:
            raise ToolError(
                f"Creating {resource_type} needs fields {', '.join(sorted(create_keys))}; "
                f"missing {', '.join(missing)}."
            )
        return await client.post(base, fields)

    if resource_type == "features":
        if fields.keys() != {"name"}:
            raise ToolError('Features can only be renamed: pass fields={"name": "<new name>"}.')
        await client.post(f"{base}/{seg(resource_id)}/rename", {"newName": fields["name"]})
        return {"renamed": resource_id, "new_name": fields["name"]}
    return await client.patch(f"{base}/{seg(resource_id)}", fields)
