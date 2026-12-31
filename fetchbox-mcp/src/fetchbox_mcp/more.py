"""The rest of the tools: details and people, episodes and seasons, what's new, a title's
sizes, quality, versions and keeping for good, choosing a release, plugins' kinds, and watching."""

from __future__ import annotations

import asyncio
import datetime as dt
from typing import TYPE_CHECKING, Annotated, Any, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from fetchbox_mcp.spec import has, openapi

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from fetchbox_mcp.server import Api

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
# (searches the indexers now: looks only, but reaches outside)
SEARCHES = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

Video = Literal["movie", "series"]
# a person's rows, in words
ROWS = {"library": "in the library", "acting": "acted in", "directing": "directed",
        "writing": "wrote", "creating": "created", "editing": "edited",
        "producing": "produced", "sound": "music"}  # fmt: skip


def clean(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def size_words(n: float | None) -> str | None:
    """Bytes as Fetchbox's pages say them (1 GB = 1,000,000,000 bytes): the same numbers."""
    if not n:
        return None
    units = ("B", "KB", "MB", "GB", "TB")
    i = 0
    while n >= 1000 and i < len(units) - 1:
        n /= 1000
        i += 1
    return f"{n:.0f} {units[i]}" if n >= 100 or i == 0 else f"{n:.1f} {units[i]}"


def item_words(w: dict[str, Any] | None, aired: str | None = None) -> str:
    """An episode's (or a movie's) status in Fetchbox's own words."""
    if not w:
        return "Not monitored"
    if w.get("state") == "acquired":
        return "Have it"
    if not w.get("monitored"):
        return "Not monitored"
    if aired and aired > dt.date.today().isoformat():
        return "Not out yet"
    return "Looking for it"


def told(x: dict[str, Any]) -> str | None:
    """Fetchbox's own words for an episode's or album's state (a newer Fetchbox says them)."""
    label = (x.get("state") or {}).get("label")
    return str(label).removeprefix("✓ ") if label else None


async def library_index(fb: Api, kind: str) -> dict[Any, str]:
    """The library's titles of a kind: TMDB id (movies, shows) or MusicBrainz id -> id."""
    out: dict[Any, str] = {}
    cursor = None
    for _ in range(40):
        try:
            page = await fb.get("/titles", **{"filter[kind]": kind, "limit": 500, "cursor": cursor})
        except ToolError:
            return out  # (may not read the library: a requester; results unmarked)
        for t in page["items"]:
            ext = t.get("mbid") if kind == "music" else t.get("tmdb_id")
            if ext is not None:
                out[ext] = t["id"]
        cursor = page.get("next_cursor")
        if not cursor:
            break
    return out


async def title_names(fb: Api) -> dict[str, str]:
    """Every title in the library: id -> "Name (year)"."""
    out: dict[str, str] = {}
    cursor = None
    for _ in range(40):
        page = await fb.get("/titles", limit=500, cursor=cursor)
        for t in page["items"]:
            out[t["id"]] = f"{t['name']} ({t['year']})" if t.get("year") else t["name"]
        cursor = page.get("next_cursor")
        if not cursor:
            break
    return out


async def find_episode(fb: Api, title_id: str, season: int, episode: int) -> dict[str, Any]:
    seasons = await fb.get(f"/titles/{title_id}/episodes")
    for s in seasons:
        if s.get("number") == season:
            for e in s.get("episodes", []):
                if e.get("number") == episode:
                    return dict(e)
    raise ToolError(f"No season {season} episode {episode} in this show")


def register(mcp: MCPServer, fb: Api) -> None:
    # ---- what it is, who's in it ------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def details(
        kind: Annotated[Video, Field(description="movie or series (a show)")] = "movie",
        tmdb_id: Annotated[int | None, Field(description="Its tmdb_id, from `search`")] = None,
        title_id: Annotated[str | None, Field(description="Or its library id")] = None,
    ) -> dict[str, Any]:
        """Everything about a movie or show, in the library or not: the full description,
        tagline, genres, runtime, rating, age rating, director or creators, writers, the
        cast and who they play, a show's seasons, its dates and its trailer."""
        if title_id:
            t = await fb.get(f"/titles/{title_id}")
            kind, tmdb_id = t.get("kind"), t.get("tmdb_id")
            if kind not in ("movie", "series") or not tmdb_id:
                raise ToolError("Details are for movies and shows: use `title` for this one")
        if not tmdb_id:
            raise ToolError("Give its tmdb_id (from `search`) or its library id")
        d = await fb.get(f"/discovery/{'movies' if kind == 'movie' else 'series'}/{tmdb_id}")
        cast = d.get("cast") or []
        actors = [c for c in cast if not c.get("job")][:12]
        crew: dict[str, list[str]] = {}  # director, creator, writer, composer, ...
        for c in cast:
            if c.get("job"):
                crew.setdefault(str(c["job"]), []).append(c["name"])
        mine = await library_index(fb, str(kind))
        return clean(
            {
                "tmdb_id": d.get("tmdb_id"),
                "kind": d.get("kind"),
                "name": d.get("name"),
                "original_name": d.get("original_name")
                if d.get("original_name") != d.get("name")
                else None,
                "year": d.get("year"),
                "tagline": d.get("tagline"),
                "overview": d.get("overview"),
                "genres": d.get("genres"),
                "runtime_minutes": d.get("runtime"),
                "rating": d.get("rating"),
                "votes": d.get("votes"),
                "age_rating": d.get("certification"),
                "status": d.get("status"),
                "crew": crew,
                "cast": [
                    f"{c['name']} as {c['character']}" if c.get("character") else c["name"]
                    for c in actors
                ],
                "seasons": [
                    clean(
                        {
                            "season": s.get("number"),
                            "episodes": s.get("episode_count"),
                            "first_aired": s.get("air_date"),
                        }
                    )
                    for s in d.get("seasons") or []
                ],
                "in_cinemas": d.get("theatrical_date"),
                "digital": d.get("digital_date"),
                "disc": d.get("physical_date"),
                "first_released": d.get("released"),
                "trailer": d.get("trailer_url"),
                "imdb_id": d.get("imdb_id"),
                "in_library": mine.get(d.get("tmdb_id")),
            }
        )

    @mcp.tool(annotations=READ)
    async def person(
        name: Annotated[
            str | None, Field(description="An actor's, director's or writer's name")
        ] = None,
        person_id: Annotated[
            int | None, Field(description="Or their id, from a first answer")
        ] = None,
    ) -> dict[str, Any]:
        """Someone from movies and TV: who they are, and their work (what's in the library
        first, then what they acted in, directed, wrote or created, newest first), each with
        the id to add it with."""
        others: list[dict[str, Any]] = []
        if not person_id:
            if not name:
                raise ToolError("Give a name")
            hits = await fb.get("/discovery/people", q=name)
            if not hits:
                return {
                    "found": f"no one called {name!r}",
                    "note": "Finding people needs Fetchbox's TMDB key (Settings > Posters & "
                    "info); without one, answer from what you know and `search` their titles",
                }
            exact = [h for h in hits if h["name"].casefold() == name.casefold()]
            pick = (exact or hits)[0]
            person_id = pick["tmdb_id"]
            others = [
                clean({"person_id": h["tmdb_id"], "name": h["name"],
                       "known_for": h.get("known_for"), "titles": h.get("known_titles")})
                for h in hits if h is not pick
            ][:5]  # fmt: skip
        p = await fb.get(f"/trending/explore/person/{person_id}")
        info = p.get("person") or {}
        rows = []
        for row in p.get("rows", []):
            items = [
                clean({"tmdb_id": i.get("tmdb_id"), "kind": i.get("kind"), "name": i.get("name"),
                       "year": i.get("year"), "part": i.get("part"),
                       "in_library": i.get("title_id")})
                for i in row.get("items", [])[:20]
            ]  # fmt: skip
            if items:
                key = str(row.get("key") or "").removeprefix("person_")
                rows.append({"row": ROWS.get(key, key.replace("_", " ")), "titles": items})
        return clean(
            {
                "person_id": info.get("tmdb_id") or person_id,
                "name": info.get("name"),
                "known_for": info.get("known_for"),
                "born": info.get("birthday"),
                "died": info.get("deathday"),
                "from": info.get("place_of_birth"),
                "biography": (info.get("biography") or "")[:900],
                "work": rows,
                "others_with_that_name": others,
            }
        )

    # ---- episodes and seasons ---------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def episodes(
        title_id: Annotated[str, Field(description="A show's library id")],
        season: Annotated[
            int | None, Field(description="One season; empty: a summary of all")
        ] = None,
    ) -> dict[str, Any]:
        """A show's seasons and episodes: which are here, being looked for, not out yet or
        not wanted. Without a season: each season's counts and its missing episodes."""
        seasons = await fb.get(f"/titles/{title_id}/episodes")
        out = []
        for s in seasons:
            if season is not None and s.get("number") != season:
                continue
            eps = [(e, told(e) or item_words(e.get("wanted"), e.get("air_date")))
                   for e in s.get("episodes", [])]  # fmt: skip
            row: dict[str, Any] = {
                "season": s.get("number"),
                "getting_it": s.get("monitored"),
                "episodes": len(eps),
                "here": sum(1 for _, w in eps if w == "Have it"),
                "missing": [e["number"] for e, w in eps if w == "Looking for it"],
                "not_out_yet": [e["number"] for e, w in eps if w == "Not out yet"],
                "not_wanted": [e["number"] for e, w in eps if w == "Not monitored"],
                "downloading": [e["number"] for e, w in eps if w == "Downloading"],
                "still_to_get": [e["number"] for e, w in eps if w == "Still to get"],
            }
            if season is not None:
                row["list"] = [
                    clean({"episode": e.get("number"), "name": e.get("name"),
                           "aired": e.get("air_date"), "status": w,
                           "about": (e.get("overview") or "")[:200]})
                    for e, w in eps
                ]  # fmt: skip
            out.append(clean(row) | {"getting_it": s.get("monitored")})
        if season is not None and not out:
            raise ToolError(f"This show has no season {season}")
        return {"seasons": out}

    @mcp.tool(annotations=WRITE)
    async def get_season(
        title_id: Annotated[str, Field(description="A show's library id")],
        season: Annotated[int, Field(description="The season's number (0: specials)")],
        get: Annotated[bool, Field(description="true: get it; false: stop looking for it")] = True,
        search_now: Annotated[bool, Field(description="Look for it straight away")] = True,
    ) -> dict[str, Any]:
        """Get a whole season of a show (its episodes are looked for and downloaded), or
        stop looking for one. Files already here stay."""
        t = await fb.call("PATCH", f"/titles/{title_id}/seasons/{season}", body={"monitored": get})
        searching = False
        if get and search_now:
            await fb.post(f"/titles/{title_id}/seasons/{season}/search")
            searching = True
        return clean({"show": t.get("name"), "season": season, "getting_it": get,
                      "searching": searching or None})  # fmt: skip

    @mcp.tool(annotations=WRITE)
    async def get_episode(
        title_id: Annotated[str, Field(description="A show's library id")],
        season: Annotated[int, Field(description="Its season")],
        episode: Annotated[int, Field(description="Its number in the season")],
        get: Annotated[bool, Field(description="true: get it; false: stop looking for it")] = True,
        search_now: Annotated[bool, Field(description="Look for it straight away")] = True,
    ) -> dict[str, Any]:
        """Get one episode, or stop looking for it. A file already here stays."""
        e = await find_episode(fb, title_id, season, episode)
        w = e.get("wanted") or {}
        if not w.get("id"):
            raise ToolError("This episode can't be chosen")
        await fb.call("PATCH", f"/wanted/{w['id']}", body={"monitored": get})
        searching = False
        if get and search_now and w.get("state") != "acquired":
            await fb.post(f"/wanted/{w['id']}/search")
            searching = True
        return clean({"episode": f"S{season}E{episode}", "name": e.get("name"),
                      "getting_it": get, "searching": searching or None})  # fmt: skip

    # ---- an artist's albums -----------------------------------------------------------

    def album_row(a: dict[str, Any], *, songs: bool = False) -> dict[str, Any]:
        tracks = a.get("tracks") or []
        here = sum(1 for t in tracks if t.get("here"))
        chosen = a.get("songs")  # (only some of its songs wanted: their names)
        words: list[str] = []
        for w in [str(a.get("kind") or ""), *(a.get("secondary_types") or [])]:
            if w and w.casefold() not in (x.casefold() for x in words):
                words.append(w.casefold())
        kind = " ".join(words)
        row = clean(
            {
                "album_id": a.get("id"),
                "name": a.get("name"),
                "type": kind or None,
                "year": int(a["release_date"][:4]) if a.get("release_date") else None,
                "status": told(a) or item_words(a.get("wanted"), a.get("release_date")),
                "songs_here": f"{here} of {len(tracks)}" if tracks else None,
                "only_these_songs": chosen,
            }
        )
        if songs and not tracks:
            row["songs"] = "not known yet (Fetchbox reads them from MusicBrainz in a while)"
        elif songs:
            row["songs"] = [
                clean({"number": t.get("number"),
                       "disc": t.get("disc") if t.get("disc", 1) > 1 else None,
                       "name": t.get("name"), "here": t.get("here")})
                for t in tracks
            ]  # fmt: skip
        return row

    def shelved(albums: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """As the artist's page has them: albums, EPs, singles, then live, compilations and
        the rest; newest first in each, undated last."""
        order = {"album": 0, "ep": 1, "single": 2}

        def group(a: dict[str, Any]) -> tuple[int, bool]:
            kind = str(a.get("kind") or "")
            extra = bool(a.get("secondary_types")) or kind not in order
            return (3 if extra else order[kind], not a.get("release_date"))

        newest = sorted(albums, key=lambda a: str(a.get("release_date") or ""), reverse=True)
        return sorted(newest, key=group)  # (stable: newest first within each)

    async def find_album(title_id: str, album: str) -> dict[str, Any]:
        albums = await fb.get(f"/titles/{title_id}/albums")
        want = album.casefold().strip()
        hit = next((a for a in albums if a.get("id") == album), None) or next(
            (a for a in albums if str(a.get("name", "")).casefold() == want), None
        )
        if hit is None:
            close = [a for a in albums if want in str(a.get("name", "")).casefold()]
            if len(close) == 1:
                hit = close[0]
            else:
                pool = close or albums
                studio = [
                    a for a in pool if a.get("kind") == "album" and not a.get("secondary_types")
                ]
                rest = [a for a in pool if a not in studio]
                names = ", ".join(a["name"] for a in (studio + rest)[:20])  # (studio albums first)
                raise ToolError(f"No album {album!r} by this artist. Theirs: {names}")
        return dict(hit)

    @mcp.tool(annotations=READ)
    async def albums(
        title_id: Annotated[str, Field(description="An artist's library id")],
        album: Annotated[
            str | None,
            Field(description="One album's name (or album_id): its songs, each here or not"),
        ] = None,
        only: Annotated[
            Literal["all", "here", "missing", "wanted"],
            Field(
                description="here: those with files; missing: looked for, not here yet; "
                "wanted: here or looked for"
            ),
        ] = "all",
    ) -> dict[str, Any]:
        """An artist's albums (newest first): each one's type, year and status in Fetchbox's
        words (Have it, Looking for it, Not out yet, Not monitored), how many of its songs
        are here, and which songs when only some are wanted. With an album: its songs."""
        if album:
            return album_row(await find_album(title_id, album), songs=True)
        rows = [album_row(a) for a in shelved(await fb.get(f"/titles/{title_id}/albums"))]

        def kept(r: dict[str, Any]) -> bool:
            status = str(r["status"])
            if only == "here":
                return status == "Have it" or not str(r.get("songs_here", "0")).startswith("0 ")
            if only == "missing":
                return status == "Looking for it"
            if only == "wanted":
                return status in ("Have it", "Looking for it", "Not out yet")
            return True

        rows = [r for r in rows if kept(r)]
        return {"albums": rows[:200] or "none", "count": len(rows)}

    @mcp.tool(annotations=WRITE)
    async def get_album(
        title_id: Annotated[str, Field(description="An artist's library id")],
        album: Annotated[str, Field(description="The album's name (or album_id), from `albums`")],
        get: Annotated[bool, Field(description="true: get it; false: stop looking for it")] = True,
        search_now: Annotated[bool, Field(description="Look for it straight away")] = True,
    ) -> dict[str, Any]:
        """Get one of an artist's albums (all of it), or stop looking for it. Files already
        here stay."""
        a = await find_album(title_id, album)
        w = a.get("wanted") or {}
        if not w.get("id"):
            raise ToolError("This album can't be chosen")
        await fb.call("PATCH", f"/wanted/{w['id']}", body={"monitored": get})
        searching = False
        if get and search_now and w.get("state") != "acquired":
            await fb.post(f"/wanted/{w['id']}/search")
            searching = True
        return clean({"album": a.get("name"), "getting_it": get, "searching": searching or None})

    # ---- across the library -----------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def people_in_library(
        job: Annotated[
            Literal["acting", "directing", "writing", "any"],
            Field(description="Actors, directors (and shows' creators), writers, or anyone"),
        ] = "acting",
        kind: Annotated[
            Literal["movie", "series", "both"], Field(description="Whose cast: movies, shows")
        ] = "movie",
        top: Annotated[int, Field(ge=1, le=50, description="How many people")] = 15,
        missing_for_top: Annotated[
            int,
            Field(
                ge=0,
                le=5,
                description="For the first this many: their work not in the library (slower)",
            ),
        ] = 0,
        max_titles: Annotated[
            int, Field(ge=10, le=500, description="Titles read, newest added first")
        ] = 200,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """The people who turn up most across the library (in its movies' or shows' casts
        and crews), each with the titles they're in; and, for the first few, what else of
        theirs there is that the library hasn't (to add). Reads each title's credits, so a
        big library takes a while; Fetchbox keeps them, so asking again is quick."""
        doc = await openapi(fb)
        if has(doc, "GET", "/titles/people"):  # (a newer Fetchbox works it out itself)
            got = await fb.get("/titles/people", job=job, kind=kind, top=top,
                               max_titles=max_titles, missing_for_top=missing_for_top)  # fmt: skip
            people = [
                clean({"name": p["name"], "person_id": p.get("person_id"), "in": p["count"],
                       "titles": p.get("titles"),
                       "missing": [clean(m) for m in p["missing"]] if p.get("missing") is not None
                       else None})
                for p in got.get("people", [])
            ]  # fmt: skip
            for p in people[:missing_for_top]:
                p.setdefault("missing", "nothing: the library has it all")
            return {"read": f"{got.get('read')} of {got.get('of')} titles", "people": people}
        kinds = ["movie", "series"] if kind == "both" else [kind]
        titles: list[dict[str, Any]] = []
        for k in kinds:
            cursor = None
            for _ in range(40):
                q = {"filter[kind]": k, "limit": 500, "cursor": cursor, "sort": "-added_at"}
                page = await fb.get("/titles", **q)
                titles += [t for t in page["items"] if t.get("tmdb_id")]
                cursor = page.get("next_cursor")
                if not cursor:
                    break
        total = len(titles)
        titles = sorted(titles, key=lambda t: str(t.get("added_at") or ""), reverse=True)
        titles = titles[:max_titles]
        gate = asyncio.Semaphore(6)

        done = 0

        async def credits(t: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            nonlocal done
            try:
                return await read(t)
            finally:
                done += 1
                if ctx is not None and (done % 10 == 0 or done == len(titles)):
                    await ctx.report_progress(done, len(titles), f"Read {done} of {len(titles)}")

        async def read(t: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            async with gate:
                path = f"/discovery/{'movies' if t['kind'] == 'movie' else 'series'}/{t['tmdb_id']}"
                try:
                    return t, list((await fb.get(path)).get("cast") or [])
                except ToolError:
                    return t, []

        def fits(c: dict[str, Any]) -> bool:
            j = str(c.get("job") or "")
            if job == "acting":
                return not j
            if job == "directing":
                return j in ("director", "creator")
            if job == "writing":
                return j in ("writer", "screenplay", "novel", "story", "creator")
            return True

        found: dict[Any, dict[str, Any]] = {}
        for t, cast in await asyncio.gather(*(credits(t) for t in titles)):
            name = f"{t['name']} ({t['year']})" if t.get("year") else t["name"]
            for c in cast:
                if not fits(c):
                    continue
                key = c.get("tmdb_id") or c["name"].casefold()
                p = found.setdefault(key, {"name": c["name"], "person_id": c.get("tmdb_id"),
                                           "titles": []})  # fmt: skip
                if name not in p["titles"]:
                    p["titles"].append(name)
        people = sorted(found.values(), key=lambda p: (-len(p["titles"]), p["name"]))[:top]
        out = [
            clean({"name": p["name"], "person_id": p["person_id"], "in": len(p["titles"]),
                   "titles": p["titles"][:10]})
            for p in people
        ]  # fmt: skip
        for row, p in zip(out[:missing_for_top], people[:missing_for_top], strict=False):
            if not p["person_id"]:
                row["missing"] = "unknown (needs Fetchbox's TMDB key)"
                continue
            page = await fb.get(f"/trending/explore/person/{p['person_id']}")
            seen: set[int] = set()
            missing = []
            for r in page.get("rows", []):
                if str(r.get("key") or "").endswith("library"):
                    continue
                for i in r.get("items", []):
                    if i.get("title_id") or i.get("tmdb_id") in seen:
                        continue
                    seen.add(i.get("tmdb_id"))
                    missing.append(clean({"tmdb_id": i.get("tmdb_id"), "kind": i.get("kind"),
                                          "name": i.get("name"), "year": i.get("year"),
                                          "part": i.get("part")}))  # fmt: skip
            row["missing"] = missing[:25] or "nothing: the library has it all"
        return {"read": f"{len(titles)} of {total} titles", "people": out}

    @mcp.tool(annotations=READ)
    async def listened_lately(
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
    ) -> dict[str, Any]:
        """The artists played lately on the media server (by anyone there), latest first,
        each saying if they're in the library: to suggest albums of theirs not yet here, or
        artists like them."""
        got = await fb.get("/media-servers/recently-watched", kind="music", limit=limit)
        mine: dict[str, str] = {}
        if got:
            cursor = None
            for _ in range(40):
                try:
                    page = await fb.get("/titles", **{"filter[kind]": "music", "limit": 500,
                                                      "cursor": cursor})  # fmt: skip
                except ToolError:
                    break
                mine |= {str(t["name"]).casefold(): t["id"] for t in page["items"]}
                cursor = page.get("next_cursor")
                if not cursor:
                    break
        return {
            "artists": [
                clean({"name": w.get("name"), "when": w.get("when"),
                       "in_library": mine.get(str(w.get("name")).casefold())})
                for w in got
            ] or "nothing (or no media server connected)"
        }  # fmt: skip

    @mcp.tool(annotations=READ)
    async def artist_connections(
        mbid: Annotated[str | None, Field(description="The artist's mbid (from `search`)")] = None,
        title_id: Annotated[str | None, Field(description="Or their library id")] = None,
    ) -> dict[str, Any]:
        """Who an artist is linked to: a band's members (still in it, then those who left,
        with their years) or the bands a solo artist is in, and who they've made music
        with (features, duets: most often first). Each with their mbid, and in the library
        or not. And whether they have movies and shows too (`person` then has them)."""
        if title_id:
            t = await fb.get(f"/titles/{title_id}")
            mbid = t.get("mbid")
        if not mbid:
            raise ToolError("Give the artist's mbid (from `search`) or their library id")
        members = await fb.get("/music/members", artist=mbid)
        try:
            worked = await fb.get(f"/trending/explore/artist/{mbid}/worked-with")
        except ToolError:
            worked = {}
        try:
            screen = await fb.get(f"/trending/explore/artist/{mbid}/person")
        except ToolError:
            screen = {}
        kind = members.get("kind") or ""
        people = [
            clean({"name": p.get("name"), "mbid": p.get("mbid"), "from": p.get("begin_year"),
                   "until": p.get("end_year"), "still_in_it": p.get("current"),
                   "in_library": p.get("in_library")})
            for p in members.get("people", []) if not p.get("self")
        ]  # fmt: skip
        return clean(
            {
                "members" if kind == "members" else "in_bands": people,
                "worked_with": [
                    clean({"name": p.get("name"), "mbid": p.get("mbid"),
                           "releases_together": p.get("releases"),
                           "in_library": p.get("in_library")})
                    for p in (worked.get("people") or [])[:20]
                ],
                "on_screen_too": (
                    {"person_id": screen["tmdb_id"]} if screen.get("tmdb_id") else None
                ),
            }
        ) or {"found": "no one linked (or MusicBrainz isn't answering)"}  # fmt: skip

    # ---- what's new -------------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def whats_new(
        days: Annotated[int, Field(ge=1, le=60, description="How far back")] = 7,
        mark_read: Annotated[bool, Field(description="Then mark the notifications read")] = False,
    ) -> dict[str, Any]:
        """What arrived lately (downloaded and filed), what was upgraded, what failed, and
        the unread notifications ("Dune is ready", "Couldn't find X")."""
        since = (dt.datetime.now(dt.UTC) - dt.timedelta(days=days)).isoformat()
        names = await title_names(fb)
        out: dict[str, list[dict[str, Any]]] = {"arrived": [], "upgraded": [], "failed": []}
        for kind, key in (("imported", "arrived"), ("upgraded", "upgraded"), ("failed", "failed")):
            cursor = None
            for _ in range(5):
                page = await fb.get("/history", type=kind, limit=200, cursor=cursor)
                for h in page.get("items", []):
                    if h.get("created_at", "") < since:
                        cursor = None
                        break
                    data = h.get("data") or {}
                    out[key].append(
                        clean(
                            {
                                "when": h.get("created_at"),
                                "title": names.get(h.get("title_id") or "", None),
                                "file": str(data.get("path") or "").rsplit("/", 1)[-1] or None,
                                "quality": data.get("quality"),
                                "why": data.get("reason") or data.get("error"),
                            }
                        )
                    )
                else:
                    cursor = page.get("next_cursor")
                if not cursor:
                    break
        result: dict[str, Any] = {k: v[:50] for k, v in out.items() if v}
        try:
            notices = await fb.get("/notices")
            unread = [n for n in notices.get("items", []) if not n.get("read")]
            result["unread_notifications"] = notices.get("unread", len(unread))
            if unread:
                result["notifications"] = [
                    clean({"when": n.get("created_at"), "what": n.get("text")}) for n in unread[:20]
                ]
                if mark_read:
                    await fb.post("/notices/read")
                    result["marked_read"] = True
        except ToolError:
            pass  # (an API key has no bell of its own)
        return result or {"new": f"nothing in the last {days} days"}

    # ---- a title's sizes, quality, versions, keeping ----------------------------------

    @mcp.tool(annotations=WRITE)
    async def allow_bigger_files(
        title_id: Annotated[str, Field(description="Its library id")],
        size: Annotated[
            Literal["needed", "any", "default"] | float,
            Field(
                description="needed: just big enough for what the last search found (its "
                "'found but not taken'); any: any size; default: back to the usual sizes; "
                "or a number: this many times the usual sizes (1.5)"
            ),
        ] = "needed",
        search_now: Annotated[bool, Field(description="Search again straight away")] = True,
    ) -> dict[str, Any]:
        """Let a title take bigger (or any size of) files: what fixes "found but not taken"
        when the releases found were too large. The same as the title page's button."""
        body: dict[str, Any]
        if size == "any":
            body = {"any_size": True, "size_allowance": None}
        elif size == "default":
            body = {"any_size": False, "size_allowance": None}
        elif size == "needed":
            t = await fb.get(f"/titles/{title_id}")
            need = (t.get("refused") or {}).get("allowance_needed")
            if not need:
                raise ToolError("Its last search didn't turn down anything for being too large")
            body = {"any_size": False, "size_allowance": need}
        else:
            body = {"any_size": False, "size_allowance": float(size)}
        t = await fb.call("PATCH", f"/titles/{title_id}", body=body)
        if search_now and size != "default":
            await fb.post(f"/titles/{title_id}/search")
        return clean({"title": t.get("name"), "any_size": t.get("any_size"),
                      "times_the_usual_size": t.get("size_allowance"),
                      "searching": (search_now and size != "default") or None})  # fmt: skip

    @mcp.tool(annotations=WRITE)
    async def set_quality(
        title_id: Annotated[str, Field(description="Its library id")],
        quality_profile_id: Annotated[str, Field(description="From `quality_profiles`")],
        search_now: Annotated[bool, Field(description="Look for it in the new quality now")] = True,
    ) -> dict[str, Any]:
        """Change the quality a title is kept in (e.g. 1080p to 2160p). A better copy then
        replaces the one here when found."""
        t = await fb.call("PATCH", f"/titles/{title_id}", body={"profile_id": quality_profile_id})
        if search_now:
            await fb.post(f"/titles/{title_id}/search")
        return {"title": t.get("name"), "quality_profile_id": t.get("profile_id")}

    @mcp.tool(annotations=WRITE)
    async def add_version(
        title_id: Annotated[str, Field(description="Its library id")],
        quality_profile_id: Annotated[str, Field(description="The extra copy's quality")],
        season: Annotated[int | None, Field(description="A show: just this season")] = None,
        search_now: Annotated[bool, Field(description="Look for it straight away")] = True,
    ) -> dict[str, Any]:
        """Keep a second copy in another quality as well (a 2160p copy beside the 1080p
        one), for a whole title or one season."""
        body = clean({"profile_id": quality_profile_id, "season": season})
        body["search"] = search_now
        r = await fb.post(f"/titles/{title_id}/versions", body)
        v = r.get("version") or {}
        return clean({"version": v.get("name") or v.get("profile_name"), "items": r.get("added"),
                      "searching": search_now or None})  # fmt: skip

    @mcp.tool(annotations=WRITE)
    async def keep_forever(
        title_id: Annotated[str, Field(description="Its library id")],
    ) -> dict[str, Any]:
        """Keep a title for good: it stops leaving (no longer deleted once watched or after
        some days). Setting a title to leave is done in Fetchbox itself, never here."""
        k = await fb.call("PUT", f"/titles/{title_id}/keep", body={"mode": "forever"})
        return {"keep": k.get("mode")}

    @mcp.tool(annotations=READ)
    async def leaving_soon() -> dict[str, Any]:
        """What's on its way to being deleted (kept until watched, or for some days), and
        when: the Library's Leaving soon."""
        rows = await fb.get("/keep/leaving")
        names = await title_names(fb) if rows else {}
        return {
            "leaving": [
                {"title": names.get(r["title_id"], r["title_id"]), "title_id": r["title_id"],
                 "on": r.get("expires_at")}
                for r in sorted(rows, key=lambda r: r.get("expires_at") or "")
            ] or "nothing"
        }  # fmt: skip

    # ---- choosing a release by hand ---------------------------------------------------

    @mcp.tool(annotations=SEARCHES)
    async def find_releases(
        title_id: Annotated[str, Field(description="A movie's or show's library id")],
        season: Annotated[int | None, Field(description="A show: the season (packs too)")] = None,
        episode: Annotated[
            int | None, Field(description="A show: one episode of the season")
        ] = None,
    ) -> dict[str, Any]:
        """Search the indexers now and list what's out there for a movie, an episode or a
        season, best first: quality, size, seeders, and whether Fetchbox would take it (or
        why not). `grab_release` downloads one."""
        params: dict[str, Any] = {}
        if episode is not None:
            if season is None:
                raise ToolError("Give the season too")
            e = await find_episode(fb, title_id, season, episode)
            params["wanted_item_id"] = (e.get("wanted") or {}).get("id")
        elif season is not None:
            params |= {"title_id": title_id, "season": season}
        else:
            t = await fb.get(f"/titles/{title_id}")
            if t.get("kind") != "movie":
                raise ToolError("For a show, give a season (and an episode)")
            w = (t.get("wanted") or [None])[0]
            if not w:
                raise ToolError("Nothing of it to look for")
            params["wanted_item_id"] = w["id"]
        r = await fb.get("/releases", **params)
        out = []
        for rel in r.get("releases", [])[:15]:
            c = rel.get("candidate") or {}
            out.append(
                clean(
                    {
                        "release_id": rel.get("release_id"),
                        "name": c.get("title"),
                        "quality": rel.get("quality"),
                        "size": size_words(c.get("size")),
                        "seeders": c.get("seeders"),
                        "indexer": c.get("source_name"),
                        "usenet": c.get("protocol") == "usenet" or None,
                        "season_pack": rel.get("season_pack") or None,
                        "fetchbox_would_take_it": rel.get("accepted"),
                        "why_not": [x.get("message") for x in rel.get("rejections") or []],
                    }
                )
            )
        return clean(
            {
                "releases": out or "none found",
                "indexers_searched": r.get("indexers_searched"),
                "indexers_that_failed": [
                    f.get("indexer_name") or f.get("error") for f in r.get("failures") or []
                ],
            }
        )

    @mcp.tool(annotations=WRITE)
    async def grab_release(
        release_id: Annotated[str, Field(description="From `find_releases` (a recent search)")],
        even_if_turned_down: Annotated[
            bool, Field(description="Take it though Fetchbox wouldn't (its why_not)")
        ] = False,
    ) -> dict[str, Any]:
        """Download one release from `find_releases`. Ask the user before taking one
        Fetchbox turned down."""
        g = await fb.post(
            "/grabs", {"release_id": release_id, "allow_rejected": even_if_turned_down}
        )
        return {"grabbed": clean({"name": g.get("release_title"), "when": g.get("created_at")})}

    # ---- plugins' kinds (comics, books, ...) -------------------------------------------

    @mcp.tool(annotations=READ)
    async def other_kinds() -> dict[str, Any]:
        """The other kinds of media this Fetchbox collects, from its plugins (comics, books,
        ...): each one's id for `search_other` and `add_other`."""
        kinds = await fb.get("/plugins/kinds")
        return {
            "kinds": [
                clean({"kind_id": k["id"], "name": k.get("plural") or k.get("name"),
                       "qualities": k.get("qualities")})
                for k in kinds
            ] or "none (no plugin adds one)"
        }  # fmt: skip

    @mcp.tool(annotations=READ)
    async def search_other(
        kind_id: Annotated[str, Field(description="From `other_kinds`")],
        query: Annotated[str, Field(description="A name")],
    ) -> dict[str, Any]:
        """Search one of the plugins' kinds (comics, books, ...): each result with its ref to
        add it with, and whether it's in the library."""
        try:
            hits = await fb.get(f"/plugins/kinds/{kind_id}/search", q=query)
        except ToolError:  # (someone who requests: Discover's search)
            hits = await fb.get("/requests/plugin-search", kind=kind_id, q=query)
        return {
            "found": [
                clean({"ref": h.get("ref"), "name": h.get("name"), "year": h.get("year"),
                       "by": h.get("byline"), "facts": h.get("facts"),
                       "overview": (h.get("overview") or "")[:200],
                       "in_library": h.get("title_id")})
                for h in hits[:15]
            ] or "nothing"
        }  # fmt: skip

    @mcp.tool(annotations=WRITE)
    async def add_other(
        kind_id: Annotated[str, Field(description="From `other_kinds`")],
        ref: Annotated[str, Field(description="From `search_other`")],
        name: Annotated[str | None, Field(description="Its name, for Fetchbox's messages")] = None,
        get: Annotated[
            Literal["all", "future", "none"],
            Field(description="all of it; future: what comes out from now on; none"),
        ] = "all",
    ) -> dict[str, Any]:
        """Add something of a plugin's kind (a comic series, a book) to the library."""
        r = await fb.post(
            f"/plugins/kinds/{kind_id}/titles", {"ref": ref, "monitor": get}, name=name
        )
        return {"added": clean({"id": r.get("id"), "name": name})}

    # ---- watching ---------------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def watched(
        title_id: Annotated[str | None, Field(description="Its library id")] = None,
        kind: Annotated[Video, Field(description="Or: movie or series")] = "movie",
        tmdb_id: Annotated[int | None, Field(description="And its tmdb_id")] = None,
        whose: Annotated[
            Literal["anyone", "me"],
            Field(
                description="me: only the signed-in person's own watching (their linked "
                "media server account); anyone: anyone on the server"
            ),
        ] = "anyone",
    ) -> dict[str, Any]:
        """ "Haven't I seen this?": whether a movie or show was watched on the media server
        (Plex, Jellyfin or Emby), and when; a show's episodes watched. By anyone there, or
        (signed in as yourself, with your media server account linked) by you."""
        if title_id:
            t = await fb.get(f"/titles/{title_id}")
            kind = t.get("kind")
            if kind not in ("movie", "series"):
                raise ToolError("Watching is known for movies and shows")
        elif tmdb_id:
            t = await fb.get(f"/discovery/{'movies' if kind == 'movie' else 'series'}/{tmdb_id}")
        else:
            raise ToolError("Give its library id, or its kind and tmdb_id")
        q = {"kind": kind, "name": t["name"], "year": t.get("year"), "tmdb_id": t.get("tmdb_id"),
             "imdb_id": t.get("imdb_id"), "tvdb_id": t.get("tvdb_id")}  # fmt: skip
        w = await fb.get("/media-servers/watched", **q, mine=True if whose == "me" else None)
        eps = w.get("episodes") or {}
        last = max(eps.items(), key=lambda kv: kv[1])[0] if eps else None
        seen = bool(w.get("watched_at") or eps)
        return clean(
            {
                "name": t["name"],
                "watched": seen,
                "last_watched": w.get("watched_at"),
                "episodes_watched": len(eps) or None,
                "latest_episode_watched": f"S{last.replace(':', 'E')}" if last else None,
                "by": "you" if w.get("whose") == "you" else "anyone on the server",
            }
        ) | {"watched": seen}

    @mcp.tool(annotations=READ)
    async def recently_watched(
        kind: Annotated[Video, Field(description="Movies or shows")] = "movie",
        limit: Annotated[int, Field(ge=1, le=50)] = 15,
    ) -> dict[str, Any]:
        """What was watched lately on the media server, by anyone there, latest first: to
        suggest what's next, and not what was just seen."""
        got = await fb.get("/media-servers/recently-watched", kind=kind, limit=limit)
        mine = await library_index(fb, kind) if got else {}
        return {
            "watched": [
                clean({"name": w.get("name"), "when": w.get("when"), "tmdb_id": w.get("tmdb_id"),
                       "in_library": mine.get(w.get("tmdb_id"))})
                for w in got
            ] or "nothing (or no media server connected)"
        }  # fmt: skip
