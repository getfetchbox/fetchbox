"""The tools Fetchbox's plugins offer assistants (plugin API 1.12, ``@assistant_tool``), each
offered here as a tool of its own, ``<plugin>_<name>``, with the plugin's own inputs.

They're read when fetchbox-mcp starts and again by ``plugin_tools`` (a plugin turned on or
off meanwhile: the assistant is told the list changed). One the plugin doesn't mark harmless
needs the person's yes, as ``api_call_destructive`` does. An older Fetchbox has none.
"""

from __future__ import annotations

import contextlib
import inspect
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from mcp.server.elicitation import AcceptedElicitation, ElicitationResult
from mcp.server.mcpserver import Context, Elicit, MCPServer, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from fetchbox_mcp.general import NOT_ASKED, GoAhead

LIST = "/plugins/assistant-tools"
KEEP = frozenset({"what_will_happen", "user_agreed", "confirmation", "ctx"})  # (its own)


class PluginTools:
    """The plugin tools registered now, by tool name."""

    def __init__(self, mcp: MCPServer, fb: Any) -> None:
        self.mcp = mcp
        self.fb = fb
        self.offered: dict[str, dict[str, Any]] = {}

    async def read(self) -> list[dict[str, Any]]:
        try:
            got = await self.fb.get(LIST)
        except Exception:  # an older Fetchbox, or plugins off: none
            return []
        return [t for t in got or [] if isinstance(t, dict) and t.get("tool")]

    async def sync(self) -> bool:
        """Offer what the plugins offer now; whether that changed."""
        now = {t["tool"]: t for t in await self.read()}
        manager = self.mcp._tool_manager
        changed = False
        for name in set(self.offered) - set(now):
            if name in manager._tools:
                manager.remove_tool(name)
            self.offered.pop(name, None)
            changed = True
        for name, t in now.items():
            if self.offered.get(name) == t:
                continue
            if name in manager._tools:
                manager.remove_tool(name)
            self._add(t)
            self.offered[name] = t
            changed = True
        return changed

    def _add(self, t: dict[str, Any]) -> None:
        schema = dict(t.get("input_schema") or {"type": "object", "properties": {}})
        props: dict[str, Any] = dict(schema.get("properties") or {})
        required = set(schema.get("required") or [])
        harmless = bool(t.get("harmless"))
        names = [n for n in props if n.isidentifier() and n not in KEEP]
        fb, plugin, tool = self.fb, str(t["plugin"]), str(t["name"])

        async def ask(
            what_will_happen: str, user_agreed: bool, ctx: Context
        ) -> Elicit[GoAhead] | str:
            from mcp import types

            if not user_agreed:
                return NOT_ASKED
            session = ctx.request_context.session
            if not session.check_client_capability(
                types.ClientCapabilities(elicitation=types.ElicitationCapability())
            ):
                return NOT_ASKED
            return Elicit(f"Fetchbox's {t.get('plugin_name') or plugin} plugin: "
                          f"{what_will_happen}\n\n(Needs your OK.) Go ahead?", GoAhead)  # fmt: skip

        async def run(**given: Any) -> Any:
            if not harmless:
                if not given.pop("user_agreed", False):
                    raise ToolError(
                        "Not done: ask the person first, and call again once they say yes"
                    )
                given.pop("what_will_happen", None)
                confirmation = given.pop("confirmation", None)
                if not isinstance(confirmation, AcceptedElicitation):
                    raise ToolError("Not done: the person didn't confirm it")
                data = confirmation.data
                if data != NOT_ASKED and not (isinstance(data, GoAhead) and data.go_ahead):
                    raise ToolError("Not done: the person didn't confirm it")
            inputs = {k: v for k, v in given.items() if k in props and v is not None}
            try:
                got = await fb.post(f"/plugins/{plugin}/assistant-tools/{tool}", {"inputs": inputs})
            except Exception as exc:
                raise ToolError(str(exc)) from None
            return got.get("result") if isinstance(got, dict) else got

        params = [
            inspect.Parameter(n, inspect.Parameter.KEYWORD_ONLY, annotation=Any,
                              default=inspect.Parameter.empty if n in required else None)
            for n in sorted(names, key=lambda n: n not in required)
        ]  # fmt: skip
        if not harmless:
            params[0:0] = [
                inspect.Parameter("what_will_happen", inspect.Parameter.KEYWORD_ONLY,
                                  annotation=Annotated[str, Field(min_length=10)]),
                inspect.Parameter("user_agreed", inspect.Parameter.KEYWORD_ONLY, annotation=bool),
                inspect.Parameter("confirmation", inspect.Parameter.KEYWORD_ONLY,
                                  annotation=Annotated[ElicitationResult[GoAhead], Resolve(ask)]),
            ]  # fmt: skip
        run.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
        run.__annotations__ = {p.name: p.annotation for p in params}  # (read for Resolve)
        run.__name__ = str(t["tool"])
        description = str(t.get("description") or "")
        description += f" (from Fetchbox's {t.get('plugin_name') or plugin} plugin)"
        if not harmless:
            description += (". It changes something: tell the person exactly what it will do, "
                            "and use it only after their yes")  # fmt: skip
        registered = self.mcp._tool_manager.add_tool(
            run,
            name=str(t["tool"]),
            description=description,
            annotations=ToolAnnotations(
                readOnlyHint=harmless, destructiveHint=not harmless, openWorldHint=True
            ),
        )
        # what the assistant sees: the plugin's own inputs (descriptions, types, limits)
        shown = registered.parameters
        shown_props = dict(shown.get("properties") or {})
        for n in names:
            shown_props[n] = props[n]
        shown["properties"] = shown_props
        shown["required"] = [n for n in shown.get("required") or [] if n not in props] + sorted(
            n for n in names if n in required
        )


def register(mcp: MCPServer, fb: Any) -> PluginTools:
    tools = PluginTools(mcp, fb)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def plugin_tools(ctx: Context) -> dict[str, Any]:
        """The tools Fetchbox's plugins offer, read again now (a plugin turned on or off
        since): each one's name, what it does, and whether it asks the person first. They're
        also offered as tools of their own."""
        if await tools.sync():
            with contextlib.suppress(Exception):  # (an assistant that doesn't listen for it)
                await ctx.request_context.session.send_tool_list_changed()
        return {"tools": [
            {"tool": n, "plugin": t.get("plugin_name") or t.get("plugin"),
             "description": t.get("description"), "asks_first": not t.get("harmless")}
            for n, t in sorted(tools.offered.items())
        ]}  # fmt: skip

    return tools


def lifespan(tools: PluginTools, inner: Any = None) -> Any:
    """Read the plugins' tools when the server starts (then the assistant's first look at
    the tools has them)."""

    @asynccontextmanager
    async def run(app: MCPServer) -> AsyncIterator[Any]:
        with contextlib.suppress(Exception):  # Fetchbox not reachable: plugin_tools reads them
            await tools.sync()
        if inner is None:
            yield {}
        else:
            async with inner(app) as value:
                yield value

    return run
