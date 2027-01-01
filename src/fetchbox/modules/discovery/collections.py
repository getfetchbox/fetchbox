"""Complete your collections, for the Add page: what you've started and not finished.

- Movies: film series (TMDB collections) you have some of: "Harry Potter: 5 of 7", with the
  released parts you don't have. Which collection each film is in is looked up once per
  film, in the background (kept in the data folder), so the page never waits on TMDB: until
  that's done it says it's still checking.
- Shows: seasons out that you don't have (none of their episodes wanted or here).
- Music: an artist's released studio albums you don't have (not wanted, not here).

What a media server (Plex, Jellyfin, Emby) has counts as had, never missing: films by their
TMDB id (a series started only there shows too), albums by MusicBrainz id or artist and
name. A show it has isn't offered: it says only the show, not which seasons.

Nearest to complete first.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select

from fetchbox.core.db import Database
from fetchbox.providers.media_servers import album_key
from fetchbox.providers.metadata import TitleSummary
from fetchbox.providers.metadata.tmdb import TmdbProvider

log = structlog.get_logger(__name__)

AT_ONCE = 6  # TMDB lookups at a time
PARTS_KEEP = 24 * 3600.0  # a collection's parts, read again after
SAVE_EVERY = 25  # films looked up between saves of what's known
Kind = Literal["movie", "series", "music"]


class MissingOut(BaseModel):
    name: str
    year: int | None = None
    poster_url: str | None = None
    tmdb_id: int | None = Field(None, description="Movies: to add it")
    season: int | None = Field(None, description="Shows: the season (PATCH its season)")
    wanted_id: str | None = Field(None, description="Music: the album's (PATCH /wanted/<id>)")
    mbid: str | None = Field(None, description="Music: the album's MusicBrainz release group")


class CollectionOut(BaseModel):
    key: str
    kind: Kind
    name: str = Field(description="\"Harry Potter Collection\", a show's or an artist's name")
    poster_url: str | None = None
    have: int = Field(description="How many of it are here (or wanted), or on a media server")
    on_server: int = Field(
        0,
        description="Of those, how many only a media server has (Plex, "
        "Jellyfin, Emby): not in Fetchbox",
    )
    total: int = Field(description="How many are out")
    collection_id: int | None = Field(None, description="Movies: its TMDB collection")
    title_id: str | None = Field(None, description="Shows and music: its library id")
    missing: list[MissingOut]


class CollectionsOut(BaseModel):
    kind: Kind
    reading: bool = Field(description="Still finding which collections your films are in")
    needs_key: bool = Field(False, description="Movies need a TMDB key")
    server: str | None = Field(
        None,
        description='The media server\'s name ("Plex") when '
        "one counted: what it has is had, never missing",
    )
    items: list[CollectionOut]


def _released(s: TitleSummary, today: date) -> bool:
    day = getattr(s, "released", None)
    if day:
        return str(day)[:10] <= today.isoformat()
    return bool(s.year and s.year <= today.year)


class Collections:
    def __init__(self, db: Database, discovery: Any, data_dir: Path) -> None:
        self.db = db
        self.discovery = discovery
        self.file = data_dir / "collections.json"
        self._of: dict[str, int] = {}  # movie TMDB id -> its collection (0: none)
        self._parts: dict[int, tuple[float, str, list[TitleSummary]]] = {}
        self._task: asyncio.Task[None] | None = None
        # (kind) -> (its name, the ids it has: "tmdb://603"): what a media server has counts
        # as had. Set once the media servers are (app.py); a server down: nothing counted
        self.on_server: Callable[[str], Awaitable[tuple[str, set[str]]]] | None = None
        # (its name, every album it has: "mbid://…" and album_key's "name://…")
        self.albums_on_server: Callable[[], Awaitable[tuple[str, set[str]]]] | None = None
        with contextlib.suppress(OSError, ValueError):
            self._of = {str(k): int(v) for k, v in json.loads(self.file.read_text()).items()}

    # ---- movies -------------------------------------------------------------------------

    def _save(self) -> None:
        with contextlib.suppress(OSError):
            self.file.write_text(json.dumps(self._of))

    @property
    def reading(self) -> bool:
        return self._task is not None and not self._task.done()

    async def _fill(self, provider: TmdbProvider, films: list[int], cids: list[int]) -> None:
        """Look up the films' collections, then the collections' parts (in the background)."""
        gate = asyncio.Semaphore(AT_ONCE)
        done = 0

        async def one(tmdb_id: int) -> None:
            nonlocal done
            async with gate:
                try:
                    self._of[str(tmdb_id)] = int(await provider.collection_of(tmdb_id) or 0)
                except Exception as exc:  # (asked again next time)
                    log.info("collections.lookup_failed", tmdb_id=tmdb_id, error=repr(exc))
                    return
            done += 1
            if done % SAVE_EVERY == 0:
                self._save()

        await asyncio.gather(*(one(f) for f in films))
        self._save()
        wanted = set(cids) | {c for c in self._of.values() if c}
        await asyncio.gather(*(self._read_parts(provider, c, gate) for c in wanted))

    async def _read_parts(self, provider: TmdbProvider, cid: int, gate: asyncio.Semaphore) -> None:
        hit = self._parts.get(cid)
        if hit and time.monotonic() - hit[0] < PARTS_KEEP:
            return
        async with gate:
            try:
                name, parts = await provider.collection(cid)
            except Exception as exc:
                log.info("collections.parts_failed", collection=cid, error=repr(exc))
                return
        self._parts[cid] = (time.monotonic(), name, parts)

    async def movies(
        self,
        owned: dict[int, str],
        on_server: frozenset[int] = frozenset(),
        server: str | None = None,
    ) -> CollectionsOut:
        """``owned``: Fetchbox's films (TMDB id -> its id); ``on_server``: the TMDB ids a media
        server has. Either counts as had: a series started on Plex shows too."""
        provider = self.discovery.provider()
        if not isinstance(provider, TmdbProvider):
            return CollectionsOut(kind="movie", reading=False, needs_key=True, items=[])
        had = set(owned) | set(on_server)
        unknown = [t for t in had if str(t) not in self._of]
        cids = {self._of[str(t)] for t in had if self._of.get(str(t))}
        stale = [c for c in cids if not (c in self._parts
                 and time.monotonic() - self._parts[c][0] < PARTS_KEEP)]  # fmt: skip
        if (unknown or stale) and not self.reading:
            self._task = asyncio.create_task(self._fill(provider, unknown, stale),
                                             name="collections-fill")  # fmt: skip
        today = date.today()
        items = []
        for cid in cids:
            hit = self._parts.get(cid)
            if hit is None:
                continue
            _, name, parts = hit
            out = [p for p in parts if _released(p, today)]
            have = [p for p in out if p.tmdb_id in had]
            missing = [p for p in out if p.tmdb_id not in had]
            if not have or not missing:
                continue
            items.append(CollectionOut(
                key=f"movie:{cid}", kind="movie", name=name, collection_id=cid,
                poster_url=(have[0].poster_url or out[0].poster_url), have=len(have),
                on_server=sum(1 for p in have if p.tmdb_id not in owned), total=len(out),
                missing=[MissingOut(name=p.name, year=p.year, poster_url=p.poster_url,
                                    tmdb_id=p.tmdb_id) for p in missing],
            ))  # fmt: skip
        return CollectionsOut(
            kind="movie",
            reading=self.reading,
            items=_nearest(items),
            server=server if on_server else None,
        )

    # ---- shows and music -----------------------------------------------------------------

    async def shows(self) -> CollectionsOut:
        from fetchbox.modules.media.models import Episode, Season, Title, WantedItem
        from fetchbox.modules.media.service import poster_of

        today = date.today()
        async with self.db.sessionmaker() as s:
            rows = (await s.execute(
                select(Title, Season, Episode, WantedItem)
                .join(Season, Season.title_id == Title.id)
                .join(Episode, Episode.season_id == Season.id)
                .outerjoin(WantedItem, WantedItem.episode_id == Episode.id)
                .where(Title.kind == "series", Season.number > 0)
            )).all()  # fmt: skip
        shows: dict[str, dict[str, Any]] = {}
        for title, season, ep, w in rows:
            if ep.air_date is None or ep.air_date > today:
                continue
            show = shows.setdefault(title.id, {"title": title, "seasons": {}})
            got = show["seasons"].setdefault(season.number, False)
            here = w is not None and (w.monitored or w.state == "acquired")
            show["seasons"][season.number] = got or here
        # A show a media server has: which of its seasons it has isn't known (it says only the
        # show), so it isn't offered: nothing it may well have is called missing
        _, on_server = await self._server("series")
        items = []
        for tid, show in shows.items():
            if show["title"].tmdb_id is not None and int(show["title"].tmdb_id) in on_server:
                continue
            seasons = show["seasons"]
            have = [n for n, h in seasons.items() if h]
            missing = sorted(n for n, h in seasons.items() if not h)
            if not have or not missing:
                continue
            t = show["title"]
            items.append(CollectionOut(
                key=f"series:{tid}", kind="series", name=t.name, title_id=tid,
                poster_url=poster_of(t.meta), have=len(have), total=len(seasons),
                missing=[MissingOut(name=f"Season {n}", season=n) for n in missing],
            ))  # fmt: skip
        return CollectionsOut(kind="series", reading=False, items=_nearest(items))

    async def artists(self) -> CollectionsOut:
        from fetchbox.modules.media.models import Album, Title, WantedItem
        from fetchbox.modules.media.service import poster_of

        today = date.today()
        async with self.db.sessionmaker() as s:
            rows = (await s.execute(
                select(Title, Album, WantedItem)
                .join(Album, Album.title_id == Title.id)
                .outerjoin(WantedItem, WantedItem.album_id == Album.id)
                .where(Title.kind == "music", Album.kind == "album")
            )).all()  # fmt: skip
        server, albums = None, set[str]()
        if self.albums_on_server is not None:
            try:
                server, albums = await self.albums_on_server()
            except Exception as exc:  # (a server down: the row still shows, nothing counted)
                log.info("collections.server_failed", error=repr(exc))
        artists: dict[str, dict[str, Any]] = {}
        for title, album, w in rows:
            if album.secondary_types or album.release_date is None or album.release_date > today:
                continue  # (live, compilations, not out yet: not "missing")
            if w is not None and w.version_id is not None:
                continue  # (an extra version's item)
            a = artists.setdefault(title.id, {"title": title, "have": [], "missing": [],
                                              "on_server": 0})  # fmt: skip
            if w is not None and (w.monitored or w.state == "acquired"):
                a["have"].append(album)
            elif albums and ({f"mbid://{album.mbid}", f"mbid://{album.edition_mbid}",
                              album_key(title.name, album.name)} & albums):  # fmt: skip
                a["have"].append(album)
                a["on_server"] += 1
            else:
                a["missing"].append((album, w))
        items = []
        for tid, a in artists.items():
            if not a["have"] or not a["missing"]:
                continue
            t = a["title"]
            missing = sorted(a["missing"], key=lambda x: x[0].release_date or date.min)
            items.append(CollectionOut(
                key=f"music:{tid}", kind="music", name=t.name, title_id=tid,
                poster_url=poster_of(t.meta), have=len(a["have"]), on_server=a["on_server"],
                total=len(a["have"]) + len(a["missing"]),
                missing=[MissingOut(name=al.name, year=al.release_date.year if al.release_date
                                    else None, poster_url=(al.meta or {}).get("cover"),
                                    wanted_id=w.id if w is not None else None,
                                    mbid=al.mbid or None)
                         for al, w in missing],
            ))  # fmt: skip
        counted = any(i.on_server for i in items)
        return CollectionsOut(
            kind="music",
            reading=False,
            items=_nearest(items),
            server=(server or None) if counted else None,
        )

    async def get(self, kind: Kind) -> CollectionsOut:
        if kind == "series":
            return await self.shows()
        if kind == "music":
            return await self.artists()
        from fetchbox.modules.media.models import Title

        async with self.db.sessionmaker() as s:
            films = (await s.execute(
                select(Title).where(Title.kind == "movie", Title.tmdb_id.is_not(None))
            )).scalars()  # fmt: skip
            owned = {int(t.tmdb_id): t.id for t in films if t.tmdb_id is not None}
        server, ids = await self._server("movie")
        return await self.movies(owned, ids, server)

    async def _server(self, kind: str) -> tuple[str | None, frozenset[int]]:
        """(its name, the TMDB ids) of what the media servers have; nothing when there's none
        or it doesn't answer (then nothing is counted, as before)."""
        if self.on_server is None:
            return None, frozenset()
        try:
            app, ids = await self.on_server(kind)
        except Exception as exc:  # (a server down: the row still shows)
            log.info("collections.server_failed", error=repr(exc))
            return None, frozenset()
        got = frozenset(int(x[7:]) for x in ids if x.startswith("tmdb://") and x[7:].isdigit())
        return (app or None) if got else None, got

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task


def _nearest(items: list[CollectionOut]) -> list[CollectionOut]:
    """Nearest to complete first (the share that's here), then the most there, then name."""
    return sorted(items, key=lambda c: (-(c.have / c.total), -c.have, c.name.casefold()))
