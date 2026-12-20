"""Account: customer details, domains and custom user attribute schemas (read-only)."""

from typing import Any

from mcp_google_admin.client import DIRECTORY, seg
from mcp_google_admin.server import get_client, mcp
from mcp_google_admin.tools import READ_ONLY


@mcp.tool(annotations=READ_ONLY)
async def get_account_info() -> dict[str, Any]:
    """Get the Workspace account: customer ID, primary domain, organization name and
    address, creation time, plus every verified domain and domain alias."""
    client = get_client()
    customer_url = f"{DIRECTORY}/customer/{client.customer_id}"
    customer = await client.get(f"{DIRECTORY}/customers/{seg(client.customer_id)}")
    domains = await client.get(f"{customer_url}/domains")
    aliases = await client.get(f"{customer_url}/domainaliases")
    return {
        "customer": customer,
        "domains": domains.get("domains", []),
        "domain_aliases": aliases.get("domainAliases", []),
    }


@mcp.tool(annotations=READ_ONLY)
async def get_user_schemas() -> dict[str, Any]:
    """List custom user attribute schemas and their fields. Indexed fields can be
    searched with get_users query="schemaName.fieldName=value"; get_users
    projection="full" returns their values under customSchemas."""
    client = get_client()
    data = await client.get(f"{DIRECTORY}/customer/{client.customer_id}/schemas")
    return {"schemas": data.get("schemas", [])}  # Google omits the key when there are none
