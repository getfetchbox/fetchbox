"""All of Fetchbox's API, for what the named tools don't cover: find an endpoint
(`api_endpoints`), call it (`api_call`), or, for what deletes or changes settings, call it
with the person's say-so (`api_call_destructive`).

What counts as harmless is an allowlist, not a blocklist: any change not on it (an endpoint
added later included) needs the destructive tool. What's sent is looked at too: a
``delete_files`` anywhere, keeping that ends in deletion, a Redownload that would delete the
file. The destructive tool asks the person itself where the assistant supports it (MCP
elicitation: nothing happens unless they accept), else wants their agreement stated. Paths
are Fetchbox's own (``/api/v1/...``) and nothing else; streams and sign-in are refused.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Annotated, Any, Literal

from mcp import types
from mcp.server.elicitation import AcceptedElicitation, ElicitationResult
from mcp.server.mcpserver import Context, Elicit, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from fetchbox_mcp import spec

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from fetchbox_mcp.server import Api

Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
ID = r"[^/]+"

# Changes that are harmless: they add, look, search, pause or resume, answer, choose, test
# or preview. Anything else that changes something needs `api_call_destructive`.
SAFE: tuple[tuple[str, str], ...] = (
    ("PUT", rf"/albums/{ID}/edition"),
    ("PATCH", r"/auth/me"),
    ("POST", r"/blocklist"),
    ("POST", rf"/destinations/{ID}/check"),
    ("POST", rf"/download-clients/{ID}/(test|ip-check)"),
    ("POST", r"/download-rules/preview"),
    ("POST", r"/downloads/(other|pause-all|resume-all|reorder)"),
    ("PATCH", rf"/downloads/{ID}"),
    ("POST", rf"/downloads/{ID}/(download-again|pause|recheck|resume)"),
    ("POST", r"/grabs"),
    ("POST", rf"/imports/{ID}/retry"),
    ("POST", rf"/indexers/{ID}/test"),
    ("POST", rf"/jobs/{ID}/(cancel|retry)"),
    ("POST", r"/library/(check|scan|import|migrate/scan|migrate/apply)"),
    ("POST", rf"/library/naming/{ID}/preview"),
    ("POST", rf"/media-servers/{ID}/test"),
    ("POST", r"/music/(artists|want|want-later)"),
    ("POST", r"/naming-templates/preview"),
    ("POST", r"/notices/read"),
    ("POST", rf"/notifications/targets/{ID}/test"),
    ("POST", rf"/plugins/kinds/{ID}/naming/preview"),
    ("POST", rf"/plugins/kinds/{ID}/titles"),
    ("PUT", rf"/plugins/titles/{ID}/(monitored|qualities)"),
    ("POST", rf"/plugins/titles/{ID}/(refresh|search)"),
    ("POST", rf"/plugins/{ID}/(actions|choosers)/{ID}/{ID}"),
    ("POST", rf"/plugins/{ID}/settings/{ID}/test"),
    ("POST", rf"/quality-profiles/{ID}/evaluate"),
    ("POST", rf"/release-scoring/{ID}/(paste|resolve|try)"),
    ("POST", r"/requests"),
    ("POST", r"/requests/files/link"),
    ("POST", rf"/requests/{ID}/(approve|ask-keep|cancel|decline|restore)"),
    ("POST", r"/storage/test-folder"),
    ("POST", r"/system/selftest"),
    ("POST", r"/titles"),
    ("PATCH", rf"/titles/{ID}"),
    ("PUT", rf"/titles/{ID}/albums/{ID}/songs"),
    ("PUT", rf"/titles/{ID}/(background|picture|keep)"),
    ("POST", rf"/titles/{ID}/keep/extend"),
    ("POST", rf"/titles/{ID}/(refresh|rescan|search|versions)"),
    ("PATCH", rf"/titles/{ID}/seasons/{ID}"),
    ("POST", rf"/titles/{ID}/seasons/{ID}/(search|redownload)"),
    ("POST", r"/trending/(match|read)"),
    ("POST", r"/upgrades/(confirm|dismiss)"),
    ("POST", rf"/users/{ID}/(notify-test|watchlist/check)"),
    ("PATCH", rf"/wanted/{ID}"),
    ("POST", rf"/wanted/{ID}/(search|unlock|redownload)"),
    ("POST", r"/watchlist/(sync|lists|trakt|accounts/from-server)"),
    ("POST", rf"/watchlist/items/{ID}/(approve|dismiss)"),
)
_SAFE = [(m, re.compile(rf"^{p}$")) for m, p in SAFE]

# Never through these tools: signing in and out (the session is fetchbox-mcp's own), the
# desktop tray's own calls, and live streams (they never end).
REFUSED = re.compile(
    r"^/(auth/(login|login-code|login-link|logout|setup)|sign-in(/|$)|invites/|"
    r"system/tray/|events/)"
)
DELETING_KEYS = {"delete_files", "delete_file", "delete_from_disk", "delete", "remove_files"}
LEAVING = {"watched", "days", "saved"}  # (a keep mode that ends in deletion)
MAX_TEXT = 24_000


def clean_path(path: str) -> str:
    """Fetchbox's own API path, checked: no other host, no way out of /api/v1."""
    p = (path or "").strip()
    if p.startswith("/api/v1/"):
        p = p[len("/api/v1") :]
    bad = (
        not p.startswith("/")
        or p.startswith("//")
        or "://" in p
        or "\\" in p
        or ".." in p
        or "?" in p
        or "#" in p
        or re.search(r"%(2e|2f|5c|00)", p, re.I)
        or re.search(r"[\s\x00-\x1f]", p)
    )
    if bad or not re.fullmatch(r"/[A-Za-z0-9_\-./:@~%{}]*", p):
        raise ToolError(
            f"Not a Fetchbox API path: {path!r}. Give it like /titles/123 (query values in "
            "`query`, not in the path)"
        )
    if "{" in p or "}" in p:
        raise ToolError(f"Fill in the path's placeholders first: {p}")
    return p.rstrip("/") or "/"


def _deleting(value: Any) -> str | None:
    """Something in what's sent that deletes: its name, or None."""
    if isinstance(value, dict):
        for k, v in value.items():
            if str(k).lower() in DELETING_KEYS and v not in (False, None, 0, "false", "0", ""):
                return str(k)
            if str(k).lower() == "keep" and isinstance(v, dict) and v.get("mode") in LEAVING:
                return "keep (ends in deletion)"
            if str(k).lower() == "keep" and v in LEAVING:
                return "keep (ends in deletion)"
            if str(k).lower() == "mode" and v in LEAVING and "days" in value:
                return "keep (ends in deletion)"
            found = _deleting(v)
            if found:
                return found
    elif isinstance(value, list):
        for v in value:
            found = _deleting(v)
            if found:
                return found
    return None


def why_destructive(
    method: str, path: str, query: dict[str, Any] | None, body: Any, harmless: bool | None = None
) -> str | None:
    """Why a call needs the person's say-so (deletes, changes settings, or isn't known to
    be harmless), or None: it's harmless."""
    m = method.upper()
    if m == "GET":
        return None
    if m == "DELETE":
        return "it deletes or removes something"
    hit = _deleting(query or {}) or _deleting(body)
    if hit and m == "POST" and path == "/requests" and hit.startswith("keep"):
        hit = None  # (someone asking for a title: how long it's kept for them is theirs)
    if hit:
        return f"what's sent deletes ({hit})"
    if re.search(r"/redownload$", path) and not (
        isinstance(body, dict) and body.get("delete_file") is False
    ):
        return "a Redownload deletes the current file unless delete_file is false"
    if re.fullmatch(rf"/titles/{ID}/keep", path) and not (
        isinstance(body, dict) and body.get("mode") == "forever"
    ):
        return "keeping a title for some days or until watched ends in its deletion"
    # (Fetchbox's own marks where it has them; else the same list, kept here for older ones)
    listed = any(m == sm and rx.match(path) for sm, rx in _SAFE) if harmless is None else harmless
    if not listed:
        return "it changes settings, users or files, or isn't known to be harmless"
    return None


def shorten(data: Any) -> Any:
    """An answer the assistant can read: a long list cut (saying so), long text cut."""
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) <= MAX_TEXT:
        return data
    if isinstance(data, list):
        keep: list[Any] = []
        size = 2
        for item in data:
            size += len(json.dumps(item, ensure_ascii=False, default=str)) + 1
            if size > MAX_TEXT:
                break
            keep.append(item)
        return {
            "items": keep,
            "shown": len(keep),
            "of": len(data),
            "note": "cut short: ask for fewer (a limit, a filter) or the next page",
        }
    if isinstance(data, dict):
        for key in ("items", "releases", "titles", "rows"):
            if isinstance(data.get(key), list):
                inner = shorten(data[key])
                if isinstance(inner, dict) and "items" in inner:
                    return {
                        **{k: v for k, v in data.items() if k != key},
                        key: inner["items"],
                        "note": f"{key} cut short: {inner['shown']} of {inner['of']}",
                    }
    return {"text": text[:MAX_TEXT], "note": "cut short (too long to read in one go)"}


class GoAhead(BaseModel):
    go_ahead: bool = Field(description="Do it")


NOT_ASKED = "not asked"  # (an assistant that can't show fetchbox-mcp's own question)


def question(
    method: str, path: str, what_will_happen: str, query: Any, body: Any
) -> tuple[str, str] | None:
    """The call checked, and what the person is asked about it (None: it can't be made)."""
    try:
        p = clean_path(path)
    except ToolError:
        return None
    if REFUSED.match(p):
        return None
    why = why_destructive(method, p, query, body) or "it changes something"
    shown = json.dumps(body, ensure_ascii=False, sort_keys=True)[:600] if body is not None else ""
    message = (
        f"Fetchbox: {what_will_happen}\n\n{method} {p}"
        + (f" {json.dumps(query, ensure_ascii=False, sort_keys=True)}" if query else "")
        + (f"\n{shown}" if shown else "")
        + f"\n\n(Needs your OK: {why}.) Go ahead?"
    )
    return p, message


async def ask_person(
    method: str,
    path: str,
    what_will_happen: str,
    user_agreed: bool,
    ctx: Context,
    query: dict[str, Any] | None = None,
    body: Any = None,
) -> Elicit[GoAhead] | str:
    """fetchbox-mcp's own question to the person, where their assistant can show one
    (both protocol versions: a question mid-call, or "input required" and a retry)."""
    q = question(method, path, what_will_happen, query, body)
    if q is None or not user_agreed:
        return NOT_ASKED
    session = ctx.request_context.session
    if not session.check_client_capability(
        types.ClientCapabilities(elicitation=types.ElicitationCapability())
    ):
        return NOT_ASKED
    return Elicit(q[1], GoAhead)


def register(mcp: MCPServer, fb: Api) -> None:
    async def marked(method: str, path: str) -> bool | None:
        """Fetchbox's own word on a change being harmless (None: this Fetchbox doesn't say)."""
        doc = await spec.openapi(fb)
        if not spec.marks_harmless(doc):
            return None
        op = spec.operation(doc, method, path)
        return bool(op and op.get("x-fetchbox-harmless"))

    def summary_of(schema: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
        """A body's or answer's fields, one level down (name: type, required, words)."""
        if "$ref" in schema:
            schema = components.get(schema["$ref"].rsplit("/", 1)[-1], {})
        if schema.get("type") == "array" and isinstance(schema.get("items"), dict):
            inner = summary_of(schema["items"], components)
            return {"list of": inner} if inner else {"list": True}
        props = schema.get("properties") or {}
        need = set(schema.get("required") or [])
        out: dict[str, Any] = {}
        for name, p in props.items():
            kind = (
                p.get("type")
                or (p.get("$ref", "").rsplit("/", 1)[-1])
                or "/".join(
                    str(x.get("type") or x.get("$ref", "").rsplit("/", 1)[-1])
                    for x in p.get("anyOf", [])
                )
            )
            words = (p.get("description") or "")[:120]
            enum = p.get("enum")
            out[name] = " ".join(
                x
                for x in [
                    str(kind),
                    "(required)" if name in need else "",
                    f"one of {enum}" if enum else "",
                    words,
                ]
                if x
            )
        return out

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def api_endpoints(
        search: Annotated[
            str, Field(description='Words: what you want to do or read ("indexer test", "logs")')
        ],
        detail: Annotated[
            bool, Field(description="Each one's parameters, body fields and answer's fields")
        ] = True,
        limit: Annotated[int, Field(ge=1, le=40)] = 12,
    ) -> dict[str, Any]:
        """Find Fetchbox API endpoints for what the named tools don't do: settings, logs,
        history, health, users, indexers, download clients, naming, backups, and the rest.
        Each says what it does, what it takes, and which tool calls it (`api_call`, or
        `api_call_destructive` when it deletes or changes settings)."""
        doc = await spec.openapi(fb)
        components = (doc.get("components") or {}).get("schemas") or {}
        words = [w for w in re.split(r"\W+", search.casefold()) if w]
        found: list[tuple[int, str, str, dict[str, Any]]] = []
        for path, ops in (doc.get("paths") or {}).items():
            short = path.removeprefix("/api/v1")
            for method, op in ops.items():
                if method not in ("get", "post", "put", "patch", "delete"):
                    continue
                hay = " ".join(
                    [
                        method,
                        short,
                        op.get("summary") or "",
                        op.get("description") or "",
                        " ".join(op.get("tags") or []),
                    ]
                ).casefold()
                score = sum(hay.count(w) + 3 * short.casefold().count(w) for w in words)
                if score and all(w in hay for w in words[:3]):
                    found.append((score, method.upper(), short, op))
        found.sort(key=lambda x: -x[0])
        out = []
        for _, method, short, op in found[:limit]:
            if REFUSED.match(short):
                continue
            filled = re.sub(r"\{[^}]+\}", "x1", short)
            says = op.get("x-fetchbox-harmless") if spec.marks_harmless(doc) else None
            if method == "GET":
                says = True
            harm = why_destructive(method, filled, None, None, None if says is None else bool(says))
            tool = "api_call_destructive" if harm else "api_call"
            row: dict[str, Any] = {
                "method": method,
                "path": short,
                "does": (op.get("summary") or "")
                + (
                    ": " + op["description"].split("\n\n")[0][:300] if op.get("description") else ""
                ),
                "tool": tool,
            }
            if detail:
                params = [
                    " ".join(
                        x
                        for x in [
                            p["name"],
                            f"({p['in']}",
                            "required)" if p.get("required") else "optional)",
                            (p.get("description") or "")[:100],
                        ]
                        if x
                    )
                    for p in op.get("parameters") or []
                    if p.get("in") in ("path", "query")
                ]
                if params:
                    row["parameters"] = params
                body = ((op.get("requestBody") or {}).get("content") or {}).get("application/json")
                if body:
                    row["body"] = summary_of(body.get("schema") or {}, components)
                ok = (op.get("responses") or {}).get("200") or (op.get("responses") or {}).get(
                    "201"
                )
                schema = (((ok or {}).get("content") or {}).get("application/json") or {}).get(
                    "schema"
                )
                if schema:
                    row["answers"] = summary_of(schema, components)
            out.append(row)
        return {"endpoints": out or f"nothing matches {search!r}: try other words"}

    async def send(method: str, path: str, query: dict[str, Any] | None, body: Any) -> Any:
        q = {k: v for k, v in (query or {}).items() if v is not None}
        has_body = body is not None and method in ("POST", "PUT", "PATCH")
        r = await fb.call(method, path, params=q or None, body=body if has_body else None)
        return shorten(r) if r is not None else {"done": True}

    @mcp.tool(
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
    )
    async def api_call(
        method: Annotated[Method, Field(description="GET to read; POST/PUT/PATCH to change")],
        path: Annotated[str, Field(description="From `api_endpoints`, filled in: /titles/123")],
        query: Annotated[
            dict[str, Any] | None, Field(description='Query parameters ({"limit": 20})')
        ] = None,
        body: Annotated[Any, Field(description="The JSON body, for POST/PUT/PATCH")] = None,
    ) -> Any:
        """Call any Fetchbox API endpoint that reads, or changes something harmlessly (adds,
        searches, pauses, answers, tests, previews). Prefer a named tool when there is one.
        What deletes or changes settings is refused here: use `api_call_destructive`, after
        telling the person exactly what will happen and getting their yes."""
        p = clean_path(path)
        if REFUSED.match(p):
            raise ToolError("Not through this tool: signing in, the desktop tray and live streams")
        why = why_destructive(method, p, query, body, await marked(method, p))
        if why:
            raise ToolError(
                f"Not done: {method} {p} needs the person's say-so ({why}). Tell them exactly "
                "what it will do, and if they agree, use `api_call_destructive`"
            )
        return await send(method, p, query, body)

    @mcp.tool(
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)
    )
    async def api_call_destructive(
        method: Annotated[Method, Field(description="The method")],
        path: Annotated[str, Field(description="From `api_endpoints`, filled in")],
        what_will_happen: Annotated[
            str,
            Field(
                min_length=10,
                description="In plain words, what this does, as you told the person "
                '("Delete the title Dune and its files")',
            ),
        ],
        user_agreed: Annotated[
            bool, Field(description="The person said yes to exactly this, just now")
        ],
        confirmation: Annotated[ElicitationResult[GoAhead], Resolve(ask_person)],
        query: Annotated[dict[str, Any] | None, Field(description="Query parameters")] = None,
        body: Annotated[Any, Field(description="The JSON body")] = None,
    ) -> Any:
        """Call an endpoint that deletes something or changes settings, users, keys, backups
        or files. Only after telling the person exactly what will happen and their yes. Where
        the assistant supports it, they're also asked here, and nothing happens unless they
        accept."""
        p = clean_path(path)
        if REFUSED.match(p):
            raise ToolError("Not through this tool: signing in, the desktop tray and live streams")
        if not user_agreed:
            raise ToolError("Not done: ask the person first, and call again once they say yes")
        if not isinstance(confirmation, AcceptedElicitation):
            raise ToolError("Not done: the person didn't confirm it")
        data: Any = confirmation.data
        if data != NOT_ASKED and not (isinstance(data, GoAhead) and data.go_ahead):
            raise ToolError("Not done: the person didn't confirm it")
        return await send(method, p, query, body)
