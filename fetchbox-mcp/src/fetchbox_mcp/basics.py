"""Everyday things people ask for that need no endpoint-hunting: how big the library is,
stop or start looking for something, cancel or retry a download, remove a title. Removing
and cancelling need the person's yes (asked by fetchbox-mcp where the assistant can show it).
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp import types
from mcp.server.elicitation import AcceptedElicitation, ElicitationResult
from mcp.server.mcpserver import Context, Elicit, MCPServer, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from fetchbox_mcp.general import NOT_ASKED, GoAhead

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
CHANGE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
DESTROY = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)
MAX_PAGES = 40
ROLES = {"admin": "Admin", "requester": "Requester"}


async def ask(what_will_happen: str, user_agreed: bool, ctx: Context) -> Elicit[GoAhead] | str:
    """fetchbox-mcp's own question, where the assistant can show one."""
    if not user_agreed:
        return NOT_ASKED
    session = ctx.request_context.session
    if not session.check_client_capability(
        types.ClientCapabilities(elicitation=types.ElicitationCapability())
    ):
        return NOT_ASKED
    return Elicit(f"Fetchbox: {what_will_happen}\n\n(Needs your OK.) Go ahead?", GoAhead)


def agreed(user_agreed: bool, confirmation: Any) -> None:
    if not user_agreed:
        raise ToolError("Not done: ask the person first, and call again once they say yes")
    if not isinstance(confirmation, AcceptedElicitation):
        raise ToolError("Not done: the person didn't confirm it")
    data = confirmation.data
    if data != NOT_ASKED and not (isinstance(data, GoAhead) and data.go_ahead):
        raise ToolError("Not done: the person didn't confirm it")


Said = Annotated[
    str,
    Field(min_length=10, description='What this does, as you told the person ("Remove Dune '
          'and delete its files")'),
]  # fmt: skip
Agreed = Annotated[bool, Field(description="The person said yes to exactly this, just now")]
Confirmation = Annotated[ElicitationResult[GoAhead], Resolve(ask)]


def register(mcp: MCPServer, fb: Any) -> None:
    from fetchbox_mcp.server import has_some

    @mcp.tool(annotations=READ)
    async def library_summary() -> dict[str, Any]:
        """How big the library is: per kind (movies, shows, music, plugin kinds), how many
        titles, how many are here (all or some of them downloaded), how many are still
        wanted and how many aren't out yet; for shows and music, episodes and albums here
        of how many. Use it for "how many ... do I have" and before saying the library is
        empty."""
        out: dict[str, dict[str, Any]] = {}
        cursor = None
        for _ in range(MAX_PAGES):
            page = await fb.get("/titles", limit=500, cursor=cursor)
            for t in page["items"]:
                k = str(t.get("kind"))
                row = out.setdefault(k, {"titles": 0, "here": 0, "wanted": 0, "not_out_yet": 0})
                row["titles"] += 1
                if has_some(t):
                    row["here"] += 1
                elif (t.get("state") or {}).get("tone") == "upcoming":
                    row["not_out_yet"] += 1
                else:
                    row["wanted"] += 1
                stats = t.get("episodes") or t.get("albums") or t.get("items") or {}
                unit = "episodes" if t.get("episodes") else "albums" if t.get("albums") else ""
                if unit:
                    row[f"{unit}_here"] = row.get(f"{unit}_here", 0) + int(
                        stats.get("acquired") or 0
                    )
                    row[f"{unit}_in_all"] = row.get(f"{unit}_in_all", 0) + int(stats.get(unit) or 0)
            cursor = page.get("next_cursor")
            if not cursor:
                break
        names = {"movie": "movies", "series": "shows", "music": "artists"}
        note = "here: downloaded (all or part); not_out_yet: wanted, not released"
        return {"library": {names.get(k, k): v for k, v in sorted(out.items())}, "note": note}

    @mcp.tool(annotations=READ)
    async def search_by_subject(
        subject: Annotated[
            str, Field(description='What it\'s about: "food", "heist", "christmas"')
        ],
        kind: Annotated[str, Field(description="movie, series, music or any")] = "any",
    ) -> dict[str, Any]:
        """Movies, shows or albums about a subject (what they're about, not their names):
        "food" gives Chef and The Menu, "christmas" Christmas albums. Several words: those
        matching all of them first ("romantic chocolate": Chocolat; a genre word counts as
        its genre), then any ("food or cooking"). From Fetchbox (TMDB's
        subjects; MusicBrainz's tags for music), each with its status. Use it for "movies
        about ..." rather than guessing names."""
        out: dict[str, Any] = {}
        for k in ("movie", "series"):
            if kind not in ("any", k):
                continue
            try:
                got = await fb.get("/discovery/about", q=subject, kind=k)
            except ToolError as exc:
                if "404" in str(exc):  # (an older Fetchbox)
                    raise ToolError(
                        "This Fetchbox can't search by subject yet (update it)"
                    ) from None
                raise
            if got.get("items"):
                out["movies" if k == "movie" else "shows"] = {
                    "subjects": got.get("subjects"),
                    "titles": [{x: y for x, y in {
                        "tmdb_id": h.get("tmdb_id"), "name": h.get("name"), "year": h.get("year"),
                        "overview": (h.get("overview") or "")[:200] or None,
                        "rating": h.get("rating"), "in_library": h.get("in_library")}.items()
                        if y is not None} for h in got["items"][:20]],
                }  # fmt: skip
        if kind in ("any", "music"):
            try:
                got = await fb.get("/music/subject", q=subject)
            except ToolError:
                got = {}
            if got.get("albums"):
                out["albums"] = [{x: y for x, y in {
                    "title": a.get("title"), "artist": a.get("artist"), "year": a.get("year"),
                    "mbid": a.get("mbid"), "artist_in_library": a.get("artist_in_library")}.items()
                    if y is not None} for a in got["albums"][:20]]  # fmt: skip
        return out or {"found": f"nothing Fetchbox knows as being about {subject!r}"}

    @mcp.tool(annotations=READ)
    async def complete_collections(
        kind: Annotated[str, Field(description="movie, series or music")] = "movie",
    ) -> dict[str, Any]:
        """What you've started and not finished: film series ("Harry Potter: 5 of 7", with
        the released parts you don't have), shows with seasons out you don't have, artists
        with studio albums you don't have; nearest to complete first. Get what's missing with
        `add_movie_or_show` (a film's tmdb_id), `get_season`, or `get_album`."""
        if kind not in ("movie", "series", "music"):
            raise ToolError("kind is movie, series or music")
        got = await fb.get("/discovery/collections", kind=kind)
        out: dict[str, Any] = {"collections": [
            {k: v for k, v in {
                "name": c.get("name"), "have": f"{c.get('have')} of {c.get('total')}",
                "title_id": c.get("title_id"), "collection_id": c.get("collection_id"),
                "missing": [{x: y for x, y in m.items() if y is not None and x != "poster_url"}
                            for m in c.get("missing") or []],
            }.items() if v is not None}
            for c in got.get("items") or []
        ]}  # fmt: skip
        if got.get("reading"):
            out["note"] = "still finding which series your films are in: ask again shortly"
        if got.get("needs_key"):
            out["note"] = "film series need a TMDB key in Fetchbox (Settings > Posters & info)"
        return out

    @mcp.tool(annotations=CHANGE)
    async def follow_person(
        person_id: Annotated[int, Field(description="Their TMDB person id (from `person`)")],
        role: Annotated[
            str, Field(description="directing, writing or acting; empty: what they're known for")
        ] = "",
    ) -> dict[str, Any]:
        """Follow someone: their new and upcoming films and shows in that role come in like a
        followed list's (added, or waiting for a yes, as Fetchbox's watchlist settings say);
        not their past work. "Get every new Villeneuve film." """
        url = f"https://www.themoviedb.org/person/{int(person_id)}" + (f"#{role}" if role else "")
        got = await fb.post("/watchlist/lists", {"url": url})
        return {"following": got.get("name"), "list_id": got.get("id")}

    @mcp.tool(annotations=CHANGE)
    async def follow_series(
        collection_id: Annotated[
            int,
            Field(
                description="A film series' TMDB collection id "
                "(from `complete_collections` or `details`)"
            ),
        ],
    ) -> dict[str, Any]:
        """Follow a film series (a TMDB collection): its new films come in like a followed
        list's."""
        url = f"https://www.themoviedb.org/collection/{int(collection_id)}"
        got = await fb.post("/watchlist/lists", {"url": url})
        return {"following": got.get("name"), "list_id": got.get("id")}

    @mcp.tool(annotations=READ)
    async def media_server_library(
        kind: Annotated[str, Field(description="movie or series")] = "movie",
        name: Annotated[str | None, Field(description="Part of a name; empty: all")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 100,
    ) -> dict[str, Any]:
        """What's on the media server (Plex, Jellyfin, Emby), by name and year: everything
        it has, whether or not Fetchbox manages it (`title_id` when it does). Use it for
        "what's in my Plex" and "do I have ... anywhere"; Fetchbox reads it for you."""
        if kind not in ("movie", "series"):
            raise ToolError("kind is movie or series")
        try:
            got = await fb.get("/media-servers/library", kind=kind, q=name or None)
        except ToolError as exc:
            if "404" not in str(exc) and "Not Found" not in str(exc):
                raise
            have = await fb.get("/media-servers/have", kind=kind)  # (an older Fetchbox)
            return {"server": have.get("app") or None, "count": len(have.get("tmdb_ids") or []),
                    "tmdb_ids": have.get("tmdb_ids"),
                    "note": "this Fetchbox says only their ids (update it for names)"}  # fmt: skip
        items = got.get("items") or []
        return {
            "server": got.get("app") or None,
            "has_in_all": got.get("total"),
            "matching": len(items),
            "titles": [
                {k: v for k, v in i.items() if v is not None and k != "imdb_id"}
                for i in items[:limit]
            ],
            "more": len(items) > limit,
        }

    @mcp.tool(annotations=READ)
    async def connections() -> dict[str, Any]:
        """Everything Fetchbox is connected to, with the status Settings shows each: indexers
        (Enabled, Disabled, Backing off and why), download clients (running or not, what
        each is used for), media servers (and their last problem), watchlist accounts (a
        problem), plugins (Running, Not running, Paused, Settings needed, Update available,
        kept apart or not) and people (Admin or Requester, Invite not used, Watchlist
        problem)."""

        async def read(path: str) -> list[dict[str, Any]]:
            try:
                got = await fb.get(path)
            except ToolError:
                return []
            return got if isinstance(got, list) else []

        def status(enabled: Any, err: Any = None, backing: Any = None) -> str:
            if not enabled:
                return "Disabled"
            if backing:
                return "Backing off"
            return "Problem" if err else "Enabled"

        out: dict[str, Any] = {}
        out["indexers"] = [{k: v for k, v in {
            "name": i.get("name"),
            "status": status(i.get("enabled"), None, i.get("disabled_until")),
            "backing_off_until": i.get("disabled_until"), "last_error": i.get("last_error"),
            "failures": i.get("failure_count") or None}.items() if v is not None}
            for i in await read("/indexers")]  # fmt: skip
        out["download_clients"] = [{k: v for k, v in {
            "name": c.get("name"), "kind": c.get("kind"),
            "status": "Disabled" if not c.get("enabled") else
            ("Running" if c.get("running", True) else "Not running"),
            "used_for": c.get("media_kinds") or None, "saves_to": c.get("saves_to")}.items()
            if v is not None} for c in await read("/download-clients")]  # fmt: skip
        out["media_servers"] = [{k: v for k, v in {
            "name": m.get("name"), "kind": m.get("kind"),
            "status": status(m.get("enabled"), m.get("last_error")),
            "last_error": m.get("last_error"), "last_refresh": m.get("last_refresh_at")}.items()
            if v is not None} for m in await read("/media-servers")]  # fmt: skip
        out["watchlist_accounts"] = [{k: v for k, v in {
            "account": a.get("username"), "status": "Watchlist problem" if a.get("last_error")
            else status(a.get("enabled")), "problem": a.get("last_error"),
            "last_read": a.get("last_sync_at"), "items": a.get("last_count")}.items()
            if v is not None} for a in await read("/watchlist/accounts")]  # fmt: skip
        plugins = []
        for p in await read("/plugins"):
            iso = p.get("isolation") or {}
            st = ("Paused" if p.get("paused_until") else "Running" if p.get("running")
                  else "Not running" if p.get("enabled") else "Off")  # fmt: skip
            plugins.append({k: v for k, v in {
                "name": p.get("name"), "status": st, "version": p.get("version"),
                "settings_needed": any(s.get("missing") for s in p.get("settings") or []) or None,
                "update_available": (p.get("update") or {}).get("version"),
                "problem": p.get("error") if p.get("enabled") and not p.get("running") else
                p.get("last_error"),
                "kept_apart": ("shut in by the system" if iso.get("confined") else
                               "its own process") if iso else None,
                "refused": iso.get("refused") or None}.items() if v is not None})  # fmt: skip
        out["plugins"] = plugins
        out["people"] = [{k: v for k, v in {
            "name": u.get("name") or u.get("username"),
            "role": ROLES.get(str(u.get("role")), u.get("role")),
            "invite_not_used": u.get("invite_pending") or None,
            "watchlist_problem": (u.get("watchlist") or {}).get("error"),
            "enabled": None if u.get("enabled", True) else False}.items() if v is not None}
            for u in await read("/users")]  # fmt: skip
        return {k: v for k, v in out.items() if v}

    @mcp.tool(annotations=CHANGE)
    async def set_looking(
        title_id: Annotated[str, Field(description="Its library id")],
        looking: Annotated[bool, Field(description="true: look for it; false: stop")],
    ) -> dict[str, Any]:
        """Stop looking for a movie (it stays in the library, nothing is deleted), or start
        again. A show: stop or start looking for all of its episodes (use `get_season` or
        `get_episode` for part of it). An artist: use `get_album`."""
        t = await fb.get(f"/titles/{title_id}")
        kind = t.get("kind")
        if kind == "movie":
            changed = 0
            for w in t.get("wanted") or []:
                if bool(w.get("monitored")) != looking:
                    await fb.call("PATCH", f"/wanted/{w['id']}", body={"monitored": looking})
                    changed += 1
            return {"title": t.get("name"), "looking": looking, "changed": changed}
        if kind == "series":
            await fb.call("PATCH", f"/titles/{title_id}",
                          body={"monitor_mode": "all" if looking else "none"})  # fmt: skip
            return {"title": t.get("name"), "looking": looking,
                    "note": "every episode" + ("" if looking else "; files here stay")}  # fmt: skip
        if kind == "music":
            raise ToolError("For an artist, use get_album for each album (or choose_album_songs)")
        await fb.call("PUT", f"/plugins/titles/{title_id}/monitored", body={"monitored": looking})
        return {"title": t.get("name"), "looking": looking}

    @mcp.tool(annotations=READ)
    async def better_copies() -> dict[str, Any]:
        """Better copies found and waiting for the person's yes (Look for upgrades is Ask
        first): which title, what's there now, what was found, its size and where from."""
        offers = await fb.get("/upgrades")
        return {"waiting": [
            {k: v for k, v in {
                "id": o.get("id"), "title": o.get("title_name"), "title_id": o.get("title_id"),
                "what": o.get("label"), "have_now": o.get("have"), "found": o.get("quality"),
                "release": o.get("release_title"), "size_gb": round(o["size"] / 1e9, 2)
                if o.get("size") else None, "from": o.get("indexer"),
                "found_at": o.get("found_at"), "downloading_now": o.get("busy") or None,
            }.items() if v is not None}
            for o in offers
        ] or "none"}  # fmt: skip

    @mcp.tool(annotations=CHANGE)
    async def answer_better_copies(
        ids: Annotated[list[str], Field(description="From `better_copies`")],
        take: Annotated[bool, Field(description="true: download them; false: no thanks")],
    ) -> Any:
        """Take (download) or turn down better copies waiting for a yes, after asking the
        person which."""
        return await fb.post("/upgrades/confirm" if take else "/upgrades/dismiss", {"ids": ids})

    @mcp.tool(annotations=CHANGE)
    async def download_again(
        download_id: Annotated[str, Field(description="From `downloads` (include_finished)")],
    ) -> Any:
        """Try a failed or stuck download again (the same release, from the start)."""
        return await fb.post(f"/downloads/{download_id}/download-again")

    @mcp.tool(annotations=DESTROY)
    async def cancel_download(
        download_id: Annotated[str, Field(description="From `downloads`")],
        what_will_happen: Said,
        user_agreed: Agreed,
        confirmation: Confirmation,
        never_that_release_again: Annotated[
            bool, Field(description="Also never take this release again (look for another)")
        ] = False,
    ) -> dict[str, Any]:
        """Cancel a download and delete what it downloaded so far. Its title stays wanted
        (Fetchbox may look for another release; `set_looking` stops that). Only after
        telling the person and their yes."""
        agreed(user_agreed, confirmation)
        how = {"delete_data": True, "blocklist": never_that_release_again}
        await fb.call("DELETE", f"/downloads/{download_id}", params=how)
        return {"cancelled": download_id, "blocked": never_that_release_again}

    @mcp.tool(annotations=DESTROY)
    async def remove_title(
        title_id: Annotated[str, Field(description="Its library id")],
        what_will_happen: Said,
        user_agreed: Agreed,
        confirmation: Confirmation,
        delete_files: Annotated[
            bool, Field(description="Also delete its files from disk (else they stay there)")
        ] = False,
    ) -> dict[str, Any]:
        """Remove a movie, show or artist from the library: Fetchbox stops looking for it.
        Its files stay on disk unless delete_files. Only after telling the person exactly
        that (and whether its files go) and their yes."""
        agreed(user_agreed, confirmation)
        t = await fb.get(f"/titles/{title_id}")
        await fb.call("DELETE", f"/titles/{title_id}", params={"delete_files": delete_files})
        return {"removed": t.get("name"), "files_deleted": delete_files}
