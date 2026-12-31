"""The marks the web app puts on posters, on every answer: a movie or show a tool names by its
TMDB id says ``on_media_server: "Plex"`` when the server has it (whether or not Fetchbox
manages it: "In Plex"), and ``downloadable_now`` when a release of it in the top quality is
out with enough seeders (the violet "Downloadable"; an artist too, by its mbid). One step for
every tool, so a new tool gets them too. Not known is no mark, never "not downloadable".
"""

from __future__ import annotations

import functools
import time
from typing import Any

from mcp.server.mcpserver import MCPServer

KEEP_SECONDS = 600.0  # as long as Fetchbox keeps it
READY_SECONDS = 300.0  # as the web app reads it again
GROUPS = {
    "movies": "movie",
    "shows": "series",
    "series": "series",
    "tv": "series",
    "artists": "music",
}
SKIP = frozenset({"api_call", "api_call_destructive", "api_endpoints"})  # (the API as it is)


class ServerHave:
    def __init__(self, fb: Any) -> None:
        self.fb = fb
        self._kept: dict[str, tuple[float, str, set[int]]] = {}
        self._ready: tuple[float, dict[str, Any]] | None = None

    async def ready(self) -> dict[str, Any]:
        """What's downloadable now (GET /trending/downloadable), kept 5 minutes."""
        if self._ready and time.monotonic() - self._ready[0] < READY_SECONDS:
            return self._ready[1]
        try:
            got = await self.fb.get("/trending/downloadable")
            known = got if isinstance(got, dict) else {}
        except Exception:  # an older Fetchbox, or someone who may not read it: no marks
            known = {}
        self._ready = (time.monotonic(), known)
        return known

    async def of(self, kind: str) -> tuple[str, set[int]]:
        hit = self._kept.get(kind)
        if hit and time.monotonic() - hit[0] < KEEP_SECONDS:
            return hit[1], hit[2]
        try:
            got = await self.fb.get("/media-servers/have", kind=kind)
            app, ids = str(got.get("app") or ""), {int(i) for i in got.get("tmdb_ids") or []}
        except Exception:  # no media server, an older Fetchbox, or someone who may not read it
            app, ids = "", set()
        self._kept[kind] = (time.monotonic(), app, ids)
        return app, ids


def _found(value: Any, kind: str | None, out: list[tuple[dict[str, Any], str]]) -> None:
    if isinstance(value, list):
        for v in value:
            _found(v, kind, out)
    elif isinstance(value, dict):
        own = value.get("kind")
        here = own if own in ("movie", "series") else kind
        if here and isinstance(value.get("tmdb_id"), int):
            out.append((value, here))
        elif isinstance(value.get("mbid"), str) and (own == "music" or kind == "music"):
            out.append((value, "music"))
        for k, v in value.items():
            if isinstance(v, (list, dict)):
                _found(v, GROUPS.get(k, here), out)


async def mark(value: Any, have: ServerHave, kind: str | None = None) -> Any:
    """Each movie or show in the answer the media server has: marked with the server."""
    found: list[tuple[dict[str, Any], str]] = []
    _found(value, kind if kind in ("movie", "series") else None, found)
    for k in {k for _, k in found} - {"music"}:
        app, ids = await have.of(k)
        if not ids:
            continue
        for d, dk in found:
            if dk == k and d["tmdb_id"] in ids:
                d["on_media_server"] = app or "media server"
    if found:
        ready = await have.ready()
        for d, dk in found:
            key = f"artist:{d['mbid']}" if dk == "music" else str(d["tmdb_id"])
            m = (ready.get(dk) or {}).get(key)
            if isinstance(m, dict):
                d["downloadable_now"] = {x: y for x, y in {
                    "quality": m.get("quality"), "seeders": m.get("seeders"),
                    "episode": m.get("episode") or None, "album": m.get("album") or None,
                    "seen": m.get("checked_at")}.items() if y is not None}  # fmt: skip
    return value


def mark_every_tool(mcp: MCPServer, fb: Any) -> ServerHave:
    have = ServerHave(fb)
    for name, tool in list(mcp._tool_manager._tools.items()):
        if name in SKIP:
            continue
        orig = tool.fn

        def wrap(fn: Any) -> Any:
            @functools.wraps(fn)
            async def marked(*args: Any, **kwargs: Any) -> Any:
                return await mark(await fn(*args, **kwargs), have, kwargs.get("kind"))

            return marked

        tool.fn = wrap(orig)
    return have
