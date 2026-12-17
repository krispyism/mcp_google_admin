"""Data transfer: move a departing user's Drive files and Calendar events to someone else."""

from typing import Any, Literal

from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DATA_TRANSFER, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import READ_ONLY, WRITE, check_params, require_confirmation

# Application IDs from the Data Transfer API's transfer parameters reference.
DRIVE_APP_ID = "55656082996"
CALENDAR_APP_ID = "435070579839"


@mcp.tool(annotations=READ_ONLY)
async def get_data_transfers(
    transfer_id: str | None = None,
    old_owner: str | None = None,
    new_owner: str | None = None,
    status: str | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get one data transfer, or list transfers.

    - transfer_id: returns that transfer with per-application status. Can't be combined
      with the list parameters.
    - old_owner / new_owner: only transfers from / to this user (email or ID).
    - status: only transfers in this state, e.g. "new", "inProgress", "completed", "failed".
    - Pagination: max_results 1-500 (default 100), page_token, or fetch_all=true.
    """
    client = get_client()
    if transfer_id:
        check_params(
            "Looking up one transfer (transfer_id)",
            {
                "old_owner": old_owner,
                "new_owner": new_owner,
                "status": status,
                "max_results": max_results,
                "page_token": page_token,
                "fetch_all": fetch_all,
            },
        )
        return await client.get(f"{DATA_TRANSFER}/transfers/{seg(transfer_id)}")
    return await client.list_pages(
        f"{DATA_TRANSFER}/transfers",
        "dataTransfers",
        params={
            **client.customer_param(),
            "oldOwnerUserId": await client.user_id(old_owner) if old_owner else None,
            "newOwnerUserId": await client.user_id(new_owner) if new_owner else None,
            "status": status,
        },
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_transfer_applications() -> dict[str, Any]:
    """List the applications whose data can be transferred, with their IDs and the
    transfer parameters each accepts."""
    client = get_client()
    return await client.list_pages(
        f"{DATA_TRANSFER}/applications",
        "applications",
        params=client.customer_param(),
        fetch_all=True,
    )


@mcp.tool(annotations=WRITE)
async def manage_data_transfers(
    old_owner: str,
    new_owner: str,
    applications: list[Literal["drive", "calendar"]],
    drive_privacy_levels: list[Literal["PRIVATE", "SHARED"]] | None = None,
    release_calendar_resources: bool = False,
    confirm_transfer: bool = False,
) -> dict[str, Any]:
    """Start a data transfer from old_owner to new_owner (emails or IDs), typically when
    someone leaves. Transfers can't be cancelled or undone, so confirm_transfer=true is
    required. Check progress with get_data_transfers.

    - applications: "drive" and/or "calendar".
    - drive_privacy_levels (drive only): PRIVATE (files not shared with anyone) and/or
      SHARED (files shared with someone). Default both, i.e. every file.
    - release_calendar_resources (calendar only): also release the old owner's room and
      resource bookings on transferred events.
    Only future, non-private events on the old owner's primary calendar that have a guest
    or resource are transferred.
    """
    if not applications:
        raise ToolError('applications must include "drive" and/or "calendar".')
    if drive_privacy_levels == []:
        raise ToolError("drive_privacy_levels can't be empty; omit it to transfer every file.")
    if old_owner.lower() == new_owner.lower():
        raise ToolError("old_owner and new_owner must be different users.")
    check_params(
        f"applications={sorted(set(applications))}",
        {
            "drive_privacy_levels": drive_privacy_levels,
            "release_calendar_resources": release_calendar_resources,
        },
        allowed=({"drive_privacy_levels"} if "drive" in applications else set())
        | ({"release_calendar_resources"} if "calendar" in applications else set()),
    )
    apps = ", ".join(sorted(set(applications)))
    require_confirmation(
        "confirm_transfer",
        confirm_transfer,
        f"transfer {apps} data from {old_owner} to {new_owner}",
    )

    transfers = []
    if "drive" in applications:
        levels = drive_privacy_levels or ["PRIVATE", "SHARED"]
        transfers.append(
            {
                "applicationId": DRIVE_APP_ID,
                "applicationTransferParams": [{"key": "PRIVACY_LEVEL", "value": levels}],
            }
        )
    if "calendar" in applications:
        params = (
            [{"key": "RELEASE_RESOURCES", "value": ["TRUE"]}] if release_calendar_resources else []
        )
        transfers.append({"applicationId": CALENDAR_APP_ID, "applicationTransferParams": params})

    client = get_client()
    return await client.post(
        f"{DATA_TRANSFER}/transfers",
        {
            "oldOwnerUserId": await client.user_id(old_owner),
            "newOwnerUserId": await client.user_id(new_owner),
            "applicationDataTransfers": transfers,
        },
    )
