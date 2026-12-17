import pytest
from conftest import sent_json, sent_params
from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY
from mcp_google_admin.tools.orgunits import get_org_units, manage_org_units

ORGUNITS = f"{DIRECTORY}/customer/my_customer/orgunits"


async def test_get_one_strips_slash_and_encodes_spaces(api):
    route = api.get(f"{ORGUNITS}/Sales%20Team/West").respond(json={"name": "West"})
    await get_org_units(org_unit_path="/Sales Team/West")
    assert route.called


async def test_list_children_of_parent(api):
    route = api.get(ORGUNITS).respond(json={"organizationUnits": []})
    await get_org_units(parent_path="/Sales", scope="children")
    assert sent_params(route) == {"orgUnitPath": "/Sales", "type": "children"}


async def test_create_defaults_parent_to_root(api):
    route = api.post(ORGUNITS).respond(json={})
    await manage_org_units("create", name="Interns")
    assert sent_json(route) == {"name": "Interns", "parentOrgUnitPath": "/"}


async def test_move_patches_parent(api):
    route = api.patch(f"{ORGUNITS}/Interns").respond(json={})
    await manage_org_units("update", org_unit_path="/Interns", parent_path="/Eng")
    assert sent_json(route) == {"parentOrgUnitPath": "/Eng"}


async def test_delete_requires_confirmation(api):
    with pytest.raises(ToolError, match=r"confirm_delete=true"):
        await manage_org_units("delete", org_unit_path="/Interns")


async def test_get_one_with_scope_is_rejected(api):
    with pytest.raises(ToolError, match=r"does not use scope"):
        await get_org_units(org_unit_path="/Sales", scope="children")


async def test_root_path_is_rejected_with_alternative(api):
    with pytest.raises(ToolError, match=r'scope="allIncludingParent"'):
        await get_org_units(org_unit_path="/")
