import httpx
import pytest
from conftest import sent_json, sent_params
from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY, GROUPS_SETTINGS
from mcp_google_admin.tools.groups import (
    get_group_members,
    get_group_settings,
    get_groups,
    manage_group_members,
    manage_group_settings,
    manage_groups,
)

GROUPS = f"{DIRECTORY}/groups"
MEMBERS = f"{GROUPS}/team@x.com/members"


async def test_groups_for_member_send_user_key_without_customer(api):
    route = api.get(GROUPS).respond(json={"groups": []})
    await get_groups(member_key="a@x.com")
    assert sent_params(route) == {"userKey": "a@x.com"}


async def test_member_check_reports_indirect_membership(api):
    api.get(f"{GROUPS}/team@x.com/hasMember/a@x.com").respond(json={"isMember": True})
    api.get(f"{MEMBERS}/a@x.com").respond(
        404, json={"error": {"code": 404, "message": "Resource Not Found: memberKey"}}
    )
    result = await get_group_members("team@x.com", member_key="a@x.com")
    assert result["is_member"] is True
    assert result["direct"] is False


async def test_member_list_joins_roles(api):
    route = api.get(MEMBERS).respond(json={"members": []})
    await get_group_members("team@x.com", roles=["OWNER", "MANAGER"])
    assert sent_params(route)["roles"] == "OWNER,MANAGER"


async def test_group_settings_request_json_not_atom(api):
    route = api.get(f"{GROUPS_SETTINGS}/team@x.com").respond(
        json={"whoCanJoin": "INVITED_CAN_JOIN"}
    )
    await get_group_settings("team@x.com")
    assert sent_params(route) == {"alt": "json"}


async def test_settings_booleans_become_strings(api):
    route = api.patch(f"{GROUPS_SETTINGS}/team@x.com").respond(json={})
    await manage_group_settings(
        "team@x.com", {"allowExternalMembers": True, "whoCanPostMessage": "ALL_MEMBERS_CAN_POST"}
    )
    assert sent_json(route) == {
        "allowExternalMembers": "true",
        "whoCanPostMessage": "ALL_MEMBERS_CAN_POST",
    }
    assert sent_params(route) == {"alt": "json"}


async def test_unknown_or_invalid_settings_are_all_reported(api):
    with pytest.raises(ToolError) as caught:
        await manage_group_settings("team@x.com", {"whoCanAdd": "X", "whoCanJoin": "EVERYONE"})
    message = str(caught.value)
    assert "unknown setting 'whoCanAdd'" in message
    assert "whoCanJoin must be one of ANYONE_CAN_JOIN" in message


async def test_add_members_reports_partial_failure(api):
    api.post(MEMBERS).mock(
        side_effect=[
            httpx.Response(200, json={"email": "a@x.com"}),
            httpx.Response(409, json={"error": {"code": 409, "message": "Member already exists."}}),
        ]
    )
    result = await manage_group_members("add", "team@x.com", ["a@x.com", "b@x.com"])
    assert result["succeeded"] == ["a@x.com"]
    assert result["failed"][0]["email"] == "b@x.com"
    assert "already exists" in result["failed"][0]["error"]


async def test_add_member_defaults_role_to_member(api):
    route = api.post(MEMBERS).respond(json={})
    await manage_group_members("add", "team@x.com", ["a@x.com"])
    assert sent_json(route) == {"email": "a@x.com", "role": "MEMBER"}


async def test_remove_members_requires_confirmation_naming_count(api):
    with pytest.raises(ToolError, match=r"remove 2 member\(s\)"):
        await manage_group_members("remove", "team@x.com", ["a@x.com", "b@x.com"])


async def test_update_role_requires_role(api):
    with pytest.raises(ToolError, match=r"requires role"):
        await manage_group_members("update_role", "team@x.com", ["a@x.com"])


async def test_create_group_posts_fields(api):
    route = api.post(GROUPS).respond(json={"id": "g1"})
    await manage_groups("create", email="new@x.com", name="New")
    assert sent_json(route) == {"email": "new@x.com", "name": "New"}


async def test_delete_group_requires_confirmation(api):
    with pytest.raises(ToolError, match=r"permanently delete"):
        await manage_groups("delete", group_key="team@x.com")
