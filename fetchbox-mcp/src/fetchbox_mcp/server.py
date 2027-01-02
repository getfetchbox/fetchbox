"""Fetchbox for AI assistants: an MCP server over Fetchbox's HTTP API.

An assistant (Claude Desktop, an editor, any MCP client) starts it, and its tools call the
Fetchbox at ``FETCHBOX_URL`` with the API key ``FETCHBOX_API_KEY``. The key's scopes are
all it may do: a read-only key can look but never add. Or, for a friend or family member,
it signs in as them (``FETCHBOX_USERNAME``, ``FETCHBOX_PASSWORD``): what their account
allows, browsing and their own requests. What deletes or changes settings needs the
person's say-so (general.py).

    FETCHBOX_URL=http://192.168.1.10:8787 FETCHBOX_API_KEY=fb_... fetchbox-mcp
    fetchbox-mcp --http --port 8790     # Streamable HTTP at http://127.0.0.1:8790/mcp
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from fetchbox_mcp import extra, follow, general, more
from fetchbox_mcp.more import size_words

try:
    VERSION = version("fetchbox-mcp")
except PackageNotFoundError:  # (run from the source tree)
    VERSION = "0"

KEYS = "Settings > Apps & API keys"
INSTRUCTIONS = """\
Fetchbox is the user's self-hosted media manager: it finds, downloads and files movies,
TV shows and music into their library (watched in Plex, Jellyfin or Emby).

- To add something: `search` first, then add what it found with `add_movie_or_show`
  (its tmdb_id), `add_artist` (its mbid) or `add_album_or_song` (title and artist).
  Say which one you picked when there's more than one match.
- "Do I have X?": `library` with a name. Then `title` for one title's details, including
  why a search found releases but took none ("found but not taken").
- "What's popular / most downloaded this week?": `trending`. "Something cozy", "a good
  horror film", "chill music": `browse` by mood or genre.
- "What should I watch?": `recommend` (trending, popular on streaming services, more like
  what they watched lately), or `recommend` with a title for more like it.
- Someone who can only request (signed in as themselves): `request` asks for a title
  (found with `search`), `my_requests` shows theirs.
- `downloads` is the queue, `calendar` what's coming out, `activity` what happened,
  `requests` what friends and family asked for, `fetchbox_status` its version and problems.
- Qualities (1080p, 2160p) are quality profiles: `quality_profiles` lists them.
- "What's it about? Who's in it?": `details` (any movie or show), `person` for someone's
  work. A show's seasons and episodes: `episodes`; `get_season` / `get_episode` to get or
  stop getting them (`add_movie_or_show` with `only_season` adds just one season).
- An artist's albums, which are here and which songs: `albums`; `get_album` to get or
  stop getting one. Older happenings: `activity` with `days` (it pages back that far).
- "What's new?": `whats_new`. "Is anything stuck?": `downloads` (its `looks_stuck`).
- Across the library: `people_in_library` (the actors, directors or writers who turn up
  most, and what of theirs is missing). Music played lately: `listened_lately`. A band's
  members and who an artist worked with: `artist_connections`.
- "Haven't I seen this?": `watched`; before suggesting, a look at `recently_watched`
  keeps you from offering what was just seen.
- "Found but not taken" because the files were too big: `allow_bigger_files`. Another
  quality: `set_quality`, or `add_version` for a second copy. `leaving_soon` lists what's
  about to be deleted; `keep_forever` stops one from leaving.
- "Find a smaller copy / one with more seeders": `find_releases`, then `grab_release`
  (ask first before one Fetchbox turned down).
- Comics, books and other plugin kinds: `other_kinds`, `search_other`, `add_other`.
- "What quality is my copy?": `files`. "How much room is left?": `disk_space`. "This copy is
  bad": `get_another_copy` (the file stays until replaced); `block_release` never takes a
  release again. "Open it in Plex": `where_to_watch`.
- Watchlists: `watchlist` (what's waiting), `answer_watchlist`, `sync_watchlists`,
  `follow_list`. Some of an album's songs: `choose_album_songs`. Plugins' actions
  (find missing subtitles): `plugin_actions`, `run_plugin_action`.
- Someone who requests can also ask for an album or song (`request_music`) or a plugin's
  kind (`request_other`), and save what's ready (`savable`, then `save_link`).
- Anything else in Fetchbox's API (settings, logs, health, users, indexers, ...):
  `api_endpoints` to find it, `api_call` to call it. What deletes or changes settings is
  `api_call_destructive`: first tell the person exactly what will happen and wait for their
  yes; never on your own initiative, never to tidy up, never several at once unasked.
- Statuses are Fetchbox's own words: say them as given (`status`, `status_detail`).
  `on_media_server` means Plex (or Jellyfin, Emby) has it, even when Fetchbox doesn't manage
  it; `downloadable_now` means a top-quality release is out now. "What's in my Plex?":
  `media_server_library` (Fetchbox reads it; never look on the user's own computer).
- "Movies about food", "christmas albums": `search_by_subject` (what they're about, from
  Fetchbox), not names you guess.
- "What am I missing of a series?": `complete_collections` (film series, a show's seasons,
  an artist's albums). "Get every new Nolan film": `follow_person`; a film series:
  `follow_series`.
- "How many do I have?": `library_summary`. Stop or start looking: `set_looking`. Better
  copies waiting for a yes: `better_copies`. Settings' statuses (indexers, clients,
  plugins, people): `connections`. Removing a title or cancelling a download
  (`remove_title`, `cancel_download`) only after the person's yes.
- Questions about the machine Fetchbox runs on: `fetchbox_status`, never the computer
  you're on.
- If a tool says the API key isn't allowed something, tell the user which permission it
  needs; don't retry.
"""


class Api(Protocol):
    """What the tools call: Fetchbox's API (with a key, a person's sign-in, or, serving
    many people over HTTP, the person whose request it is)."""

    async def call(
        self, method: str, path: str, *, params: Any = None, body: Any = None
    ) -> Any: ...

    async def get(self, path: str, **params: Any) -> Any: ...

    async def post(self, path: str, body: Any = None, **params: Any) -> Any: ...


class Fetchbox:
    """Fetchbox's API, with the key; failures come back as words for the assistant."""

    def __init__(
        self,
        url: str,
        key: str | None = None,
        *,
        username: str | None = None,
        password: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        session: bool = False,
    ):
        self.url = url.rstrip("/")
        self.login = (username, password) if username and password else None
        self.session = session  # (a sign-in's session it was given: over when Fetchbox says)
        self.signed_out = False
        headers = {"User-Agent": f"fetchbox-mcp/{VERSION}"}
        if key:
            headers["X-Api-Key"] = key
        self.http = httpx.AsyncClient(
            base_url=f"{self.url}/api/v1",
            headers=headers,
            timeout=httpx.Timeout(60.0, connect=10.0),
            transport=transport,
        )
        self.signed_in = False

    async def _sign_in(self) -> None:
        assert self.login
        name, password = self.login
        r = await self._send(
            "POST", "/auth/login", None, {"username": name, "password": password, "remember": True}
        )
        if r.status_code >= 400:
            raise ToolError(
                f"Couldn't sign in to Fetchbox as {name!r}: {problem(r, signing_in=True)}"
            )
        self.signed_in = True

    async def _send(self, method: str, path: str, params: Any, body: Any) -> httpx.Response:
        headers = {}
        csrf = self.http.cookies.get("fb_csrf")
        if csrf and method not in ("GET", "HEAD"):
            headers["X-CSRF-Token"] = csrf  # (signed in: what changes something echoes it)
        try:
            return await self.http.request(method, path, params=params, json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise ToolError(
                "Fetchbox took too long to answer (it may be waiting on MusicBrainz or TMDB): "
                "try again in a minute"
            ) from e
        except httpx.HTTPError as e:
            raise ToolError(f"Couldn't reach Fetchbox at {self.url} ({e}). Is it running?") from e

    async def call(self, method: str, path: str, *, params: Any = None, body: Any = None) -> Any:
        if self.login and not self.signed_in:
            await self._sign_in()
        r = await self._send(method, path, params, body)
        if r.status_code == 401 and self.login:  # (signed out meanwhile: once more, signed in)
            await self._sign_in()
            r = await self._send(method, path, params, body)
        if r.status_code == 401 and self.session:
            self.signed_out = True
            raise ToolError(
                "Your Fetchbox sign-in has ended: connect Fetchbox again in your assistant"
            )
        if r.status_code >= 400:
            raise ToolError(problem(r, person=bool(self.login or self.session)))
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    async def get(self, path: str, **params: Any) -> Any:
        return await self.call(
            "GET", path, params={k: v for k, v in params.items() if v is not None}
        )

    async def post(self, path: str, body: Any = None, **params: Any) -> Any:
        q = {k: v for k, v in params.items() if v is not None}
        return await self.call("POST", path, params=q or None, body=body)


def problem(r: httpx.Response, *, person: bool = False, signing_in: bool = False) -> str:
    try:
        p = r.json()
        detail = str(p.get("detail") or p.get("title") or "")
    except ValueError:
        detail = r.text[:300]
    if signing_in:
        return detail or f"Fetchbox answered {r.status_code}"
    if r.status_code == 401:
        return f"Fetchbox didn't accept the API key (FETCHBOX_API_KEY). Make one in {KEYS}."
    if r.status_code == 403 and person:
        return f"This account isn't allowed to do that ({detail}): it can browse and request."
    if r.status_code == 403:
        return (
            f"This API key isn't allowed to do that ({detail}). It's chosen per key in "
            f"Fetchbox, {KEYS}."
        )
    if r.status_code == 404:
        return detail or f"Not found: {r.request.url.path}"
    return detail or f"Fetchbox answered {r.status_code}"


def clean(d: dict[str, Any]) -> dict[str, Any]:
    """Without the empty fields (shorter for the assistant to read)."""
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def have_words(t: dict[str, Any]) -> str | None:
    """A title's status in Fetchbox's own words."""
    kind = t.get("kind")
    if kind == "movie":
        w = (t.get("wanted") or [None])[0]
        if not w:
            return None
        if w.get("state") == "acquired":
            return "Have it"
        return "Looking for it" if w.get("monitored") else "Not monitored"
    stats = t.get("episodes") if kind == "series" else t.get("albums")
    if stats:
        unit = "episodes" if kind == "series" else "albums"
        total = stats.get(unit, 0)
        return (
            f"{stats.get('acquired', 0)} of {total} {unit} here, {stats.get('missing', 0)} missing"
        )
    return None


def has_some(t: dict[str, Any]) -> bool:
    """Whether any of a title is downloaded: a movie that's here, a show with an episode
    here, an artist with an album here (Fetchbox's own state where it says it)."""
    tone = (t.get("state") or {}).get("tone")
    if tone == "acquired":
        return True
    if t.get("kind") == "movie":
        return any(w.get("state") == "acquired" for w in t.get("wanted") or [])
    stats = t.get("episodes") or t.get("albums") or t.get("items") or {}
    return bool(stats.get("acquired"))


def title_line(t: dict[str, Any]) -> dict[str, Any]:
    return clean(
        {
            "id": t.get("id"),
            "kind": t.get("kind"),
            "name": t.get("name"),
            "year": t.get("year"),
            "status": said_state(t) or have_words(t),
            "status_detail": (t.get("state") or {}).get("detail") or None,
            "on_media_server_while_missing": True if (t.get("state") or {}).get("held") else None,
        }
    )


STATUS_TONES = {"have_it": "acquired", "looking_for_it": "missing", "still_to_get": "waiting",
                "on_media_server": "inplex", "downloading": "downloading",
                "not_out_yet": "upcoming", "not_monitored": "unmonitored"}  # fmt: skip
TONE_WORDS = {"acquired": "Have it", "missing": "Looking for it", "waiting": "Still to get",
              "inplex": "On the media server", "downloading": "Downloading",
              "upcoming": "Not out yet", "unmonitored": "Not monitored"}  # fmt: skip
FINISHED = {
    "seeding": "seeding (sharing it back)",
    "paused": "paused",
    "checking": "checking its files",
    "downloading": "checking its files",
    "metadata": "checking its files",
    "error": "its downloader shows an error",
    "gone": "no longer in its downloader",
}


def wanted_line(w: dict[str, Any] | None) -> dict[str, Any] | None:
    """A movie's (or episode's, album's) wanted item, as the title page tells it."""
    if not w:
        return None
    return clean(
        {
            "state": w.get("state"),
            "looking_for_it": w.get("monitored"),
            "good_enough": w.get("cutoff_met"),
            "only_searched_when_asked": w.get("asked_only") or None,
            "on_media_server_when_added": w.get("held") or None,
            "locked": w.get("lock") or None,
            "last_searched": w.get("last_search_at"),
            "next_search": w.get("next_search_at"),
        }
    )


def calendar_words(e: dict[str, Any]) -> str:
    """A calendar entry's status, as the calendar shows it."""
    state = e.get("state")
    if state == "acquired":
        return "Have it"
    if state in ("grabbed", "downloading", "importing"):
        return "Downloading"
    if not e.get("monitored", True):
        return "Not monitored"
    if e.get("asked_only") or e.get("gone"):
        return "Still to get"
    day = str(e.get("date") or "")[:10]
    return "Not out yet" if day > dt.date.today().isoformat() else "Looking for it"


def request_words(r: dict[str, Any], *, admin: bool) -> str:
    """A request's status, as the requests page's badge says it."""
    state = r.get("state")
    if state == "pending":
        return "Waiting for you" if admin else "Waiting for approval"
    fixed = {"declined": "Declined", "cancelled": "Cancelled", "removed": "Removed",
             "done": "Ended (still in the library)"}  # fmt: skip
    if state in fixed:
        return fixed[state]
    leaves = r.get("expires_at")
    if r.get("available_at") and leaves and _days_until(leaves) < 3:
        return "Leaving soon"
    t = r.get("title") or {}
    if t.get("label"):
        return str(t["label"]).removeprefix("✓ ")
    return "Approved" if state == "approved" else str(state or "")


def keep_words(r: dict[str, Any]) -> str | None:
    """How long a request's title is kept, as the requests page says it."""
    if r.get("owned_before"):
        return "Kept (was here before)"
    if r.get("keep") == "forever":
        return "Kept for good"
    if r.get("state") == "approved" and r.get("expires_at"):
        d = _days_until(r["expires_at"])
        return "Leaving now" if d <= 0 else "Leaving today" if d < 1 else f"{round(d)} days left"
    return {"days": f"Keep {r.get('keep_days')} days", "saved": "Keep until saved",
            "watched": "Keep until watched"}.get(str(r.get("keep")))  # fmt: skip


def _days_until(iso: str) -> float:
    when = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.UTC)
    return (when - dt.datetime.now(dt.UTC)).total_seconds() / 86400


def request_line(r: dict[str, Any], *, who: bool = False) -> dict[str, Any]:
    """A request as the requests pages show it: its status and keeping in their words, and
    its title's status there."""
    t = r.get("title") or {}
    return clean(
        {
            "status": request_words(r, admin=who),
            "keeping": keep_words(r),
            "asked_to_keep": r.get("keep_asked") or None,
            "id": r.get("id"),
            "who": r.get("user") if who else None,
            "kind": r.get("kind"),
            "name": r.get("name"),
            "year": r.get("year"),
            "tmdb_id": r.get("tmdb_id"),
            "state": r.get("state"),
            "title_id": r.get("title_id"),
            "title_status": str(t.get("label") or "").removeprefix("✓ ") or None,
            "title_status_detail": t.get("detail") or None,
            "note": r.get("note"),
            "asked": r.get("created_at"),
            "decided": r.get("decided_at"),
            "declined_because": r.get("reason"),
            "ready": r.get("available_at"),
            "watched": r.get("watched_at"),
            "leaves": r.get("expires_at"),
            "kept_for_good": r.get("keep") or None,
            "had_it_before": r.get("owned_before") or None,
        }
    )


def said_state(t: dict[str, Any]) -> str | None:
    """Fetchbox's own words for what of it is here (a newer Fetchbox says them)."""
    label = (t.get("state") or {}).get("label")
    return str(label).removeprefix("✓ ") if label else None


def named(x: Any) -> Any:
    """A music field's name: an album, artist or song comes as an object."""
    if isinstance(x, dict):
        return x.get("name") or x.get("title") or None
    return x or None


ADD_WAIT = 25.0  # seconds an add is waited for before it's said to be under way


async def add_in_background(
    fb: Api, path: str, body: dict[str, Any], name: str
) -> dict[str, Any] | None:
    """Add as Fetchbox's own Add dialog does: in the background, so a busy source (TMDB,
    MusicBrainz) is asked again later rather than failing. Waits a little for it: the
    title once added, None while it's still going (it appears in the library shortly);
    what its source said when it couldn't be added."""
    r = await fb.post(path, body, background=True, name=name)
    if r and r.get("id"):
        return dict(r)  # (added at once)
    job_id = (r or {}).get("job_id")
    if not job_id:
        return None
    deadline = asyncio.get_running_loop().time() + ADD_WAIT
    while asyncio.get_running_loop().time() < deadline:
        try:
            job = await fb.get(f"/jobs/{job_id}")
        except ToolError:
            return None  # (a key that can't see jobs: under way, as far as it knows)
        result = job.get("result") or {}
        if job.get("status") == "succeeded":
            if result.get("title_id"):
                return dict(await fb.get(f"/titles/{result['title_id']}"))
            raise ToolError(f"Couldn't add {name}: {result.get('why') or 'its source said no'}")
        await asyncio.sleep(1.0)
    return None


def stuck_words(d: dict[str, Any]) -> str | None:
    """Why a download looks stuck, in Fetchbox's own terms (it gives one up after 3 stalls
    of 2 hours with no one to download from); None: it doesn't."""
    status, live = d.get("status"), d.get("live") or {}
    if status == "failed":
        return f"Failed: {d.get('error')}" if d.get("error") else "Failed"
    if status == "queued" and d.get("waiting"):
        return f"Waiting: {d['waiting']}"
    if status != "downloading":
        return None
    stalls = int(d.get("stalls") or 0)
    nobody = live and not live.get("seeds") and not live.get("peers")
    slow = live and not live.get("download_rate")
    if nobody:
        return (
            f"No one to download from right now (stalled {stalls} time{'s' * (stalls != 1)} "
            "already; Fetchbox gives up after 3)"
            if stalls
            else "No one to download from right now: Fetchbox waits, then tries again"
        )
    if stalls:
        return f"Stalled {stalls} time{'s' * (stalls != 1)} before; going again now"
    if slow:
        return "Connected, but nothing coming in at the moment"
    return None


READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
Kind = Literal["movie", "series", "music"]


def build(fb: Api, **server: Any) -> MCPServer:
    from fetchbox_mcp import plugins

    holder: dict[str, plugins.PluginTools] = {}
    inner = server.pop("lifespan", None)

    @asynccontextmanager
    async def lifespan(app: MCPServer) -> AsyncIterator[Any]:
        async with plugins.lifespan(holder["tools"], inner)(app) as value:
            yield value

    mcp = MCPServer(name="Fetchbox", version=VERSION, instructions=INSTRUCTIONS,
                    lifespan=lifespan, **server)  # fmt: skip

    async def library_index(kind: str) -> dict[Any, str]:
        """The library's titles of a kind: TMDB id (movies, shows) or MusicBrainz id -> id."""
        out: dict[Any, str] = {}
        cursor = None
        for _ in range(40):
            try:
                page = await fb.get(
                    "/titles", **{"filter[kind]": kind, "limit": 500, "cursor": cursor}
                )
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

    # ---- looking ----------------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def fetchbox_status() -> dict[str, Any]:
        """Fetchbox's version, how long it's been running, the computer it runs on (its
        name, system, chip, memory, where its data and downloads are, how it's installed),
        and anything that needs attention (its health checks that aren't fine). Answer
        questions about the machine Fetchbox is on from this, never from the computer the
        assistant runs on."""
        status = await fb.get("/system/status")
        try:
            up = await fb.get("/system/updates")
        except ToolError:
            up = {}
        h = status.get("host") or {}
        gb = 1e9  # (Fetchbox's sizes are decimal)
        machine = clean({
            "name": h.get("name"),
            "system": h.get("os_label") or h.get("os"),
            "wsl_distro": h.get("wsl_distro"),
            "chip": h.get("arch"),
            "cpus": h.get("cpus"),
            "memory_gb": round(h["memory_total"] / gb, 1) if h.get("memory_total") else None,
            "memory_free_gb": round(h["memory_available"] / gb, 1)
            if h.get("memory_available") else None,
            "installed_as": h.get("install"),
            "data_folder": h.get("data_dir"),
            "downloads_folder": h.get("downloads_root"),
        })  # fmt: skip
        health = await fb.get("/system/health")
        problems = [
            clean({"check": c["name"], "status": c["status"], "message": c["message"]})
            for c in health.get("checks", [])
            if c.get("status") != "ok"
        ]
        return clean(
            {
                "version": status.get("version"),
                "running_for_hours": round(status.get("uptime_seconds", 0) / 3600, 1),
                "started_at": status.get("started_at"),
                "update_available": up.get("latest") if up.get("update_available") else None,
                "updating_now": up.get("installing") or None,
                "computer": machine or None,
                "health": health.get("status"),
                "problems": problems,
            }
        )

    @mcp.tool(annotations=READ)
    async def search(
        query: Annotated[
            str,
            Field(
                description="A name: a movie, a show, an artist, an album, a song, a person, "
                "or a comic or book (the plugins' kinds)"
            ),
        ],
        kind: Annotated[
            Literal["any", "movie", "series", "music", "people", "other"],
            Field(
                description="What to look for; any: everything, as Add's search box does "
                "(movies, shows, music, people and the plugins' kinds); other: only the "
                "plugins' kinds"
            ),
        ] = "any",
        year: Annotated[
            int | None, Field(description="A movie's or show's year, to narrow it")
        ] = None,
    ) -> dict[str, Any]:
        """Find movies, shows, music, people and the plugins' kinds (comics, books, ...) to
        add or to check, everything at once as Add's search box does. Each result says
        whether it's in the library already (its library id) and has the id to add it with.
        One that can't be searched just now is left out, with a note."""
        out: dict[str, Any] = {}
        notes: list[str] = []

        async def titles(k: str) -> None:
            hits = await fb.get("/discovery/search", q=query, kind=k, year=year)
            # (a newer Fetchbox says which are here itself)
            told = all("in_library" in h for h in hits)
            mine = {} if told or not hits else await library_index(k)
            out["movies" if k == "movie" else "shows"] = [
                clean(
                    {
                        "tmdb_id": h.get("tmdb_id"),
                        "name": h.get("name"),
                        "year": h.get("year"),
                        "overview": (h.get("overview") or "")[:240],
                        "released": h.get("released"),
                        "rating": h.get("rating"),
                        "original_name": h.get("original_name")
                        if h.get("original_name") != h.get("name")
                        else None,
                        "in_library": h.get("in_library") if told else mine.get(h.get("tmdb_id")),
                    }
                )
                for h in hits[:10]
            ]

        async def music() -> None:
            try:
                found = await fb.get("/music/find", q=query)
            except ToolError:  # (someone who requests: Discover's search)
                found = await fb.get("/requests/music-find", q=query)
            out["artists"] = [
                clean(
                    {
                        "mbid": a.get("mbid"),
                        "name": a.get("name"),
                        "about": a.get("disambiguation"),
                        "country": a.get("country"),
                        "in_library": a.get("in_library"),
                    }
                )
                for a in found.get("artists", [])[:8]
            ]
            out["albums"] = [
                clean({"title": a.get("title"), "artist": a.get("artist"), "type": a.get("kind")})
                for a in found.get("albums", [])[:8]
            ]
            out["songs"] = [
                clean({"title": s.get("title"), "artist": s.get("artist"), "album": s.get("album")})
                for s in found.get("songs", [])[:8]
            ]
            if found.get("problem"):
                notes.append(found["problem"])

        async def people() -> None:
            found = await fb.get("/discovery/people", q=query)
            out["people"] = [
                clean({"tmdb_id": p.get("tmdb_id"), "name": p.get("name"),
                       "known_for": p.get("known_for"), "known_titles": p.get("known_titles")})
                for p in found[:8]
            ]  # fmt: skip

        async def plugin(k: dict[str, Any]) -> None:
            try:
                hits = await fb.get(f"/plugins/kinds/{k['id']}/search", q=query)
            except ToolError:  # (someone who requests: Discover's search)
                hits = await fb.get("/requests/plugin-search", kind=k["id"], q=query)
            out.setdefault("other_kinds", {})[k["id"]] = [
                clean({"ref": h.get("ref"), "name": h.get("name"), "year": h.get("year"),
                       "by": h.get("byline"), "in_library": h.get("title_id")})
                for h in hits[:8]
            ]  # fmt: skip

        async def plugins() -> None:
            try:
                kinds = await fb.get("/plugins/kinds")
            except ToolError:
                return
            await asyncio.gather(*(quiet(plugin(k), k.get("name") or k["id"]) for k in kinds))

        async def quiet(job: Any, what: str) -> None:
            # (each side by side; one that can't answer is left out, said in a note)
            try:
                await job
            except ToolError as exc:
                notes.append(f"{what}: {exc}")

        jobs = []
        for k in ("movie", "series"):
            if kind in ("any", k):
                jobs.append(quiet(titles(k), "movies" if k == "movie" else "shows"))
        if kind in ("any", "music"):
            jobs.append(quiet(music(), "music"))
        if kind in ("any", "people"):
            jobs.append(quiet(people(), "people"))
        if kind in ("any", "other"):
            jobs.append(plugins())
        await asyncio.gather(*jobs)
        if kind == "any" and not any(out.values()) and notes:
            raise ToolError("; ".join(notes))
        if notes:
            out["note"] = "; ".join(notes)
        return clean(out) or {"found": "nothing"}

    @mcp.tool(annotations=READ)
    async def library(
        name: Annotated[str | None, Field(description="Part of a title's name; empty: all")] = None,
        kind: Annotated[Kind | None, Field(description="Only movies, shows or music")] = None,
        have: Annotated[
            Literal["all", "have", "wanted"],
            Field(
                description="have: only what's downloaded (all of it, or some episodes or "
                "albums); wanted: only what's still to get; all: both. For \"what do I "
                'have" use have'
            ),
        ] = "all",
        status: Annotated[
            Literal[
                "any",
                "have_it",
                "looking_for_it",
                "still_to_get",
                "on_media_server",
                "downloading",
                "not_out_yet",
                "not_monitored",
            ],
            Field(
                description="Only titles in this status, as the Library page filters "
                "(on_media_server: still missing here, but the media server has it)"
            ),
        ] = "any",
        sort: Annotated[
            Literal["added", "name", "year", "oldest"],
            Field(
                description="added: newest added first; name: A to Z; year: newest first; "
                "oldest: by year, oldest first"
            ),
        ] = "added",
        year_from: Annotated[int | None, Field(description="Only from this year on")] = None,
        year_to: Annotated[int | None, Field(description="Only up to this year")] = None,
        limit: Annotated[int, Field(ge=1, le=200)] = 25,
    ) -> dict[str, Any]:
        """What's in the library: titles (movies, shows, artists) with what of each is here,
        newest added first, and how many there are in all (have it / still wanted), so a
        short list is never mistaken for the whole library."""
        words = (name or "").casefold().split()
        found: list[dict[str, Any]] = []
        counts = {"titles": 0, "have": 0, "wanted": 0}
        by_status: dict[str, int] = {}
        cursor = None
        complete = True
        for _ in range(40):
            page = await fb.get(
                "/titles",
                **{"filter[kind]": kind, "limit": 500, "cursor": cursor, "q": name or None,
                   "sort": {"added": "-added_at", "name": "sort_name", "year": "-year",
                            "oldest": "year"}[sort]},
            )  # fmt: skip
            for t in page["items"]:
                names = " ".join(
                    str(x)
                    for x in (t.get("name"), t.get("original_name"), *(t.get("alt_titles") or []))
                ).casefold()
                if not all(w in names for w in words):
                    continue
                y = t.get("year")
                if (year_from and (not y or y < year_from)) or (year_to and (not y or y > year_to)):
                    continue
                here = has_some(t)
                counts["titles"] += 1
                counts["have" if here else "wanted"] += 1
                st = t.get("state") or {}
                tone = "inplex" if st.get("held") else st.get("tone")
                by_status[tone or "?"] = by_status.get(tone or "?", 0) + 1
                if status != "any" and STATUS_TONES[status] != tone:
                    continue
                if have == "all" or (have == "have") == here:
                    found.append(title_line(t))
            cursor = page.get("next_cursor")
            if not cursor:
                break
        else:
            complete = False
        out: dict[str, Any] = {"titles": found[:limit], "more": len(found) > limit,
                               "matching": len(found), "in_all": counts,
                               "by_status": {TONE_WORDS.get(k, k): v
                                             for k, v in sorted(by_status.items())}}  # fmt: skip
        if not complete:
            out["note"] = "counted the first 20,000 titles only"
        return out

    @mcp.tool(annotations=READ)
    async def title(
        title_id: Annotated[str, Field(description="Its library id (from `library` or `search`)")],
    ) -> dict[str, Any]:
        """One title in the library: what it is, what of it is here, its quality profile,
        and, when a search found releases but took none, why ("found but not taken")."""
        t = await fb.get(f"/titles/{title_id}")
        extra: dict[str, Any] = {}
        for key, path in (("versions", "versions"), ("keep", "keep"), ("history", "history")):
            try:
                extra[key] = await fb.get(f"/titles/{title_id}/{path}", **(
                    {"limit": 15} if key == "history" else {}))  # fmt: skip
            except ToolError:
                extra[key] = None
        vitems = (extra["versions"] or {}).get("items") or []

        def have_of(vid: Any) -> str | None:
            mine = [w for w in vitems if w.get("version_id") == vid]
            got = sum(1 for w in mine if w.get("state") == "acquired")
            return f"{got} of {len(mine)}" if mine else None

        versions = [
            clean({"quality": v.get("profile_name"), "resolution": v.get("resolution"),
                   "main": v.get("main") or None, "for": v.get("scope"),
                   "seasons": v.get("seasons") or None,
                   "have": None if v.get("main") else have_of(v.get("id"))})
            for v in (extra["versions"] or {}).get("versions") or []
        ]  # fmt: skip
        k = extra["keep"] or {}
        keep = clean({
            "mode": {"forever": "kept for good", "watched": "until watched",
                     "days": f"for {k.get('days')} days"}.get(str(k.get("mode")), k.get("mode")),
            "deleted_days_after_watched": k.get("grace_days") if k.get("mode") == "watched"
            else None,
            "leaving": sorted({str(i["expires_at"])[:10] for i in k.get("items") or []
                               if i.get("expires_at") and not i.get("deleted_at")}) or None,
            "watched": sorted({str(i["watched_at"])[:10] for i in k.get("items") or []
                               if i.get("watched_at")}) or None,
        }) if k else None  # fmt: skip
        history = [
            clean({"when": h.get("created_at"), "what": str(h.get("type", "")).replace("_", " "),
                   "details": {x: y for x, y in (h.get("data") or {}).items()
                               if isinstance(y, (str, int, float, bool))} or None})
            for h in (extra["history"] or {}).get("items") or []
        ]  # fmt: skip
        return clean(
            {
                **title_line(t),
                "versions": versions if len(versions) > 1 else None,
                "keeping": keep,
                "history_latest": history or None,
                "overview": t.get("overview"),
                "genres": t.get("genres"),
                "facts": t.get("facts"),
                "monitoring": t.get("monitor_mode"),
                "quality_profile_id": t.get("profile_id"),
                "episodes": t.get("episodes"),
                "albums": t.get("albums"),
                "in_cinemas": t.get("theatrical_date"),
                "digital": t.get("digital_date"),
                "disc": t.get("physical_date"),
                "found_but_not_taken": t.get("refused"),
                "added": t.get("added_at"),
                "rating": t.get("rating"),
                "runtime_minutes": t.get("runtime"),
                "original_name": t.get("original_name")
                if t.get("original_name") != t.get("name")
                else None,
                "original_language": t.get("original_language"),
                "also_known_as": (t.get("alt_titles") or [])[:8] or None,
                "by": t.get("byline"),
                "about": (t.get("about") or {}).get("en")
                if isinstance(t.get("about"), dict)
                else t.get("about"),
                "show_status": t.get("status"),
                "search_starts": t.get("available_from"),
                "searched_for_when_out_in": t.get("minimum_availability"),
                "no_release_date_yet": t.get("no_release_date") or None,
                "source_dropped_it_on": t.get("gone"),
                "takes_any_file_size": t.get("any_size") or None,
                "file_sizes_times_usual": t.get("size_allowance"),
                "tmdb_id": t.get("tmdb_id"),
                "imdb_id": t.get("imdb_id"),
                "mbid": t.get("mbid"),
                "details_refreshed": t.get("refreshed_at"),
                "movie": wanted_line((t.get("wanted") or [None])[0]),
            }
        )

    @mcp.tool(annotations=READ)
    async def downloads(
        include_finished: Annotated[
            bool, Field(description="Also recent finished and failed ones")
        ] = False,
    ) -> dict[str, Any]:
        """The download queue: what's downloading, waiting or paused, how far along, how fast,
        who it's downloading from (seeders, peers), and whether one looks stuck (and why)."""
        states = ["queued", "downloading", "paused"] + (
            ["completed", "failed", "removed"] if include_finished else []
        )
        items = await fb.get("/downloads", status=states)
        out = []
        for d in items[:50]:
            live = d.get("live") or {}
            out.append(
                clean(
                    {
                        "id": d.get("id"),
                        "name": d.get("name"),
                        "status": d.get("status"),
                        "progress": f"{round((d.get('progress') or 0) * 100)}%",
                        "size": size_words(d.get("size")),
                        "speed": f"{size_words(live['download_rate'])}/s"
                        if live.get("download_rate")
                        else None,
                        "minutes_left": round(live["eta_seconds"] / 60)
                        if live.get("eta_seconds")
                        else None,
                        "seeders": live.get("seeds") if live else None,
                        "seeders_in_swarm": live.get("seeds_total") if live else None,
                        "peers": live.get("peers") if live else None,
                        "stalled_times": d.get("stalls") or None,
                        "looks_stuck": d.get("stuck") if "stuck" in d else stuck_words(d),
                        "waiting": d.get("waiting"),
                        "error": d.get("error"),
                        "title_id": d.get("title_id"),
                        "copying_into_library": f"{round(d['copying'] * 100)}%"
                        if d.get("copying") is not None
                        else None,
                        "finished_and": FINISHED.get(str(d.get("now")))
                        if d.get("completed_at")
                        else None,
                        "ratio": d.get("ratio") if d.get("completed_at") else None,
                        "filed_as": d.get("imported_as"),
                        "filed_in": d.get("imported_to"),
                        "not_in_library": True if d.get("in_library") is False else None,
                        "files_left_in_download_folder": d.get("files_left") or None,
                    }
                )
            )
        result: dict[str, Any] = {"downloads": out or "none"}
        # what the queue page shows above the list: imports needing attention, better
        # copies waiting for a yes
        try:
            stuck_imports = [i for i in await fb.get("/imports")
                             if i.get("status") == "needs_attention"]  # fmt: skip
        except ToolError:
            stuck_imports = []
        if stuck_imports:
            result["imports_needing_attention"] = [
                clean({"download_id": i.get("download_id"), "name": i.get("name"),
                       "problem": i.get("error"), "tried_again_at": i.get("retry_at")})
                for i in stuck_imports
            ]  # fmt: skip
        try:
            offers = await fb.get("/upgrades")
        except ToolError:
            offers = []
        if offers:
            result["better_copies_waiting_for_a_yes"] = len(offers)
        return result

    @mcp.tool(annotations=READ)
    async def calendar(
        days: Annotated[int, Field(ge=1, le=90, description="How many days ahead")] = 7,
        start: Annotated[
            str | None, Field(description="First day, YYYY-MM-DD; today if empty")
        ] = None,
    ) -> dict[str, Any]:
        """What's coming out: episodes, movies (in cinemas, digital, disc) and albums of what's
        in the library."""
        first = dt.date.fromisoformat(start) if start else dt.date.today()
        last = first + dt.timedelta(days=days - 1)
        items = await fb.get("/calendar", start=first.isoformat(), end=last.isoformat())
        return {
            "from": first.isoformat(),
            "to": last.isoformat(),
            "coming": [
                clean(
                    {
                        "date": e.get("date"),
                        "name": e.get("name"),
                        "season": e.get("season"),
                        "episode": e.get("episode"),
                        "episode_name": e.get("episode_name"),
                        "album": e.get("album"),
                        "release": e.get("release"),
                        "status": calendar_words(e),
                        "on_media_server_while_missing": e.get("held") or None,
                        "kind": e.get("kind"),
                        "tmdb_id": e.get("tmdb_id"),
                        "title_id": e.get("title_id"),
                    }
                )
                for e in items[:200]
            ],
        }

    @mcp.tool(annotations=READ)
    async def activity(
        limit: Annotated[int, Field(ge=1, le=500, description="At most this many")] = 30,
        days: Annotated[
            int | None, Field(ge=1, le=365, description="Only the last this many days")
        ] = None,
        title_id: Annotated[str | None, Field(description="Only about this title")] = None,
    ) -> dict[str, Any]:
        """What Fetchbox did, newest first: grabbed, downloaded, imported, failed, added. Goes
        back as far as asked (days), a page at a time."""
        since = (dt.datetime.now(dt.UTC) - dt.timedelta(days=days)).isoformat() if days else None
        out: list[dict[str, Any]] = []
        cursor, more = None, False
        while len(out) < limit:
            page = await fb.get("/activity", limit=min(500, limit - len(out)),
                                cursor=cursor, **{"filter[subject_id]": title_id})  # fmt: skip
            items = page.get("items", [])
            for a in items:
                if since and a.get("created_at", "") < since:
                    cursor = None
                    break
                out.append(
                    clean({"when": a.get("created_at"), "what": a.get("message"),
                           "outcome": a.get("outcome"), "by": a.get("actor")})
                )  # fmt: skip
            else:
                cursor = page.get("next_cursor")
            if not cursor:
                break
            more = True
        return {"activity": out[:limit], "more": bool(cursor) and (more or len(out) >= limit)}

    @mcp.tool(annotations=READ)
    async def requests(
        state: Annotated[
            Literal["pending", "approved", "declined", "done", "all"],
            Field(description="pending: waiting for an answer"),
        ] = "pending",
    ) -> dict[str, Any]:
        """What friends and family asked for, and whose request it is."""
        items = await fb.get("/requests", state=None if state == "all" else [state])
        return {"requests": [request_line(r, who=True) for r in items[:100]]}

    @mcp.tool(annotations=READ)
    async def quality_profiles(
        kind: Annotated[Kind | None, Field(description="Only a type's profiles")] = None,
    ) -> dict[str, Any]:
        """The quality profiles (e.g. 1080p, 2160p) titles can be added with: each one's id,
        name and type, its qualities (best first: the top is the goal), whether it upgrades
        and up to which quality, and its audio languages."""
        items = await fb.get("/quality-profiles", kind=kind)
        return {
            "profiles": [
                clean(
                    {
                        "id": p.get("id"),
                        "name": p.get("name"),
                        "kind": p.get("kind"),
                        "up_to": p.get("cutoff"),
                        "qualities_best_first": [
                            str(x.get("name") if isinstance(x, dict) else x)
                            for x in reversed(p.get("ladder") or [])
                        ]
                        or None,
                        "upgrades": p.get("upgrade_allowed"),
                        "audio_languages": p.get("languages") or None,
                    }
                )
                for p in items
            ]
        }

    @mcp.tool(annotations=READ)
    async def recommend(
        kind: Annotated[Kind, Field(description="Movies, shows or music")] = "movie",
        like_title_id: Annotated[
            str | None,
            Field(description="A movie's or show's library id: more like it, and its series"),
        ] = None,
        like_tmdb_id: Annotated[
            int | None, Field(description="Or its tmdb_id, from `search`")
        ] = None,
    ) -> dict[str, Any]:
        """What to watch or listen to next. With a title: its series (the films before and
        after) and more like it. Without: Fetchbox's Explore rows, i.e. trending, more like
        what was watched lately, popular on each streaming service, in cinemas, coming soon,
        top rated (music: the most-listened albums this week). Each says if it's in the
        library already."""
        if like_title_id or like_tmdb_id:
            tmdb_id, k = like_tmdb_id, kind
            if like_title_id:
                t = await fb.get(f"/titles/{like_title_id}")
                tmdb_id, k = t.get("tmdb_id"), t.get("kind")
            if k not in ("movie", "series") or not tmdb_id:
                raise ToolError("More like a title works for movies and shows")
            rel = await fb.get("/discovery/related", tmdb_id=tmdb_id, kind=k)
            items = [i for i in rel.get("items", []) if not i.get("this")]

            def pick(i: dict[str, Any]) -> dict[str, Any]:
                return clean(
                    {
                        "tmdb_id": i.get("tmdb_id"),
                        "kind": i.get("kind"),
                        "name": i.get("name"),
                        "year": i.get("year"),
                        "rating": i.get("rating"),
                        "overview": (i.get("overview") or "")[:200],
                        "in_library": i.get("title_id"),
                    }
                )

            return clean(
                {
                    "series": rel.get("name"),
                    "in_its_series": [pick(i) for i in items if i.get("series")],
                    "like_it": [pick(i) for i in items if not i.get("series")][:15],
                }
            ) or {"found": "nothing like it"}
        if kind == "music":
            pop = await fb.get("/trending/popular", kind="music", window="week")
            return {
                "most_listened_this_week": [
                    clean(
                        {
                            "album": named(i.get("album")) or i.get("name"),
                            "artist": named(i.get("artist")),
                            "year": i.get("year"),
                            "in_library": i.get("title_id"),
                        }
                    )
                    for i in pop.get("items", [])[:20]
                ],
                "source": pop.get("source"),
            }
        ex = await fb.get("/trending/explore", kind=kind)
        rows = []
        for row in ex.get("rows", [])[:12]:
            name = str(row.get("key") or "").replace("_", " ")
            if row.get("because"):
                name = (
                    f"because you {'watched' if row.get('watched') else 'added'} {row['because']}"
                )
            elif row.get("service"):
                name = f"popular on {row['service']}"
            rows.append(
                {
                    "row": name,
                    "titles": [
                        clean(
                            {
                                "tmdb_id": i.get("tmdb_id"),
                                "name": i.get("name"),
                                "year": i.get("year"),
                                "rating": i.get("rating"),
                                "about": (i.get("overview") or "")[:140],
                                "in_library": i.get("title_id"),
                            }
                        )
                        for i in row.get("items", [])[:8]
                    ],
                }
            )
        return {"rows": rows} if rows else {"rows": "nothing to browse (no source answered)"}

    @mcp.tool(annotations=READ)
    async def trending(
        kind: Annotated[Kind, Field(description="Movies, shows or music")] = "movie",
        list: Annotated[
            Literal["popular", "most_downloaded"],
            Field(
                description="popular: what the world is watching or listening to (TMDB or "
                "Trakt; music: ListenBrainz); most_downloaded: the busiest releases on the "
                "user's own indexers"
            ),
        ] = "popular",
        window: Annotated[
            Literal["day", "week"], Field(description="Today, or this week")
        ] = "week",
        anime: Annotated[
            Literal["include", "only", "exclude"],
            Field(description="Shows: anime too, only, or none"),
        ] = "include",
    ) -> dict[str, Any]:
        """What's big right now: popular (most watched, most listened) or most downloaded
        on the user's indexers, today or this week. Each says if it's in the library."""
        a = None if anime == "include" or kind != "series" else anime
        if list == "popular":
            pop = await fb.get("/trending/popular", kind=kind, window=window, anime=a)
            items = [
                clean(
                    {
                        "name": i.get("name"),
                        "year": i.get("year"),
                        "tmdb_id": (i.get("summary") or {}).get("tmdb_id"),
                        "album": named(i.get("album")),
                        "artist": named(i.get("artist")),
                        "how_popular": i.get("stat"),
                        "about": ((i.get("summary") or {}).get("overview") or "")[:140],
                        "in_library": i.get("title_id"),
                    }
                )
                for i in pop.get("items", [])[:25]
            ]
            return clean({"popular": items, "source": pop.get("source"), "note": pop.get("note")})
        top = await fb.get("/trending", kind=kind, window=window, anime=a, limit=25)
        items = [
            clean(
                {
                    "name": i.get("name"),
                    "year": i.get("year"),
                    "tmdb_id": (i.get("summary") or {}).get("tmdb_id"),
                    "artist": named(i.get("artist")),
                    "busiest": i.get("detail") or None,
                    "downloading": i.get("downloading"),
                    "sharing": i.get("sharing"),
                    "qualities": i.get("qualities"),
                    "in_library": i.get("title_id"),
                }
            )
            for i in top.get("items", [])
        ]
        return clean(
            {
                "most_downloaded": items or "none yet",
                "still_reading_the_indexers": top.get("reading") or None,
                "as_of": top.get("updated_at"),
            }
        )

    @mcp.tool(annotations=READ)
    async def browse(
        kind: Annotated[Kind, Field(description="Movies, shows or music")] = "movie",
        mood: Annotated[
            str | None,
            Field(
                description="A mood: cozy, funny, romantic, thrilling, spooky, mind_bending, "
                "epic, true_stories; music also chill, party, feel_good, heavy, focus, ..."
            ),
        ] = None,
        genre: Annotated[
            str | None, Field(description="A genre's name: comedy, horror, jazz, ...")
        ] = None,
        page: Annotated[int, Field(ge=1, le=20, description="More of the same")] = 1,
    ) -> dict[str, Any]:
        """Movies, shows or music by mood or genre, most popular first. With neither, the
        moods and genres there are to choose from. Each says if it's in the library."""
        if kind == "music":
            shelves = await fb.get("/trending/shelves", kind="music")
            tiles = [*shelves.get("moods", []), *shelves.get("genres", [])]
        else:
            ex = await fb.get("/trending/explore", kind=kind)
            tiles = [*ex.get("moods", []), *ex.get("genres", [])]

        def label(t: dict[str, Any]) -> str:
            return str(t.get("mood") or t.get("name") or "")

        if not mood and not genre:
            return {
                "moods": [t["mood"] for t in tiles if t.get("mood")],
                "genres": [t["name"] for t in tiles if not t.get("mood") and t.get("name")],
            }
        want = (mood or genre or "").casefold().replace(" ", "_").replace("-", "_")
        tile = next(
            (t for t in tiles if label(t).casefold().replace(" ", "_").replace("-", "_") == want),
            None,
        )
        if kind != "music" and mood and tile is None:
            tile = {"mood": mood}  # (asked for by name: Fetchbox knows its moods)
        if tile is None:
            choices = ", ".join(label(t) for t in tiles if label(t))
            raise ToolError(f"No {mood or genre!r} here. To choose from: {choices or 'none'}")
        if kind == "music":
            items = await fb.get("/trending/shelves/tile", ref=tile["ref"], kind="music", page=page)
            out = [
                clean({"album": named(i.get("album")) or i.get("name"),
                       "song": named(i.get("song")),
                       "artist": named(i.get("artist")) or i.get("byline"), "year": i.get("year"),
                       "in_library": i.get("title_id")})
                for i in items
            ]  # fmt: skip
        else:
            q = {"mood": tile["mood"]} if tile.get("mood") else {"genre": tile.get("id")}
            items = await fb.get("/trending/explore/genre", kind=kind, page=page, **q)
            out = [
                clean({"tmdb_id": i.get("tmdb_id"), "name": i.get("name"), "year": i.get("year"),
                       "rating": i.get("rating"), "overview": (i.get("overview") or "")[:160],
                       "in_library": i.get("title_id")})
                for i in items[:25]
            ]  # fmt: skip
        return {"browsing": label(tile), "page": page, "titles": out or "none"}

    @mcp.tool(annotations=READ)
    async def my_requests() -> dict[str, Any]:
        """The requests of whoever is signed in: what they asked for and how each is going."""
        items = await fb.get("/requests/mine")
        return {"requests": [request_line(r) for r in items[:100]]}

    # ---- doing ------------------------------------------------------------------------

    @mcp.tool(annotations=WRITE)
    async def request(
        kind: Annotated[Kind, Field(description="movie, series or music (an artist)")],
        name: Annotated[str, Field(description="Its name, as `search` gave it")],
        tmdb_id: Annotated[int | None, Field(description="A movie or show: its tmdb_id")] = None,
        mbid: Annotated[str | None, Field(description="An artist: their mbid")] = None,
        year: Annotated[int | None, Field(description="Its year")] = None,
        note: Annotated[str | None, Field(description="A note for whoever approves it")] = None,
    ) -> dict[str, Any]:
        """Ask for a movie, show or artist (for someone signed in who requests rather than
        adds): it's added once approved, or at once if their requests needn't be."""
        if (kind == "music" and not mbid) or (kind != "music" and not tmdb_id):
            raise ToolError(
                "A movie or show needs its tmdb_id, an artist their mbid (from `search`)"
            )
        body = clean({"kind": kind, "name": name, "tmdb_id": tmdb_id, "mbid": mbid,
                      "year": year, "note": note})  # fmt: skip
        r = await fb.post("/requests", body)
        return {
            "requested": clean({"id": r.get("id"), "name": r.get("name"), "state": r.get("state")})
        }

    @mcp.tool(annotations=WRITE)
    async def add_movie_or_show(
        kind: Annotated[Literal["movie", "series"], Field(description="movie or series (a show)")],
        tmdb_id: Annotated[int, Field(description="Its tmdb_id, from `search`")],
        name: Annotated[str | None, Field(description="Its name, for Fetchbox's messages")] = None,
        quality_profile_id: Annotated[
            str | None, Field(description="From `quality_profiles`; empty: the default")
        ] = None,
        search_now: Annotated[bool, Field(description="Look for it straight away")] = True,
        episodes: Annotated[
            Literal["all", "future", "missing", "first_season", "latest_season", "none"] | None,
            Field(description="A show: which episodes to get; empty: the default"),
        ] = None,
        only_season: Annotated[
            int | None, Field(description="A show: get just this season")
        ] = None,
    ) -> dict[str, Any]:
        """Add a movie or a show to the library: Fetchbox searches for it, downloads it and
        files it."""
        one = only_season is not None and kind == "series"
        body = clean(
            {
                "kind": kind,
                "tmdb_id": tmdb_id,
                "profile_id": quality_profile_id,
                "search": False if one else search_now,
                "monitor_mode": "none" if one else episodes if kind == "series" else None,
            }
        )
        t = await add_in_background(fb, "/titles", body, name or f"{kind} {tmdb_id}")
        if t is None:
            return {
                "adding": True,
                "note": "Fetchbox is adding it in the background (its source is busy): it "
                "shows in the library in a minute or so"
                + (f"; then set season {only_season} with `get_season`" if one else ""),
            }
        if one:
            t = await fb.call(
                "PATCH", f"/titles/{t['id']}/seasons/{only_season}", body={"monitored": True}
            )
            if search_now:
                await fb.post(f"/titles/{t['id']}/seasons/{only_season}/search")
            return {"added": title_line(t), "season": only_season}
        return {"added": title_line(t)}

    @mcp.tool(annotations=WRITE)
    async def add_artist(
        mbid: Annotated[str, Field(description="The artist's mbid, from `search`")],
        name: Annotated[
            str | None, Field(description="Their name, for Fetchbox's messages")
        ] = None,
        albums: Annotated[
            Literal["all", "future", "latest", "none"],
            Field(description="all; future: from now on; latest: the newest and future ones; none"),
        ] = "all",
        quality_profile_id: Annotated[
            str | None, Field(description="From `quality_profiles`")
        ] = None,
        search_now: Annotated[bool, Field(description="Look for the albums straight away")] = True,
    ) -> dict[str, Any]:
        """Add an artist, with which of their albums to get."""
        body = clean(
            {
                "mbid": mbid,
                "monitor_mode": albums,
                "profile_id": quality_profile_id,
                "search": search_now,
            }
        )
        t = await add_in_background(fb, "/music/artists", body, name or f"artist {mbid}")
        if t is None:
            return {
                "adding": True,
                "note": "Fetchbox is adding the artist in the background (MusicBrainz is "
                "busy): they show in the library in a minute or so",
            }
        return {"added": title_line(t)}

    @mcp.tool(annotations=WRITE)
    async def add_album_or_song(
        what: Annotated[Literal["album", "song"], Field(description="An album, or one song")],
        title: Annotated[str, Field(description="The album's or song's name")],
        artist: Annotated[str, Field(description="Whose it is")],
        quality_profile_id: Annotated[
            str | None, Field(description="From `quality_profiles`")
        ] = None,
        search_now: Annotated[bool, Field(description="Look for it straight away")] = True,
    ) -> dict[str, Any]:
        """Add one album, or one song (from its single, else the album it first came out on,
        with only that song's file downloaded)."""
        pick = await fb.get(
            "/music/song" if what == "song" else "/music/album", title=title, artist=artist
        )
        if pick.get("have") in ("album", "song"):
            return {
                "already_here": clean({"album": pick.get("album"), "artist": pick.get("artist")})
            }
        body = clean(
            {
                "artist_mbid": pick["artist_mbid"],
                "album_mbid": pick["album_mbid"],
                "song": {"recording": pick["recording"], "title": pick.get("title") or title}
                if what == "song" and pick.get("recording")
                else None,
                "profile_id": quality_profile_id,
                "search": search_now,
            }
        )
        t = await fb.post("/music/want", body)
        return {
            "added": clean(
                {
                    **title_line(t),
                    "album": pick.get("album"),
                    "song": pick.get("title") if what == "song" else None,
                    "year": pick.get("year"),
                }
            )
        }

    @mcp.tool(annotations=WRITE)
    async def search_for_title(
        title_id: Annotated[str, Field(description="Its library id")],
    ) -> dict[str, Any]:
        """Search the indexers for what a title is still missing, now."""
        job = await fb.post(f"/titles/{title_id}/search")
        return {"searching": True, "job": (job or {}).get("id")}

    @mcp.tool(annotations=WRITE)
    async def pause_download(
        download_id: Annotated[str, Field(description="From `downloads`")],
    ) -> dict[str, Any]:
        """Pause a download."""
        d = await fb.post(f"/downloads/{download_id}/pause")
        return {"paused": clean({"name": (d or {}).get("name"), "status": (d or {}).get("status")})}

    @mcp.tool(annotations=WRITE)
    async def resume_download(
        download_id: Annotated[str, Field(description="From `downloads`")],
    ) -> dict[str, Any]:
        """Resume a paused download."""
        d = await fb.post(f"/downloads/{download_id}/resume")
        return {
            "resumed": clean({"name": (d or {}).get("name"), "status": (d or {}).get("status")})
        }

    @mcp.tool(annotations=WRITE)
    async def approve_request(
        request_id: Annotated[str, Field(description="From `requests`")],
    ) -> dict[str, Any]:
        """Approve a friend's or family member's request: it's added and downloaded."""
        r = await fb.post(f"/requests/{request_id}/approve", {})
        return {
            "approved": clean(
                {"name": r.get("name"), "who": r.get("user"), "state": r.get("state")}
            )
        }

    @mcp.tool(annotations=WRITE)
    async def decline_request(
        request_id: Annotated[str, Field(description="From `requests`")],
        reason: Annotated[str | None, Field(description="Told to them; optional")] = None,
    ) -> dict[str, Any]:
        """Decline a request, optionally saying why."""
        r = await fb.post(f"/requests/{request_id}/decline", clean({"reason": reason}))
        return {
            "declined": clean(
                {"name": r.get("name"), "who": r.get("user"), "state": r.get("state")}
            )
        }

    more.register(mcp, fb)
    extra.register(mcp, fb)
    general.register(mcp, fb)
    follow.register(mcp, fb)
    holder["tools"] = plugins.register(mcp, fb)
    from fetchbox_mcp import basics

    basics.register(mcp, fb)
    from fetchbox_mcp import servers

    servers.mark_every_tool(mcp, fb)  # (last: every tool's answer)
    return mcp


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="fetchbox-mcp",
        description="Fetchbox for AI assistants (MCP). Needs FETCHBOX_URL and FETCHBOX_API_KEY.",
    )
    ap.add_argument("--url", default=os.environ.get("FETCHBOX_URL", "http://127.0.0.1:8787"),
                    help="Fetchbox's address (FETCHBOX_URL)")  # fmt: skip
    ap.add_argument("--http", action="store_true",
                    help="serve Streamable HTTP instead of stdio (at /mcp)")  # fmt: skip
    ap.add_argument("--host", default="127.0.0.1", help="with --http: the address to listen on")
    ap.add_argument("--port", type=int, default=8790, help="with --http: the port (8790)")
    ap.add_argument("--public-url",
                    help="serve people over the internet at this HTTPS address (behind a reverse "
                    "proxy): each signs in with their Fetchbox account; no API key")  # fmt: skip
    ap.add_argument("--state", default=str(Path.home() / ".fetchbox-mcp" / "state.json"),
                    help="with --public-url: where sign-ins are kept")  # fmt: skip
    ap.add_argument("--version", action="version", version=f"fetchbox-mcp {VERSION}")
    args = ap.parse_args(argv)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # (not a line per request)
    if args.public_url:
        from fetchbox_mcp.remote import build_remote, security

        if not args.public_url.startswith("https://") and "127.0.0.1" not in args.public_url:
            sys.exit("fetchbox-mcp: --public-url must be an https:// address")
        remote, _ = build_remote(args.url, args.public_url, state=Path(args.state))
        remote.run("streamable-http", host=args.host, port=args.port,
                   transport_security=security(args.public_url, args.port))  # fmt: skip
        return
    key = os.environ.get("FETCHBOX_API_KEY", "").strip()
    user = os.environ.get("FETCHBOX_USERNAME", "").strip()
    password = os.environ.get("FETCHBOX_PASSWORD", "")
    if not key and not (user and password):
        sys.exit(
            f"fetchbox-mcp: set FETCHBOX_API_KEY to an API key from Fetchbox ({KEYS}), "
            "or FETCHBOX_USERNAME and FETCHBOX_PASSWORD to sign in as a person"
        )
    server = build(
        Fetchbox(args.url, key or None, username=user or None, password=password or None)
    )
    if args.http:
        server.run("streamable-http", host=args.host, port=args.port)
    else:
        server.run()


if __name__ == "__main__":
    main()
