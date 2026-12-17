import sys

from mcp_google_admin.server import mcp


def main() -> None:
    if sys.argv[1:] == ["auth"]:
        from mcp_google_admin.auth import run_auth_flow

        run_auth_flow()
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
