import json

import httpx
import pytest
from conftest import sent_json, sent_params
from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY
from mcp_google_admin.tools.devices import (
    get_chromeos_devices,
    manage_chromeos_devices,
    manage_mobile_devices,
)

MOBILE = f"{DIRECTORY}/customer/my_customer/devices/mobile"
CHROMEOS = f"{DIRECTORY}/customer/my_customer/devices/chromeos"


async def test_full_wipe_requires_confirmation_then_sends_remote_wipe(api):
    route = api.post(f"{MOBILE}/r1/action").respond(204)
    with pytest.raises(ToolError, match=r"factory-reset"):
        await manage_mobile_devices("full_wipe", "r1")
    assert not route.called
    await manage_mobile_devices("full_wipe", "r1", confirm_wipe=True)
    assert sent_json(route) == {"action": "admin_remote_wipe"}


async def test_block_rejects_wipe_confirmation(api):
    with pytest.raises(ToolError, match=r"does not use confirm_wipe"):
        await manage_mobile_devices("block", "r1", confirm_wipe=True)


async def test_count_only_uses_count_endpoint_with_filter(api):
    route = api.get(f"{CHROMEOS}:countChromeOsDevices").respond(json={"count": "7"})
    result = await get_chromeos_devices(
        count_only=True, query="status:provisioned", org_unit_path="/Sales"
    )
    assert result == {"count": "7"}
    assert sent_params(route) == {"orgUnitPath": "/Sales", "filter": "status:provisioned"}


async def test_count_only_with_paging_is_rejected(api):
    with pytest.raises(ToolError, match=r"does not use fetch_all"):
        await get_chromeos_devices(count_only=True, fetch_all=True)


async def test_deprovision_needs_reason_and_confirmation(api):
    with pytest.raises(ToolError, match=r"requires deprovision_reason"):
        await manage_chromeos_devices("deprovision", ["d1"], confirm_deprovision=True)
    with pytest.raises(ToolError, match=r"re-enrolled by hand"):
        await manage_chromeos_devices("deprovision", ["d1"], deprovision_reason="RETIRING_DEVICE")


async def test_deprovision_sends_full_reason_enum(api):
    route = api.post(f"{CHROMEOS}:batchChangeStatus").respond(json={})
    await manage_chromeos_devices(
        "deprovision", ["d1", "d2"], deprovision_reason="RETIRING_DEVICE", confirm_deprovision=True
    )
    assert sent_json(route) == {
        "deviceIds": ["d1", "d2"],
        "changeChromeOsDeviceStatusAction": "CHANGE_CHROME_OS_DEVICE_STATUS_ACTION_DEPROVISION",
        "deprovisionReason": "DEPROVISION_REASON_RETIRING_DEVICE",
    }


async def test_status_change_over_batch_limit_is_rejected(api):
    with pytest.raises(ToolError, match=r"at most 50"):
        await manage_chromeos_devices("disable", [f"d{i}" for i in range(51)])


async def test_move_sends_org_unit_as_query_param(api):
    route = api.post(f"{CHROMEOS}/moveDevicesToOu").respond(204)
    await manage_chromeos_devices("move", ["d1"], org_unit_path="/Kiosks")
    assert sent_params(route) == {"orgUnitPath": "/Kiosks"}
    assert sent_json(route) == {"deviceIds": ["d1"]}


async def test_set_volume_sends_json_payload(api):
    route = api.post(f"{CHROMEOS}/d1:issueCommand").respond(json={"commandId": "c1"})
    result = await manage_chromeos_devices("command", ["d1"], command="SET_VOLUME", volume=40)
    body = sent_json(route)
    assert body["commandType"] == "SET_VOLUME"
    assert json.loads(body["payload"]) == {"volume": 40}
    assert result["succeeded"][0]["result"] == {"commandId": "c1"}


async def test_volume_without_set_volume_is_rejected(api):
    with pytest.raises(ToolError, match=r"volume"):
        await manage_chromeos_devices("command", ["d1"], command="REBOOT", volume=10)


async def test_powerwash_requires_wipe_confirmation(api):
    with pytest.raises(ToolError, match=r"REMOTE_POWERWASH on 1"):
        await manage_chromeos_devices("command", ["d1"], command="REMOTE_POWERWASH")


async def test_command_reports_per_device_failures(api):
    api.post(f"{CHROMEOS}/d1:issueCommand").respond(json={"commandId": "c1"})
    api.post(f"{CHROMEOS}/d2:issueCommand").mock(
        return_value=httpx.Response(400, json={"error": {"code": 400, "message": "Device offline"}})
    )
    result = await manage_chromeos_devices("command", ["d1", "d2"], command="REBOOT")
    assert [s["device_id"] for s in result["succeeded"]] == ["d1"]
    assert result["failed"][0]["device_id"] == "d2"


async def test_update_patches_annotations(api):
    route = api.patch(f"{CHROMEOS}/d1").respond(json={})
    await manage_chromeos_devices("update", ["d1"], annotated_asset_id="A-100")
    assert sent_json(route) == {"annotatedAssetId": "A-100"}


async def test_move_over_batch_limit_is_rejected(api):
    with pytest.raises(ToolError, match=r"action=move accepts at most 50"):
        await manage_chromeos_devices("move", [f"d{i}" for i in range(51)], org_unit_path="/K")


async def test_include_child_org_units_without_path_is_rejected(api):
    with pytest.raises(ToolError, match=r"requires org_unit_path"):
        await get_chromeos_devices(include_child_org_units=True)


async def test_one_device_with_max_results_is_rejected(api):
    with pytest.raises(ToolError, match=r"does not use max_results"):
        await get_chromeos_devices(device_id="d1", max_results=5)
