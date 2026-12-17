import pytest
from conftest import sent_json, sent_params
from fastmcp.exceptions import ToolError

from mcp_google_admin.client import DIRECTORY
from mcp_google_admin.tools.users import (
    get_user_access,
    get_users,
    manage_user_aliases,
    manage_user_security,
    manage_users,
)

USERS = f"{DIRECTORY}/users"


async def test_list_users_sends_customer_query_and_page_size(api):
    route = api.get(USERS).respond(json={"users": [{"primaryEmail": "a@x.com"}]})
    result = await get_users(query="isSuspended=true", max_results=10)
    assert sent_params(route) == {
        "customer": "my_customer",
        "query": "isSuspended=true",
        "projection": "basic",
        "maxResults": "10",
    }
    assert result["count"] == 1


async def test_list_users_with_domain_sends_domain_not_customer(api):
    route = api.get(USERS).respond(json={"users": []})
    await get_users(domain="x.com", show_deleted=True)
    params = sent_params(route)
    assert params["domain"] == "x.com"
    assert params["showDeleted"] == "true"
    assert "customer" not in params


async def test_get_one_user_with_list_params_is_rejected(api):
    with pytest.raises(ToolError, match=r"does not use query"):
        await get_users(user_key="a@x.com", query="name:a")


async def test_get_one_user_fetches_by_email(api):
    route = api.get(f"{USERS}/a@x.com").respond(json={"primaryEmail": "a@x.com"})
    assert (await get_users(user_key="a@x.com", projection="full"))["primaryEmail"] == "a@x.com"
    assert sent_params(route) == {"projection": "full"}


async def test_user_access_combines_tokens_and_app_passwords(api):
    api.get(f"{USERS}/a@x.com/tokens").respond(json={"items": [{"clientId": "c1"}]})
    api.get(f"{USERS}/a@x.com/asps").respond(json={})
    assert await get_user_access("a@x.com") == {
        "oauth_tokens": [{"clientId": "c1"}],
        "app_passwords": [],
    }


async def test_create_without_password_generates_temporary_one(api):
    route = api.post(USERS).respond(json={"id": "1", "primaryEmail": "n@x.com"})
    result = await manage_users(
        "create", primary_email="n@x.com", given_name="New", family_name="User"
    )
    body = sent_json(route)
    assert body["name"] == {"givenName": "New", "familyName": "User"}
    assert body["changePasswordAtNextLogin"] is True
    assert result["temporary_password"] == body["password"]
    assert len(body["password"]) >= 12


async def test_create_with_password_in_extra_fields_keeps_it(api):
    route = api.post(USERS).respond(json={"id": "1"})
    result = await manage_users(
        "create",
        primary_email="n@x.com",
        given_name="N",
        family_name="U",
        extra_fields={"password": "Chosen-Pass-123"},
    )
    assert sent_json(route)["password"] == "Chosen-Pass-123"
    assert "temporary_password" not in result


async def test_update_field_given_twice_is_rejected(api):
    with pytest.raises(ToolError, match=r"orgUnitPath given both"):
        await manage_users(
            "update",
            user_key="a@x.com",
            org_unit_path="/Sales",
            extra_fields={"orgUnitPath": "/Eng"},
        )


async def test_update_given_name_only_patches_just_that_part_of_name(api):
    route = api.patch(f"{USERS}/a@x.com").respond(json={})
    await manage_users("update", user_key="a@x.com", given_name="Jo")
    assert sent_json(route) == {"name": {"givenName": "Jo"}}


async def test_update_with_nothing_to_change_is_rejected(api):
    with pytest.raises(ToolError, match=r"at least one field"):
        await manage_users("update", user_key="a@x.com")


async def test_suspend_with_unrelated_param_is_rejected(api):
    with pytest.raises(ToolError, match=r"action=suspend does not use password"):
        await manage_users("suspend", user_key="a@x.com", password="x")


async def test_suspend_patches_suspended_true(api):
    route = api.patch(f"{USERS}/a@x.com").respond(json={})
    await manage_users("suspend", user_key="a@x.com")
    assert sent_json(route) == {"suspended": True}


async def test_delete_without_confirmation_makes_no_call(api):
    route = api.delete(f"{USERS}/a@x.com").respond(204)
    with pytest.raises(ToolError, match=r"confirm_delete=true"):
        await manage_users("delete", user_key="a@x.com")
    assert not route.called


async def test_delete_with_confirmation_deletes(api):
    route = api.delete(f"{USERS}/a@x.com").respond(204)
    result = await manage_users("delete", user_key="a@x.com", confirm_delete=True)
    assert route.called
    assert result["deleted"] == "a@x.com"


async def test_undelete_defaults_to_root_org_unit(api):
    route = api.post(f"{USERS}/12345/undelete").respond(204)
    await manage_users("undelete", user_key="12345")
    assert sent_json(route) == {"orgUnitPath": "/"}


async def test_make_super_admin_requires_confirmation_then_posts_status(api):
    route = api.post(f"{USERS}/a@x.com/makeAdmin").respond(204)
    with pytest.raises(ToolError, match=r"confirm_super_admin"):
        await manage_users("make_super_admin", user_key="a@x.com")
    await manage_users("revoke_super_admin", user_key="a@x.com", confirm_super_admin=True)
    assert sent_json(route) == {"status": False}


async def test_remove_alias_deletes_alias_path(api):
    route = api.delete(f"{USERS}/a@x.com/aliases/al@x.com").respond(204)
    await manage_user_aliases("remove", "a@x.com", "al@x.com")
    assert route.called


async def test_revoke_token_requires_client_id(api):
    with pytest.raises(ToolError, match=r"requires client_id"):
        await manage_user_security("revoke_token", "a@x.com")


async def test_turn_off_2sv_requires_confirmation(api):
    route = api.post(f"{USERS}/a@x.com/twoStepVerification/turnOff").respond(204)
    with pytest.raises(ToolError, match=r"confirm_turn_off_2sv=true"):
        await manage_user_security("turn_off_2sv", "a@x.com")
    await manage_user_security("turn_off_2sv", "a@x.com", confirm_turn_off_2sv=True)
    assert route.call_count == 1


async def test_delete_app_password_requires_confirmation(api):
    route = api.delete(f"{USERS}/a@x.com/asps/7").respond(204)
    with pytest.raises(ToolError, match=r"confirm_revoke=true"):
        await manage_user_security("delete_app_password", "a@x.com", code_id=7)
    await manage_user_security("delete_app_password", "a@x.com", code_id=7, confirm_revoke=True)
    assert route.call_count == 1
