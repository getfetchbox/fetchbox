"""Following what was asked for: adding several titles at once (progress per title), then
following them as Fetchbox looks for, grabs, downloads and files them; and the library,
the queue and the calendar as resources an assistant can read and be told about.

What's followed is Fetchbox's own state (each title's state, its downloads), read again
every little while: fetchbox-mcp relays it, it doesn't decide it. Following runs in the
background (an acquisition's id to ask about), so it works with every assistant; one that
listens for resource changes is told when a followed acquisition, or the queue, changes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Any, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.subscriptions import ResourceUpdated
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from fetchbox_mcp.more import clean

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from fetchbox_mcp.server import Api

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
EVERY = 20.0  # seconds between looks, in the background
FOR_AT_MOST = 12 * 3600.0  # then it stops following (asking again starts it anew)
ACTIVE = ("queued", "downloading", "paused", "completed")


class Wanted(BaseModel):
    kind: Literal["movie", "series", "music"] = Field(
        description="movie, series, or music (an artist)"
    )
    name: str = Field(description="Its name, as `search` or `person` gave it")
    tmdb_id: int | None = Field(default=None, description="A movie or show: its tmdb_id")
    mbid: str | None = Field(default=None, description="An artist: their mbid")


@dataclass
class Acquisition:
    id: str
    titles: dict[str, str]  # title id -> its name
    started: float = field(default_factory=time.monotonic)
    last: dict[str, Any] = field(default_factory=dict)
    task: asyncio.Task[None] | None = None
    sessions: list[Any] = field(default_factory=list)


async def where_they_are(fb: Api, titles: dict[str, str]) -> dict[str, Any]:
    """Each title's stage now, from Fetchbox: here, downloading (how far, stuck?), looking
    for it, not out yet, ... and how many are done."""
    downloads = await fb.get("/downloads", status=list(ACTIVE))
    by_title: dict[str, list[dict[str, Any]]] = {}
    for d in downloads:
        if d.get("title_id"):
            by_title.setdefault(d["title_id"], []).append(d)
    rows = []
    done = 0
    for tid, name in titles.items():
        try:
            t = await fb.get(f"/titles/{tid}")
        except ToolError:
            rows.append({"title_id": tid, "name": name, "stage": "No longer in the library"})
            continue
        state = t.get("state") or {}
        tone = state.get("tone")
        mine = by_title.get(tid, [])
        busy = [d for d in mine if d.get("status") in ("queued", "downloading", "paused")]
        if tone == "acquired" and not busy:
            stage = "Here"
            done += 1
        elif busy:
            d = max(busy, key=lambda d: d.get("progress") or 0)
            pct = round((d.get("progress") or 0) * 100)
            stage = {"queued": "Waiting to download", "paused": "Paused"}.get(
                d.get("status") or "", f"Downloading, {pct}%"
            )
        elif mine:
            stage = "Downloaded, being filed"
        else:
            stage = state.get("label") or "Looking for it"
        stuck = next((d.get("stuck") for d in mine if d.get("stuck")), None)
        rows.append(
            clean({"title_id": tid, "name": t.get("name") or name, "stage": stage, "stuck": stuck})
        )
    return {"done": done, "of": len(titles), "titles": rows, "all_here": done == len(titles)}


def register(mcp: MCPServer, fb: Api) -> None:
    jobs: dict[str, Acquisition] = {}

    async def tell(job: Acquisition, *uris: str) -> None:
        """An assistant listening (either protocol) told these changed."""
        bus = getattr(mcp, "_subscriptions", None)
        for uri in uris:
            if bus is not None:
                with contextlib.suppress(Exception):  # (no one listening: fine)
                    await bus.publish(ResourceUpdated(uri=uri))
            for session in list(job.sessions):
                try:
                    await session.send_resource_updated(uri)
                except Exception:  # (that assistant gone)
                    job.sessions.remove(session)

    async def follow(job: Acquisition) -> None:
        while time.monotonic() - job.started < FOR_AT_MOST:
            await asyncio.sleep(EVERY)
            try:
                now = await where_they_are(fb, job.titles)
            except Exception:  # (Fetchbox busy or restarting: next time)
                continue
            if now != job.last:
                downloads_moved = [r.get("stage") for r in now["titles"]] != [
                    r.get("stage") for r in job.last.get("titles", [])
                ]
                job.last = now
                await tell(
                    job,
                    f"fetchbox://acquisitions/{job.id}",
                    *(["fetchbox://downloads"] if downloads_moved else []),
                )
            if now.get("all_here"):
                return

    def start(titles: dict[str, str], ctx: Context | None) -> Acquisition:
        job = Acquisition(id=secrets.token_hex(4), titles=titles)
        if ctx is not None:
            with contextlib.suppress(Exception):  # (outside a request: no one to tell)
                job.sessions.append(ctx.request_context.session)
        job.task = asyncio.get_running_loop().create_task(follow(job))
        jobs[job.id] = job
        for old in [j for j in jobs.values() if j.task is not None and j.task.done()][:-20]:
            jobs.pop(old.id, None)  # (keep the last finished ones to ask about)
        return job

    # ---- adding several -----------------------------------------------------------------

    @mcp.tool(annotations=WRITE)
    async def add_many(
        titles: Annotated[
            list[Wanted],
            Field(
                min_length=1,
                max_length=50,
                description="What to add (from `search`, `person`, ...)",
            ),
        ],
        quality_profile_id: Annotated[
            str | None,
            Field(
                description="A quality from `quality_profiles`; empty: each type's default "
                "from your Quality & rules settings"
            ),
        ] = None,
        search_now: Annotated[bool, Field(description="Look for them straight away")] = True,
        follow_them: Annotated[
            bool, Field(description="Follow them as they're found, downloaded and filed")
        ] = True,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Add several movies, shows or artists at once ("everything of Nolan's I'm
        missing"), each in the quality your Quality & rules settings give its type unless
        one is named. Says which were added, already there, or couldn't be; and (with
        follow_them) gives an acquisition to ask about (`acquisition_status`) as they come in."""
        from fetchbox_mcp.server import add_in_background, title_line

        added: dict[str, str] = {}
        out = []
        for n, w in enumerate(titles, 1):
            if ctx is not None:
                await ctx.report_progress(n - 1, len(titles), f"Adding {w.name}")
            try:
                if w.kind == "music":
                    if not w.mbid:
                        raise ToolError("an artist needs their mbid")
                    body: dict[str, Any] = {"mbid": w.mbid, "search": search_now}
                    path = "/music/artists"
                else:
                    if not w.tmdb_id:
                        raise ToolError("a movie or show needs its tmdb_id")
                    body = {"kind": w.kind, "tmdb_id": w.tmdb_id, "search": search_now}
                    path = "/titles"
                if quality_profile_id:
                    body["profile_id"] = quality_profile_id
                t = await add_in_background(fb, path, body, w.name)
            except ToolError as e:
                said = str(e)
                if "already in the library" in said:
                    out.append({"name": w.name, "result": "already in the library"})
                else:
                    out.append({"name": w.name, "result": "not added", "why": said})
                continue
            if t is None:
                out.append({"name": w.name, "result": "being added (its source is busy)"})
                continue
            added[t["id"]] = t.get("name") or w.name
            out.append({"name": w.name, "result": "added", **title_line(t)})
        if ctx is not None:
            await ctx.report_progress(len(titles), len(titles), "Done")
        result: dict[str, Any] = {"titles": out, "added": len(added)}
        if follow_them and added:
            job = start(added, ctx)
            result["acquisition_id"] = job.id
            result["follow"] = (
                f"acquisition_status('{job.id}'), or the resource fetchbox://acquisitions/{job.id}"
            )
        return result

    # ---- following ----------------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def follow_acquisition(
        title_ids: Annotated[
            list[str], Field(min_length=1, max_length=100, description="Library ids to follow")
        ],
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Follow titles as Fetchbox looks for, grabs, downloads and files them (ones just
        added, or any). Gives an acquisition id for `acquisition_status`."""
        titles: dict[str, str] = {}
        for tid in title_ids:
            t = await fb.get(f"/titles/{tid}")
            titles[tid] = t.get("name") or tid
        job = start(titles, ctx)
        job.last = await where_they_are(fb, titles)
        return {"acquisition_id": job.id, **job.last}

    @mcp.tool(annotations=READ)
    async def acquisition_status(
        acquisition_id: Annotated[
            str, Field(description="From `add_many` or `follow_acquisition`")
        ],
        wait_seconds: Annotated[
            int, Field(ge=0, le=60, description="Wait up to this long for something to change")
        ] = 0,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Where each followed title is: looking for it, waiting or downloading (how far, and
        whether it looks stuck), being filed, or here; and how many are done. With
        wait_seconds, it waits for a change, saying how far it's got meanwhile."""
        job = jobs.get(acquisition_id)
        if job is None:
            raise ToolError(
                "No such acquisition (fetchbox-mcp was restarted?): follow the titles again"
            )
        now = await where_they_are(fb, job.titles)
        deadline = time.monotonic() + wait_seconds
        while (
            wait_seconds and now == job.last and not now["all_here"] and time.monotonic() < deadline
        ):
            if ctx is not None:
                await ctx.report_progress(
                    now["done"], now["of"], f"{now['done']} of {now['of']} here"
                )
            await asyncio.sleep(min(5.0, max(0.0, deadline - time.monotonic())))
            now = await where_they_are(fb, job.titles)
        if now != job.last:  # (seen here first: listeners told, as the follower would)
            moved = [r.get("stage") for r in now["titles"]] != [
                r.get("stage") for r in job.last.get("titles", [])
            ]
            job.last = now
            await tell(job, f"fetchbox://acquisitions/{job.id}",
                       *(["fetchbox://downloads"] if moved else []))  # fmt: skip
        following = job.task is not None and not job.task.done()
        return {**now, "still_following": following}

    # ---- resources ----------------------------------------------------------------------

    @mcp.resource(
        "fetchbox://acquisitions/{acquisition_id}",
        name="An acquisition",
        mime_type="application/json",
    )
    async def acquisition(acquisition_id: str) -> str:
        """Where each title of a followed acquisition is, as `acquisition_status` says."""
        job = jobs.get(acquisition_id)
        if job is None:
            return json.dumps({"error": "no such acquisition"})
        return json.dumps(job.last or await where_they_are(fb, job.titles), ensure_ascii=False)

    @mcp.resource("fetchbox://library", name="The library", mime_type="application/json")
    async def library_resource() -> str:
        """The library's titles (up to 2000): kind, name, year, and what of each is here."""
        from fetchbox_mcp.server import title_line

        out: list[dict[str, Any]] = []
        cursor = None
        for _ in range(4):
            page = await fb.get("/titles", limit=500, cursor=cursor, sort="sort_name")
            out += [title_line(t) for t in page["items"]]
            cursor = page.get("next_cursor")
            if not cursor:
                break
        return json.dumps({"titles": out, "more": bool(cursor)}, ensure_ascii=False)

    @mcp.resource("fetchbox://downloads", name="The download queue", mime_type="application/json")
    async def downloads_resource() -> str:
        """What's downloading, waiting or paused: how far, and whether it looks stuck."""
        rows = await fb.get("/downloads", status=["queued", "downloading", "paused"])
        return json.dumps(
            [
                clean(
                    {
                        "name": d.get("name"),
                        "status": d.get("status"),
                        "progress": f"{round((d.get('progress') or 0) * 100)}%",
                        "stuck": d.get("stuck"),
                        "title_id": d.get("title_id"),
                    }
                )
                for d in rows
            ],
            ensure_ascii=False,
        )

    @mcp.resource("fetchbox://calendar", name="Coming out", mime_type="application/json")
    async def calendar_resource() -> str:
        """What's coming out in the next 14 days, of what's in the library."""
        import datetime as dt

        first = dt.date.today()
        items = await fb.get(
            "/calendar", start=first.isoformat(), end=(first + dt.timedelta(days=13)).isoformat()
        )
        return json.dumps(
            [
                clean(
                    {
                        "date": e.get("date"),
                        "name": e.get("name"),
                        "season": e.get("season"),
                        "episode": e.get("episode"),
                        "album": e.get("album"),
                        "release": e.get("release"),
                        "state": e.get("state"),
                    }
                )
                for e in items
            ],
            ensure_ascii=False,
        )
