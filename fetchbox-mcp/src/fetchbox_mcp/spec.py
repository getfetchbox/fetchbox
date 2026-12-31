"""What the Fetchbox at hand offers, from its own API description (read once): an
operation's marks (``x-fetchbox-harmless``), whether an endpoint or a body field exists.
So the tools use what Fetchbox works out itself where it can, and still work with an older
Fetchbox that doesn't yet."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from mcp.server.mcpserver.exceptions import ToolError

if TYPE_CHECKING:
    from fetchbox_mcp.server import Api

API = "/api/v1"
_specs: dict[int, dict[str, Any]] = {}


async def openapi(fb: Api) -> dict[str, Any]:
    """Fetchbox's API description (empty when it can't be read)."""
    key = id(fb)
    if key not in _specs:
        try:
            _specs[key] = dict(await fb.get("/openapi.json"))
        except ToolError:
            return {}
    return _specs[key]


def _template_rx(template: str) -> re.Pattern[str]:
    return re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(template)) + "$")


def operation(spec: dict[str, Any], method: str, path: str) -> dict[str, Any] | None:
    """The operation a call (method, a filled-in path under /api/v1) is, or None."""
    for template, ops in (spec.get("paths") or {}).items():
        if template.startswith(API) and _template_rx(template[len(API) :]).match(path):
            op = ops.get(method.lower())
            if isinstance(op, dict):
                return op
    return None


def marks_harmless(spec: dict[str, Any]) -> bool:
    """This Fetchbox marks its harmless changes (newer ones do)."""
    return any(isinstance(op, dict) and "x-fetchbox-harmless" in op
               for ops in (spec.get("paths") or {}).values() for op in ops.values())  # fmt: skip


def has(spec: dict[str, Any], method: str, template: str) -> bool:
    """This Fetchbox has the endpoint (``template`` as in its description: /titles/people)."""
    op = ((spec.get("paths") or {}).get(API + template) or {}).get(method.lower())
    return isinstance(op, dict)


def body_has(spec: dict[str, Any], schema: str, name: str) -> bool:
    """A body (its schema's name) takes this field."""
    s = ((spec.get("components") or {}).get("schemas") or {}).get(schema) or {}
    return name in (s.get("properties") or {})
