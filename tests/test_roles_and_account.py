import pytest
from conftest import sent_json
from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY
from mcp_google_admin.tools.account import get_account_info, get_user_schemas
from mcp_google_admin.tools.roles import (
    get_role_assignments,
    manage_admin_roles,
    manage_role_assignments,
)

CUSTOMER = f"{DIRECTORY}/customer/my_customer"


async def test_assign_role_to_org_unit_resolves_ids(api):
    api.get(f"{DIRECTORY}/users/a@x.com").respond(json={"id": "111"})
    api.get(f"{CUSTOMER}/orgunits/Sales").respond(json={"orgUnitId": "id:03abc"})
    route = api.post(f"{CUSTOMER}/roleassignments").respond(json={"roleAssignmentId": "ra1"})
    await manage_role_assignments(
        "assign", user_key="a@x.com", role_id="r9", org_unit_path="/Sales"
    )
    assert sent_json(route) == {
        "roleId": "r9",
        "assignedTo": "111",
        "scopeType": "ORG_UNIT",
        "orgUnitId": "03abc",
    }


async def test_unassign_requires_confirmation(api):
    with pytest.raises(ToolError, match=r"confirm_unassign=true"):
        await manage_role_assignments("unassign", assignment_id="ra1")


async def test_include_indirect_without_user_is_rejected(api):
    with pytest.raises(ToolError, match=r"requires user_key"):
        await get_role_assignments(include_indirect=True)


async def test_privilege_missing_service_id_is_rejected(api):
    with pytest.raises(ToolError, match=r"privileges\[0\] must have keys"):
        await manage_admin_roles("create", name="Helpdesk", privileges=[{"privilegeName": "X"}])


async def test_create_role_maps_field_names(api):
    route = api.post(f"{CUSTOMER}/roles").respond(json={})
    privilege = {"privilegeName": "USERS_RETRIEVE", "serviceId": "s1"}
    await manage_admin_roles("create", name="Helpdesk", privileges=[privilege])
    assert sent_json(route) == {"roleName": "Helpdesk", "rolePrivileges": [privilege]}


async def test_account_info_combines_customer_domains_and_aliases(api):
    api.get(f"{DIRECTORY}/customers/my_customer").respond(json={"id": "C01"})
    api.get(f"{CUSTOMER}/domains").respond(json={"domains": [{"domainName": "x.com"}]})
    api.get(f"{CUSTOMER}/domainaliases").respond(json={})
    assert await get_account_info() == {
        "customer": {"id": "C01"},
        "domains": [{"domainName": "x.com"}],
        "domain_aliases": [],
    }


async def test_empty_privileges_are_rejected(api):
    with pytest.raises(ToolError, match=r"can't be empty"):
        await manage_admin_roles("update", role_id="r1", privileges=[])


async def test_no_custom_schemas_returns_empty_list(api):
    api.get(f"{CUSTOMER}/schemas").respond(json={"kind": "admin#directory#schemas", "etag": "e"})
    assert await get_user_schemas() == {"schemas": []}
