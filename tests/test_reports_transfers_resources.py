import pytest
from conftest import sent_json, sent_params
from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DATA_TRANSFER, DIRECTORY, REPORTS
from mcp_google_admin.tools.reports import get_activity_report, get_usage_report
from mcp_google_admin.tools.resources import get_calendar_resources, manage_calendar_resources
from mcp_google_admin.tools.transfers import manage_data_transfers

RESOURCES = f"{DIRECTORY}/customer/my_customer/resources"


async def test_activity_report_builds_path_and_filters(api):
    route = api.get(f"{REPORTS}/activity/users/all/applications/login").respond(json={"items": []})
    await get_activity_report(
        "login", event_name="login_failure", start_time="2026-12-01T00:00:00Z"
    )
    assert sent_params(route) == {
        "eventName": "login_failure",
        "startTime": "2026-12-01T00:00:00Z",
        "maxResults": "1000",
    }


async def test_activity_report_sends_customer_id_when_configured(api, monkeypatch):
    monkeypatch.setenv("GOOGLE_ADMIN_CUSTOMER_ID", "C0123")
    route = api.get(f"{REPORTS}/activity/users/all/applications/admin").respond(json={})
    await get_activity_report("admin")
    assert sent_params(route)["customerId"] == "C0123"


async def test_account_usage_report_rejects_per_user_params(api):
    with pytest.raises(ToolError, match=r"does not use org_unit_id"):
        await get_usage_report("2026-12-10", org_unit_id="03abc")


async def test_account_usage_report_omits_max_results_and_passes_warnings(api):
    warning = {"code": "200", "message": "Data for date 2026-12-16 is not available"}
    route = api.get(f"{REPORTS}/usage/dates/2026-12-16").respond(
        json={"usageReports": [], "warnings": [warning]}
    )
    result = await get_usage_report("2026-12-16", parameters="accounts:num_users")
    assert sent_params(route) == {"parameters": "accounts:num_users"}
    assert result["warnings"] == [warning]


async def test_user_usage_report_uses_user_path(api):
    route = api.get(f"{REPORTS}/usage/users/all/dates/2026-12-10").respond(json={})
    await get_usage_report("2026-12-10", user_key="all", max_results=500)
    assert sent_params(route) == {"maxResults": "500"}


async def test_transfer_without_confirmation_makes_no_calls(api):
    with pytest.raises(ToolError, match=r"transfer drive data from old@x.com to new@x.com"):
        await manage_data_transfers("old@x.com", "new@x.com", ["drive"])
    assert len(api.calls) == 0


async def test_transfer_resolves_ids_and_builds_body(api):
    api.get(f"{DIRECTORY}/users/old@x.com").respond(json={"id": "1"})
    api.get(f"{DIRECTORY}/users/new@x.com").respond(json={"id": "2"})
    route = api.post(f"{DATA_TRANSFER}/transfers").respond(json={"id": "t1"})
    await manage_data_transfers(
        "old@x.com",
        "new@x.com",
        ["drive", "calendar"],
        drive_privacy_levels=["PRIVATE"],
        confirm_transfer=True,
    )
    assert sent_json(route) == {
        "oldOwnerUserId": "1",
        "newOwnerUserId": "2",
        "applicationDataTransfers": [
            {
                "applicationId": "55656082996",
                "applicationTransferParams": [{"key": "PRIVACY_LEVEL", "value": ["PRIVATE"]}],
            },
            {"applicationId": "435070579839", "applicationTransferParams": []},
        ],
    }


async def test_calendar_option_without_calendar_is_rejected(api):
    with pytest.raises(ToolError, match=r"does not use release_calendar_resources"):
        await manage_data_transfers(
            "old@x.com", "new@x.com", ["drive"], release_calendar_resources=True
        )


async def test_transfer_to_same_user_is_rejected(api):
    with pytest.raises(ToolError, match=r"must be different"):
        await manage_data_transfers("a@x.com", "A@x.com", ["drive"], confirm_transfer=True)


async def test_query_on_buildings_is_rejected(api):
    with pytest.raises(ToolError, match=r"only works with resource_type=rooms"):
        await get_calendar_resources("buildings", query="x")


async def test_list_buildings_reads_buildings_key(api):
    api.get(f"{RESOURCES}/buildings").respond(json={"buildings": [{"buildingId": "HQ"}]})
    result = await get_calendar_resources("buildings")
    assert result["buildings"] == [{"buildingId": "HQ"}]


async def test_create_room_missing_required_fields_lists_them(api):
    with pytest.raises(ToolError, match=r"missing resourceName"):
        await manage_calendar_resources("create", "rooms", fields={"resourceId": "r1"})


async def test_feature_update_uses_rename_endpoint(api):
    route = api.post(f"{RESOURCES}/features/Projector/rename").respond(204)
    await manage_calendar_resources("update", "features", "Projector", fields={"name": "Beamer"})
    assert sent_json(route) == {"newName": "Beamer"}


async def test_empty_drive_privacy_levels_are_rejected(api):
    with pytest.raises(ToolError, match=r"can't be empty"):
        await manage_data_transfers(
            "old@x.com", "new@x.com", ["drive"], drive_privacy_levels=[], confirm_transfer=True
        )
