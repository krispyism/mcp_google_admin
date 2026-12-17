"""Shared annotations and argument checks for every tool module."""

from typing import Any

from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

READ_ONLY = ToolAnnotations(readOnlyHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=True)


def check_params(
    context: str,
    given: dict[str, Any],
    required: set[str] = frozenset(),
    allowed: set[str] = frozenset(),
) -> None:
    """Reject missing required params and any set param that `context` doesn't use.

    A param counts as set when it is not None and not False, so bool flags that default
    to False and optional params that default to None are both "unset".
    """
    set_names = {name for name, value in given.items() if value is not None and value is not False}
    missing = sorted(required - set_names)
    unused = sorted(set_names - required - allowed)
    problems = []
    if missing:
        problems.append(f"requires {', '.join(missing)}")
    if unused:
        problems.append(f"does not use {', '.join(unused)}")
    if problems:
        raise ToolError(f"{context} {' and '.join(problems)}.")


def require_confirmation(flag: str, value: bool, what: str) -> None:
    if not value:
        raise ToolError(
            f"This will {what}. Confirm with the user, then call again with {flag}=true."
        )


def merge_fields(explicit: dict[str, Any], extra: dict[str, Any] | None) -> dict[str, Any]:
    """Combine named params (already in API field names) with an extra_fields dict,
    refusing to let one silently overwrite the other."""
    body = {k: v for k, v in explicit.items() if v is not None}
    if extra:
        clashes = sorted(body.keys() & extra.keys())
        if clashes:
            raise ToolError(
                f"{', '.join(clashes)} given both as a parameter and in extra_fields; "
                "pass each field once."
            )
        body.update(extra)
    return body
