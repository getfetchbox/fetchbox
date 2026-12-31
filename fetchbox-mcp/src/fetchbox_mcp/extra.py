"""More tools: a copy's files, the drives' space, another copy and blocking a release, where
to watch, watchlists, friends' requests for music and plugins' kinds and their save links,
an album's songs, plugins' actions, notifications read, and ready-made prompts."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from fetchbox_mcp.more import clean, find_episode, size_words
from fetchbox_mcp.spec import body_has, openapi

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from fetchbox_mcp.server import Api

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)


def file_words(f: dict[str, Any], episode: str | None = None) -> dict[str, Any]:
    """One file of a title, as a person would describe their copy."""
    q = f.get("quality") or {}
    mi = f.get("mediainfo") or {}
    secs = mi.get("duration_seconds") or mi.get("length_s")
    return clean(
        {
            "file": str(f.get("relative_path") or "").rsplit("/", 1)[-1],
            "episode": episode,
            "size": size_words(f.get("size")),
            "quality": q.get("name"),
            "resolution": q.get("resolution") or (f"{mi['height']}p" if mi.get("height") else None),
            "source": q.get("source"),
            "video": mi.get("video_codec") or q.get("video_codec"),
            "hdr": mi.get("hdr") or q.get("hdr"),
            "audio": mi.get("audio_codecs") or q.get("audio_codecs"),
            "audio_channels": mi.get("audio_channels"),
            "audio_languages": mi.get("audio_languages"),
            "subtitles_inside": mi.get("subtitle_languages"),
            "subtitles_beside": [s.get("name") or s.get("path") for s in f.get("sidecars") or []],
            "minutes": round(secs / 60) if secs else None,
            "release_group": f.get("release_group"),
            "release": f.get("original_name"),
            "filed_as": f.get("link_mode"),
            "added": f.get("imported_at"),
        }
    )


def register(mcp: MCPServer, fb: Api) -> None:
    # ---- your copy, and the drives ----------------------------------------------------

    @mcp.tool(annotations=READ)
    async def files(
        title_id: Annotated[str, Field(description="Its library id")],
        season: Annotated[int | None, Field(description="A show: only this season")] = None,
    ) -> dict[str, Any]:
        """What you have of a title, file by file: size, quality, resolution, source, video
        codec, HDR, audio (codecs, channels, languages), subtitles (inside, and beside it),
        length and release group. "What quality is my Dune? Is it HDR? Atmos?\""""
        got = await fb.get(f"/titles/{title_id}/files")
        label: dict[str, str] = {}
        t = await fb.get(f"/titles/{title_id}")
        if t.get("kind") == "series" and got:
            for s in await fb.get(f"/titles/{title_id}/episodes"):
                for e in s.get("episodes", []):
                    w = (e.get("wanted") or {}).get("id")
                    if w:
                        label[w] = f"S{s['number']:02d}E{e['number']:02d}"
        rows = []
        for f in got:
            ep = next((label[w] for w in f.get("wanted_item_ids") or [] if w in label), None)
            if season is not None and not (ep and ep.startswith(f"S{season:02d}")):
                continue
            rows.append(file_words(f, ep))
        rows.sort(key=lambda r: r.get("episode") or "")
        total = sum(int(f.get("size") or 0) for f in got)
        return clean(
            {
                "title": t.get("name"),
                "files": rows[:150] or "none here yet",
                "total_size": size_words(total),
            }
        )

    @mcp.tool(annotations=READ)
    async def disk_space() -> dict[str, Any]:
        """How much room is left: each library folder (movies, TV, music, ...) with its drive's
        free and total space, and whether it's online or low on space."""
        dests = await fb.get("/destinations")
        try:
            mounts = await fb.get("/storage/mounts")
        except ToolError:
            mounts = []

        def drive(path: str) -> dict[str, Any] | None:
            hits = [m for m in mounts if path.startswith(str(m.get("path") or "\0"))]
            return max(hits, key=lambda m: len(str(m["path"])), default=None)

        out = []
        for d in dests:
            m = drive(str(d.get("path") or ""))
            # (Fetchbox's own measure of the folder's drive first: a mount list can miss it)
            free = d.get("free_bytes") if d.get("free_bytes") is not None else (m or {}).get("free")
            total = (
                d.get("total_bytes") if d.get("total_bytes") is not None else (m or {}).get("total")
            )
            out.append(
                clean(
                    {
                        "folder": d.get("name"),
                        "for": d.get("media_kind"),
                        "path": d.get("path"),
                        "status": d.get("status"),
                        "note": d.get("status_message"),
                        "free": size_words(free),
                        "total": size_words(total),
                        "free_percent": round(100 * free / total)
                        if free is not None and total
                        else None,
                        "network_share": (m or {}).get("network") or None,
                    }
                )
            )
        return {"folders": out or "no library folders set up"}

    # ---- another copy, blocking a release ---------------------------------------------

    @mcp.tool(annotations=WRITE)
    async def get_another_copy(
        title_id: Annotated[str, Field(description="A movie's or show's library id")],
        season: Annotated[int | None, Field(description="A show: this season")] = None,
        episode: Annotated[int | None, Field(description="A show: one episode of it")] = None,
        never_that_release_again: Annotated[
            bool, Field(description="Block the release the current file came from")
        ] = True,
    ) -> dict[str, Any]:
        """ "This copy is bad, get another": searches again for a movie, an episode or a whole
        season, and (by default) never takes the release the current file came from again.
        The file you have stays until the new copy replaces it."""
        body = {"blocklist": never_that_release_again, "delete_file": False}
        if season is not None and episode is None:
            r = await fb.post(f"/titles/{title_id}/seasons/{season}/redownload", body)
            return clean({"season": season, "episodes_again": r.get("episodes"), "searching": True})
        if episode is not None:
            if season is None:
                raise ToolError("Give the season too")
            w = (await find_episode(fb, title_id, season, episode)).get("wanted") or {}
        else:
            t = await fb.get(f"/titles/{title_id}")
            if t.get("kind") != "movie":
                raise ToolError("For a show, give a season (and an episode)")
            w = (t.get("wanted") or [{}])[0]
        if not w.get("id"):
            raise ToolError("Nothing of it to get again")
        await fb.post(f"/wanted/{w['id']}/redownload", body)
        return clean(
            {
                "searching": True,
                "blocked_the_old_release": never_that_release_again,
                "kept_your_file_until_replaced": True,
            }
        )

    @mcp.tool(annotations=WRITE)
    async def block_release(
        release_id: Annotated[str, Field(description="From `find_releases`")],
        title_id: Annotated[
            str | None, Field(description="Only for this title; empty: everywhere")
        ] = None,
        reason: Annotated[str | None, Field(description="Why, for your own record")] = None,
    ) -> dict[str, Any]:
        """Never take a release again (one from `find_releases`): for its title, or anywhere."""
        b = await fb.post(
            "/blocklist", clean({"release_id": release_id, "title_id": title_id, "reason": reason})
        )
        return {
            "blocked": clean({"name": (b or {}).get("release_title"), "id": (b or {}).get("id")})
        }

    @mcp.tool(annotations=READ)
    async def blocked_releases(
        title_id: Annotated[str | None, Field(description="Only this title's")] = None,
    ) -> dict[str, Any]:
        """The releases Fetchbox never takes again (blocked), newest first."""
        rows = await fb.get("/blocklist", title_id=title_id)
        return {
            "blocked": [
                clean(
                    {
                        "id": b.get("id"),
                        "name": b.get("release_title"),
                        "why": b.get("reason"),
                        "when": b.get("created_at"),
                        "title_id": b.get("title_id"),
                    }
                )
                for b in rows[:100]
            ]
            or "none"
        }

    @mcp.tool(annotations=WRITE)
    async def unblock_release(
        block_id: Annotated[str, Field(description="Its id, from `blocked_releases`")],
    ) -> dict[str, Any]:
        """Let Fetchbox take a blocked release again."""
        await fb.call("DELETE", f"/blocklist/{block_id}")
        return {"unblocked": block_id}

    # ---- where to watch ---------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def where_to_watch(
        title_id: Annotated[str, Field(description="Its library id")],
        season: Annotated[int | None, Field(description="A show: this season")] = None,
        episode: Annotated[int | None, Field(description="A show: this episode of it")] = None,
    ) -> dict[str, Any]:
        """A link that opens the title (or a season, or an episode) in your media server's
        app: Plex, Jellyfin or Emby."""
        t = await fb.get(f"/titles/{title_id}")
        q = {
            "kind": t.get("kind"),
            "name": t["name"],
            "year": t.get("year"),
            "tmdb_id": t.get("tmdb_id"),
            "imdb_id": t.get("imdb_id"),
            "tvdb_id": t.get("tvdb_id"),
            "mbid": t.get("mbid"),
        }
        link = await fb.get("/media-servers/link", **q)
        if not link:
            return {"found": f"{t['name']} isn't on your media server (yet)"}
        url = link.get("url")
        if season is not None and episode is not None:
            url = (link.get("episodes") or {}).get(f"{season}:{episode}") or None
            if not url:
                return {"found": f"S{season}E{episode} isn't on {link.get('app') or 'it'} (yet)"}
        elif season is not None:
            url = (link.get("seasons") or {}).get(str(season)) or None
            if not url:
                return {"found": f"Season {season} isn't on {link.get('app') or 'it'} (yet)"}
        return clean({"open": url, "in": link.get("app"), "server": link.get("server")})

    # ---- watchlists ---------------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def watchlist(
        state: Annotated[
            Literal["waiting", "all"],
            Field(description="waiting: for your approval (ask first); all: what became of each"),
        ] = "waiting",
    ) -> dict[str, Any]:
        """What's come in from Plex and Trakt watchlists and followed lists: waiting for your
        approval, or all (added, in the library, skipped), and the lists followed."""
        items = await fb.get("/watchlist/items", state=["waiting"] if state == "waiting" else None)
        lists = await fb.get("/watchlist/lists")
        return clean(
            {
                "items": [
                    clean(
                        {
                            "id": i.get("id"),
                            "name": i.get("name"),
                            "year": i.get("year"),
                            "kind": i.get("kind"),
                            "whose": i.get("account"),
                            "from": i.get("source"),
                            "state": i.get("state"),
                            "why": i.get("reason"),
                            "in_library": i.get("title_id"),
                        }
                    )
                    for i in items[:100]
                ]
                or "none",
                "lists_followed": [
                    clean(
                        {
                            "name": x.get("name"),
                            "url": x.get("url"),
                            "titles": x.get("last_count"),
                            "problem": x.get("last_error"),
                            "on": x.get("enabled"),
                        }
                    )
                    for x in lists
                ],
            }
        )

    @mcp.tool(annotations=WRITE)
    async def answer_watchlist(
        item_id: Annotated[str, Field(description="From `watchlist`")],
        add: Annotated[bool, Field(description="true: add it; false: skip it")] = True,
    ) -> dict[str, Any]:
        """Add (approve) or skip something waiting from a watchlist."""
        r = await fb.post(f"/watchlist/items/{item_id}/{'approve' if add else 'dismiss'}")
        return clean(
            {"item": item_id, "added" if add else "skipped": True, "state": (r or {}).get("state")}
        )

    @mcp.tool(annotations=WRITE)
    async def sync_watchlists() -> dict[str, Any]:
        """Read the watchlists and followed lists now (they're read every 10 minutes anyway)."""
        await fb.post("/watchlist/sync")
        return {"reading": True}

    @mcp.tool(annotations=WRITE)
    async def follow_list(
        url: Annotated[
            str, Field(description="A public Letterboxd list or watchlist, TMDB list or collection")
        ],
    ) -> dict[str, Any]:
        """Follow a public list: what's on it (and what's added to it later) comes in like a
        watchlist's (added, or waiting for approval with ask first)."""
        x = await fb.post("/watchlist/lists", {"url": url})
        return {"following": clean({"name": x.get("name"), "titles": x.get("last_count")})}

    # ---- friends and family: more to ask for, and saving -------------------------------

    @mcp.tool(annotations=WRITE)
    async def request_music(
        what: Annotated[Literal["album", "song"], Field(description="An album, or one song")],
        title: Annotated[str, Field(description="Its name")],
        artist: Annotated[str, Field(description="Whose it is")],
        note: Annotated[str | None, Field(description="A note for whoever approves it")] = None,
    ) -> dict[str, Any]:
        """Ask for one album or one song (for someone signed in who requests rather than
        adds; an artist: `request`)."""
        pick = await fb.get(f"/requests/music-{what}", title=title, artist=artist)
        options: dict[str, Any] = {"album_mbid": pick["album_mbid"]}
        if what == "song" and pick.get("recording"):
            options["song"] = {"recording": pick["recording"], "title": pick.get("title") or title}
        body = clean(
            {
                "kind": "music",
                "name": f"{pick.get('title') or title} · {pick.get('artist')}"
                if what == "song"
                else f"{pick.get('album') or title} · {pick.get('artist')}",
                "mbid": pick["artist_mbid"],
                "year": pick.get("year"),
                "note": note,
                "options": options,
            }
        )
        r = await fb.post("/requests", body)
        return {
            "requested": clean({"id": r.get("id"), "name": r.get("name"), "state": r.get("state")})
        }

    @mcp.tool(annotations=WRITE)
    async def request_other(
        kind_id: Annotated[str, Field(description="A plugin's kind (comics, books)")],
        ref: Annotated[str, Field(description="From `search_other`")],
        name: Annotated[str, Field(description="Its name")],
        note: Annotated[str | None, Field(description="A note for whoever approves it")] = None,
    ) -> dict[str, Any]:
        """Ask for something of a plugin's kind, a comic series or a book (someone who
        requests rather than adds)."""
        r = await fb.post(
            "/requests",
            clean({"kind": kind_id, "name": name, "note": note, "options": {"ref": ref}}),
        )
        return {
            "requested": clean({"id": r.get("id"), "name": r.get("name"), "state": r.get("state")})
        }

    @mcp.tool(annotations=READ)
    async def savable(
        title_id: Annotated[str, Field(description="Its library id (from `my_requests`)")],
    ) -> dict[str, Any]:
        """What of a title you can save to your own device (needs Can save files): each
        version of a movie, each episode, each album, and subtitles beside a video."""
        items = await fb.get("/requests/files", title_id=title_id)
        return {
            "files": [
                clean(
                    {
                        "id": i.get("id"),
                        "target": i.get("target"),
                        "what": i.get("label"),
                        "group": i.get("group"),
                        "size": size_words(i.get("size")),
                        "saved_before": i.get("saved_at"),
                        "subtitles": [
                            s.get("part") or s.get("label") for s in i.get("subtitles") or []
                        ],
                    }
                )
                for i in items
            ]
            or "nothing to save yet"
        }

    @mcp.tool(annotations=WRITE)
    async def save_link(
        title_id: Annotated[str, Field(description="Its library id")],
        file_id: Annotated[str, Field(description="Its id, from `savable`")],
        target: Annotated[str, Field(description="Its target, from `savable`")],
        subtitles: Annotated[
            str | None, Field(description="Instead: its subtitles, by their part from `savable`")
        ] = None,
    ) -> dict[str, Any]:
        """A link to save one file (or an album as one zip) to your device: yours alone, for
        a day. Give the link to the person; opening it saves the file."""
        r = await fb.post(
            "/requests/files/link",
            clean({"title_id": title_id, "id": file_id, "target": target, "part": subtitles}),
        )
        return clean(
            {
                "link": r.get("url"),
                "name": r.get("name"),
                "size": size_words(r.get("size")),
                "lasts": "a day",
            }
        )

    # ---- an album's songs ---------------------------------------------------------------

    @mcp.tool(annotations=WRITE)
    async def choose_album_songs(
        title_id: Annotated[str, Field(description="An artist's library id")],
        album: Annotated[str, Field(description="The album's name or album_id, from `albums`")],
        songs: Annotated[
            list[str],
            Field(description='Songs by name or track number ("3", "Airbag"); disc 2\'s as "2-3"'),
        ],
        how: Annotated[
            Literal["add", "only"],
            Field(
                description="add: these as well as those wanted already; only: just these "
                "(the others no longer looked for; files already here stay)"
            ),
        ] = "add",
        search_now: Annotated[bool, Field(description="Look for them straight away")] = True,
    ) -> dict[str, Any]:
        """Get some of an album's songs rather than all of it ("just tracks 3 and 7")."""
        albums = await fb.get(f"/titles/{title_id}/albums")
        want = album.casefold().strip()
        a = next((x for x in albums if x.get("id") == album), None) or next(
            (x for x in albums if str(x.get("name", "")).casefold() == want), None
        )
        if a is None:
            close = [x for x in albums if want in str(x.get("name", "")).casefold()]
            if len(close) != 1:
                raise ToolError(f"No album {album!r} by this artist")
            a = close[0]
        tracks = [
            {
                "recording": t.get("recording"),
                "title": t.get("name"),
                "number": t.get("number"),
                "disc": t.get("disc") or 1,
            }
            for t in a.get("tracks") or []
            if t.get("recording")
        ]
        if not tracks and a.get("mbid"):
            tracks = [
                {
                    "recording": t["recording"],
                    "title": t["title"],
                    "number": t["number"],
                    "disc": t.get("disc") or 1,
                }
                for t in await fb.get("/music/album-tracks", album_mbid=a["mbid"])
            ]
        if not tracks:
            raise ToolError("This album's songs aren't known yet: try again in a while")

        def pick(s: str) -> dict[str, Any]:
            s = s.strip()
            disc, _, num = (
                s.rpartition("-") if "-" in s and s.replace("-", "").isdigit() else ("1", "", s)
            )
            if num.isdigit():
                hit = next(
                    (t for t in tracks if t["number"] == int(num) and t["disc"] == int(disc or 1)),
                    None,
                )
            else:
                hit = next(
                    (t for t in tracks if str(t["title"]).casefold() == s.casefold()), None
                ) or next((t for t in tracks if s.casefold() in str(t["title"]).casefold()), None)
            if hit is None:
                raise ToolError(f"No song {s!r} on {a['name']}")
            return hit

        chosen = {t["recording"]: t for t in map(pick, songs)}
        if how == "add" and body_has(await openapi(fb), "AlbumSongsIn", "add"):
            # (a newer Fetchbox adds them to those wanted itself)
            body = {"songs": [{"recording": r, "title": t["title"]} for r, t in chosen.items()],
                    "search": search_now, "delete_files": False, "add": True}  # fmt: skip
            await fb.call("PUT", f"/titles/{title_id}/albums/{a['id']}/songs", body=body)
            after = await fb.get(f"/titles/{title_id}/albums")
            now: dict[str, Any] = next((x for x in after if x.get("id") == a["id"]), {})
            names = now.get("songs") or [t["title"] for t in tracks]
            return {"album": a.get("name"), "songs_wanted": names}
        if how == "add":
            already = {str(n).casefold() for n in a.get("songs") or []}
            whole = not a.get("songs") and (a.get("wanted") or {}).get("monitored")
            for t in tracks:
                if whole or str(t["title"]).casefold() in already:
                    chosen.setdefault(t["recording"], t)
        body = {
            "songs": [{"recording": r, "title": t["title"]} for r, t in chosen.items()],
            "search": search_now,
            "delete_files": False,
        }
        await fb.call("PUT", f"/titles/{title_id}/albums/{a['id']}/songs", body=body)
        return {"album": a.get("name"), "songs_wanted": [t["title"] for t in chosen.values()]}

    # ---- plugins' actions -------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def plugin_actions() -> dict[str, Any]:
        """What the plugins that are on can do, like Subtitles' "Find missing subtitles": each
        action, and what it runs on (a title, an item, or the whole library)."""
        out = []
        for p in await fb.get("/plugins"):
            if not p.get("enabled") or not p.get("running"):
                continue
            for a in p.get("actions") or []:
                out.append(
                    clean(
                        {
                            "plugin_id": p["id"],
                            "plugin": p.get("name"),
                            "addon": a.get("addon"),
                            "method": a.get("method"),
                            "does": a.get("label"),
                            "on": a.get("on"),
                            "kinds": a.get("kinds"),
                            "needs_a_file": a.get("needs_file") or None,
                        }
                    )
                )
        return {"actions": out or "none (no plugin with actions is on)"}

    @mcp.tool(annotations=WRITE)
    async def run_plugin_action(
        plugin_id: Annotated[str, Field(description="From `plugin_actions`")],
        addon: Annotated[str, Field(description="From `plugin_actions`")],
        method: Annotated[str, Field(description="From `plugin_actions`")],
        target_id: Annotated[
            str | None,
            Field(
                description="What it runs on: a title's library id (or an item's); empty for "
                "a library-wide one"
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Run one of a plugin's actions, e.g. find missing subtitles for a title or for the
        whole library. It runs in the background."""
        r = await fb.post(f"/plugins/{plugin_id}/actions/{addon}/{method}", {"item": target_id})
        return {"started": True, "job": (r or {}).get("job_id")}

    # ---- notifications ------------------------------------------------------------------

    @mcp.tool(annotations=WRITE)
    async def mark_notifications_read() -> dict[str, Any]:
        """Mark the bell's notifications read (after telling the person what they said)."""
        await fb.post("/notices/read")
        return {"marked_read": True}

    # ---- ready-made prompts ---------------------------------------------------------------

    @mcp.prompt(title="Weekly roundup")
    def weekly_roundup() -> str:
        """What arrived, what failed, what's coming, and anything stuck or waiting."""
        return (
            "Give me my Fetchbox weekly roundup: what arrived in the last 7 days (whats_new), "
            "anything that failed or is stuck (downloads), what's coming out in the next 7 "
            "days (calendar), and anything waiting for me (requests, watchlist). Short, in "
            "sections, newest first. Then mark the notifications read."
        )

    @mcp.prompt(title="What to watch tonight")
    def watch_tonight(mood: str = "") -> str:
        """Three picks for tonight, not ones I've seen."""
        how = f" in a {mood} mood" if mood else ""
        return (
            f"Suggest three things to watch tonight{how}. Prefer what's in my library already "
            "(library, recommend, browse), skip anything watched lately (recently_watched, "
            "watched), and say in a line why each fits. If I pick one that isn't here, offer "
            "to add it."
        )

    @mcp.prompt(title="Tidy-up check")
    def tidy_up() -> str:
        """What needs attention: stuck downloads, gaps, problems, space."""
        return (
            "Check my Fetchbox for what needs attention: Fetchbox's problems "
            "(fetchbox_status), stuck downloads (downloads), shows with missing episodes "
            "(library, episodes), titles found but not taken (title), and space left "
            "(disk_space). List what to do about each, most urgent first; don't change "
            "anything without asking."
        )
