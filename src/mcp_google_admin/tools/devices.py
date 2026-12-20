"""Devices: managed mobile devices (Android/iOS) and ChromeOS devices."""

import json
from typing import Any, Literal

from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY, GoogleAPIError, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import READ_ONLY, WRITE, check_params, require_confirmation

SortOrder = Literal["ASCENDING", "DESCENDING"]
BATCH_LIMIT = 50  # batchChangeStatus and moveDevicesToOu take at most 50 device IDs


def _devices_url(customer_id: str, kind: str) -> str:
    return f"{DIRECTORY}/customer/{customer_id}/devices/{kind}"


@mcp.tool(annotations=READ_ONLY)
async def get_mobile_devices(
    resource_id: str | None = None,
    query: str | None = None,
    projection: Literal["BASIC", "FULL"] = "BASIC",
    order_by: Literal["deviceId", "email", "lastSync", "model", "name", "os", "status", "type"]
    | None = None,
    sort_order: SortOrder | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get one managed mobile device, or search/list them.

    - resource_id: the device's resourceId. Returns that device. Can't be combined with
      the list parameters.
    - query: mobile search operators, e.g. "email:jane@example.com", "status:blocked",
      "model:pixel", "os:ios". Full syntax:
      https://developers.google.com/workspace/admin/directory/v1/search-operators
    - projection: FULL adds hardware, network and app details.
    - order_by + sort_order: sort the list.
    - Pagination: max_results 1-100 (default 100), page_token, or fetch_all=true.
    """
    client = get_client()
    base = _devices_url(client.customer_id, "mobile")
    if resource_id:
        check_params(
            "Looking up one device (resource_id)",
            {
                "query": query,
                "order_by": order_by,
                "sort_order": sort_order,
                "max_results": max_results,
                "page_token": page_token,
                "fetch_all": fetch_all,
            },
        )
        return await client.get(f"{base}/{seg(resource_id)}", {"projection": projection})
    return await client.list_pages(
        base,
        "mobiledevices",
        params={
            "query": query,
            "projection": projection,
            "orderBy": order_by,
            "sortOrder": sort_order,
        },
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_chromeos_devices(
    device_id: str | None = None,
    query: str | None = None,
    org_unit_path: str | None = None,
    include_child_org_units: bool = False,
    count_only: bool = False,
    projection: Literal["BASIC", "FULL"] = "BASIC",
    order_by: Literal[
        "annotatedLocation", "annotatedUser", "lastSync", "notes", "serialNumber", "status"
    ]
    | None = None,
    sort_order: SortOrder | None = None,
    max_results: int | None = None,
    page_token: str | None = None,
    fetch_all: bool = False,
) -> dict[str, Any]:
    """Get one ChromeOS device, search/list them, or count them.

    - device_id: returns that device. Can't be combined with the list parameters.
    - query: e.g. "status:provisioned", "user:jane", "sync:2026-01-01..",
      "recent_user:jane@example.com", "asset_id:1234", "id:<serial number>". Full syntax:
      https://developers.google.com/workspace/admin/directory/v1/list-query-operators
    - org_unit_path: only devices in this org unit ("/Sales"); include_child_org_units
      adds units below it (needs org_unit_path).
    - count_only: return just the number of matching devices (uses query, org_unit_path
      and include_child_org_units).
    - projection: FULL adds recent users, active time, CPU/memory/disk reports.
    - order_by + sort_order: sort the list.
    - Pagination: max_results 1-300 (default 100), page_token, or fetch_all=true.
    """
    client = get_client()
    base = _devices_url(client.customer_id, "chromeos")
    list_only = {
        "order_by": order_by,
        "sort_order": sort_order,
        "max_results": max_results,
        "page_token": page_token,
        "fetch_all": fetch_all,
    }
    if device_id:
        check_params(
            "Looking up one device (device_id)",
            {
                **list_only,
                "query": query,
                "org_unit_path": org_unit_path,
                "include_child_org_units": include_child_org_units,
                "count_only": count_only,
            },
        )
        return await client.get(f"{base}/{seg(device_id)}", {"projection": projection})

    if include_child_org_units and not org_unit_path:
        raise ToolError("include_child_org_units requires org_unit_path.")
    filters = {
        # Google documents this without the leading "/", but the count endpoint rejects
        # that form (INVALID_OU_ID); both endpoints accept the full path.
        "orgUnitPath": org_unit_path,
        "includeChildOrgunits": "true" if include_child_org_units else None,
    }
    if count_only:
        check_params(
            "count_only",
            {**list_only, "projection": None if projection == "BASIC" else projection},
        )
        params = {k: v for k, v in {**filters, "filter": query}.items() if v is not None}
        return await client.get(f"{base}:countChromeOsDevices", params)
    return await client.list_pages(
        base,
        "chromeosdevices",
        params={
            **filters,
            "query": query,
            "projection": projection,
            "orderBy": order_by,
            "sortOrder": sort_order,
        },
        max_results=max_results,
        page_token=page_token,
        fetch_all=fetch_all,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_chromeos_command_result(device_id: str, command_id: str) -> dict[str, Any]:
    """Get the state and result of a command sent with manage_chromeos_devices
    action=command (state: PENDING, EXPIRED, CANCELLED, SENT_TO_DEVICE, ACKED_BY_DEVICE,
    EXECUTED_BY_DEVICE; result holds e.g. the screenshot URL or error)."""
    client = get_client()
    base = _devices_url(client.customer_id, "chromeos")
    return await client.get(f"{base}/{seg(device_id)}/commands/{seg(command_id)}")


MOBILE_ACTIONS = {
    "approve": "approve",
    "block": "block",
    "account_wipe": "admin_account_wipe",
    "full_wipe": "admin_remote_wipe",
    "cancel_wipe_then_activate": "cancel_remote_wipe_then_activate",
    "cancel_wipe_then_block": "cancel_remote_wipe_then_block",
}
MOBILE_CONFIRM_FLAGS = {
    "account_wipe": "confirm_wipe",
    "full_wipe": "confirm_wipe",
    "delete": "confirm_delete",
}


@mcp.tool(annotations=WRITE)
async def manage_mobile_devices(
    action: Literal[
        "approve",
        "block",
        "account_wipe",
        "full_wipe",
        "cancel_wipe_then_activate",
        "cancel_wipe_then_block",
        "delete",
    ],
    resource_id: str,
    confirm_wipe: bool = False,
    confirm_delete: bool = False,
) -> dict[str, Any]:
    """Act on one managed mobile device (resource_id from get_mobile_devices).

    - approve / block: allow or block the device's access to Workspace data.
    - account_wipe: remove only the work account and its data. confirm_wipe=true.
    - full_wipe: factory-reset the whole device, personal data included. confirm_wipe=true.
    - cancel_wipe_then_activate / cancel_wipe_then_block: cancel a pending wipe.
    - delete: remove the device from management (it re-registers if it syncs again).
      confirm_delete=true.
    """
    confirm_flag = MOBILE_CONFIRM_FLAGS.get(action)
    check_params(
        f"action={action}",
        {"confirm_wipe": confirm_wipe, "confirm_delete": confirm_delete},
        allowed={confirm_flag} if confirm_flag else set(),
    )
    client = get_client()
    url = f"{_devices_url(client.customer_id, 'mobile')}/{seg(resource_id)}"
    if action == "delete":
        require_confirmation("confirm_delete", confirm_delete, f"remove device {resource_id}")
        await client.delete(url)
        return {"deleted": resource_id}
    if action == "account_wipe":
        require_confirmation(
            "confirm_wipe", confirm_wipe, f"wipe the work account from {resource_id}"
        )
    elif action == "full_wipe":
        require_confirmation("confirm_wipe", confirm_wipe, f"factory-reset device {resource_id}")
    await client.post(f"{url}/action", {"action": MOBILE_ACTIONS[action]})
    return {"device": resource_id, "action": action, "status": "requested"}


ChromeCommand = Literal[
    "REBOOT",
    "TAKE_A_SCREENSHOT",
    "SET_VOLUME",
    "CAPTURE_LOGS",
    "FETCH_SUPPORT_PACKET",
    "WIPE_USERS",
    "REMOTE_POWERWASH",
]
DeprovisionReason = Literal[
    "SAME_MODEL_REPLACEMENT",
    "DIFFERENT_MODEL_REPLACEMENT",
    "RETIRING_DEVICE",
    "UPGRADE_TRANSFER",
    "NOT_REQUIRED",
]
CHROMEOS_ACTIONS: dict[str, tuple[set[str], set[str]]] = {
    "update": (set(), {"annotated_user", "annotated_location", "annotated_asset_id", "notes"}),
    "move": ({"org_unit_path"}, set()),
    "disable": (set(), set()),
    "reenable": (set(), set()),
    "deprovision": ({"deprovision_reason"}, {"confirm_deprovision"}),
    "command": ({"command"}, {"volume", "confirm_wipe"}),
}
STATUS_ACTIONS = {
    "disable": "CHANGE_CHROME_OS_DEVICE_STATUS_ACTION_DISABLE",
    "reenable": "CHANGE_CHROME_OS_DEVICE_STATUS_ACTION_REENABLE",
    "deprovision": "CHANGE_CHROME_OS_DEVICE_STATUS_ACTION_DEPROVISION",
}


@mcp.tool(annotations=WRITE)
async def manage_chromeos_devices(
    action: Literal["update", "move", "disable", "reenable", "deprovision", "command"],
    device_ids: list[str],
    annotated_user: str | None = None,
    annotated_location: str | None = None,
    annotated_asset_id: str | None = None,
    notes: str | None = None,
    org_unit_path: str | None = None,
    deprovision_reason: DeprovisionReason | None = None,
    command: ChromeCommand | None = None,
    volume: int | None = None,
    confirm_deprovision: bool = False,
    confirm_wipe: bool = False,
) -> dict[str, Any]:
    """Update, move, disable, re-enable, deprovision or send commands to ChromeOS devices.
    device_ids takes one or more device IDs; state the count to the user before acting
    on several.

    - update: any of annotated_user, annotated_location, annotated_asset_id, notes.
    - move: org_unit_path (e.g. "/Sales/Chromebooks"), max 50 IDs.
    - disable / reenable: block or restore use of the device (max 50 IDs).
    - deprovision: remove from management and free its license (max 50 IDs).
      deprovision_reason required; confirm_deprovision=true. Can't be undone remotely:
      the device must be re-enrolled by hand.
    - command: command required.
      REBOOT, TAKE_A_SCREENSHOT (kiosk/managed guest sessions only), CAPTURE_LOGS,
      FETCH_SUPPORT_PACKET, SET_VOLUME (volume 0-100 required);
      WIPE_USERS (removes all user profiles) and REMOTE_POWERWASH (factory reset) need
      confirm_wipe=true. Check progress with get_chromeos_command_result.
    """
    if not device_ids:
        raise ToolError("device_ids must list at least one device ID.")
    required, optional = CHROMEOS_ACTIONS[action]
    check_params(
        f"action={action}",
        {
            "annotated_user": annotated_user,
            "annotated_location": annotated_location,
            "annotated_asset_id": annotated_asset_id,
            "notes": notes,
            "org_unit_path": org_unit_path,
            "deprovision_reason": deprovision_reason,
            "command": command,
            "volume": volume,
            "confirm_deprovision": confirm_deprovision,
            "confirm_wipe": confirm_wipe,
        },
        required,
        optional,
    )
    client = get_client()
    base = _devices_url(client.customer_id, "chromeos")
    count = len(device_ids)

    if action in ("move", *STATUS_ACTIONS) and count > BATCH_LIMIT:
        raise ToolError(f"action={action} accepts at most {BATCH_LIMIT} devices per call.")

    if action == "move":
        await client.request(
            "POST",
            f"{base}/moveDevicesToOu",
            params={"orgUnitPath": org_unit_path},
            json={"deviceIds": device_ids},
        )
        return {"moved": device_ids, "org_unit_path": org_unit_path}

    if action in STATUS_ACTIONS:
        body = {"deviceIds": device_ids, "changeChromeOsDeviceStatusAction": STATUS_ACTIONS[action]}
        if action == "deprovision":
            require_confirmation(
                "confirm_deprovision",
                confirm_deprovision,
                f"deprovision {count} ChromeOS device(s); they must be re-enrolled by hand",
            )
            body["deprovisionReason"] = f"DEPROVISION_REASON_{deprovision_reason}"
        return await client.post(f"{base}:batchChangeStatus", body)

    if action == "update":
        fields = {
            "annotatedUser": annotated_user,
            "annotatedLocation": annotated_location,
            "annotatedAssetId": annotated_asset_id,
            "notes": notes,
        }
        body = {k: v for k, v in fields.items() if v is not None}
        if not body:
            raise ToolError("action=update needs at least one field to change.")
        return await _per_device(device_ids, lambda d: client.patch(f"{base}/{seg(d)}", body))

    # command
    if (command == "SET_VOLUME") != (volume is not None):
        raise ToolError("volume (0-100) is required for SET_VOLUME and only used by it.")
    if command in ("WIPE_USERS", "REMOTE_POWERWASH"):
        require_confirmation(
            "confirm_wipe", confirm_wipe, f"run {command} on {count} ChromeOS device(s)"
        )
    elif confirm_wipe:
        raise ToolError("confirm_wipe only applies to WIPE_USERS and REMOTE_POWERWASH.")
    body = {"commandType": command}
    if volume is not None:
        body["payload"] = json.dumps({"volume": volume})
    return await _per_device(
        device_ids, lambda d: client.post(f"{base}/{seg(d)}:issueCommand", body)
    )


async def _per_device(device_ids: list[str], call) -> dict[str, Any]:
    """Run one API call per device, collecting successes and failures."""
    succeeded: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    for device_id in device_ids:
        try:
            succeeded.append({"device_id": device_id, "result": await call(device_id)})
        except GoogleAPIError as error:
            failed.append({"device_id": device_id, "error": str(error)})
    return {"succeeded": succeeded, "failed": failed}
