"""Explore: Add's and Explore's movies and shows as rows to browse, with a TMDB key or
without one.

With TMDB: a banner (this week's top few, with their wide pictures), then rows: trending
this week, more like the title added last, popular on each big streaming service in the
country (which service has what is JustWatch's data, through TMDB: said under the rows), in
cinemas (or on the air this week), coming soon, top rated; and genre tiles.

Without a key (the free sources Fetchbox uses then): shows from TVmaze's schedule (what had
new episodes this week, by how popular they are; on each streaming service; on the
country's TV), with its pictures; movies from Wikidata (first released lately, or coming,
the best known first), with their posters and first lines from Wikipedia. Only titles with
a TMDB id (Wikidata's) are listed: the ones Fetchbox can add.

Each type's lists are read in the background (at start, then again when they're old: an
hour with TMDB, a few without), so the page never waits on them after the first time;
what's in the library is marked on every call."""

from __future__ import annotations

import asyncio
import contextlib
import time
import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

import structlog
from pydantic import BaseModel, Field

from fetchbox.providers.metadata import MetadataError, TitleSummary
from fetchbox.providers.metadata.open import GENRES, OpenProvider
from fetchbox.providers.metadata.tmdb import TmdbProvider

if TYPE_CHECKING:
    from fetchbox.modules.discovery.service import DiscoveryService
    from fetchbox.modules.media.service import MediaService

log = structlog.get_logger(__name__)
KEEP_TMDB = 3600.0
KEEP_OPEN = {"series": 3 * 3600.0, "movie": 12 * 3600.0}
ROW_ITEMS = 20
MIN_ROW = 4  # a row with fewer isn't shown
HERO_ITEMS = 5
MAX_SERVICES = 7
OPEN_SHOWS = 150  # without a key: the most popular shows of the week looked up on Wikidata
OPEN_TILES = 10
WARM_AFTER = 20.0  # seconds after start
RETRY_AFTER = 5.0  # seconds before one failed list is asked for again
RETRY_EMPTY = 300.0  # seconds: a read that found nothing is tried again after
# The big streaming services as people name them, found by their names (TMDB's or TVmaze's)
# in the country ("Paramount Plus Premium", "HBO Max"); add-on channels and stores that
# only rent or sell are left out
SERVICES: list[tuple[str, str]] = [
    ("netflix", "Netflix"), ("amazon prime video", "Prime Video"), ("prime video", "Prime Video"),
    ("disney", "Disney+"), ("apple tv", "Apple TV+"), ("hbo max", "Max"), ("max", "Max"),
    ("paramount", "Paramount+"), ("hulu", "Hulu"), ("peacock", "Peacock"),
]  # fmt: skip
NOT_SERVICES = ("channel", "store", "with ads", "amazon video", "google play")


def service_name(name: str) -> str | None:
    """The streaming service a provider (or a TVmaze web channel) is, as people say it."""
    n = name.casefold()
    if any(x in n for x in NOT_SERVICES):
        return None
    for start, said in SERVICES:
        if n == start or n.startswith(start + " ") or (start != "max" and n.startswith(start)):
            return said
    return None


def region_of(language: str) -> str:
    """The country in TMDB's language setting ("en-GB": GB), else the US."""
    return language.split("-")[1] if "-" in language else "US"


def genre_id(name: str) -> int:
    """An id for a genre known by its name only (TVmaze's): the same every time."""
    return 1_000_000 + zlib.crc32(name.casefold().encode()) % 1_000_000


Video = Literal["movie", "series"]


class ExploreItem(TitleSummary):
    backdrop_url: str | None = Field(None, description="Its wide picture, when there's one")
    genre_ids: list[int] = Field(default_factory=list)
    title_id: str | None = Field(None, description="In the library already: its title")


class ExploreRow(BaseModel):
    key: str = Field(
        description="trending, because (more like a title you have), service (on a streaming "
        "service), now_playing, on_the_air, upcoming, top_rated, popular_week (without a "
        "key: shows with new episodes this week), new_releases (without a key: films out lately)"
    )
    service: str = Field("", description="service: its name (Netflix)")
    service_logo: str | None = None
    because: str = Field("", description="because: the title it's like")
    items: list[ExploreItem]


class ExploreGenre(BaseModel):
    id: int
    name: str
    backdrop_url: str | None = None


class ExploreOut(BaseModel):
    available: bool = Field(True, description="False: nothing to browse (none could be read)")
    source: str = Field("", description="tmdb, or open (TVmaze for shows, Wikidata for films)")
    region: str = Field("", description="The country the services' and TV rows are for (US)")
    hero: list[ExploreItem] = []
    rows: list[ExploreRow] = []
    genres: list[ExploreGenre] = []


@dataclass
class _Kept:
    at: float
    out: ExploreOut
    pool: dict[int, list[ExploreItem]] = field(default_factory=dict)  # keyless genres' titles


class Explore:
    def __init__(self, discovery: DiscoveryService, media: MediaService) -> None:
        self.discovery = discovery
        self.media = media
        self._kept: dict[tuple[str, ...], _Kept] = {}
        self._reading: dict[tuple[str, ...], asyncio.Task[_Kept]] = {}
        self._warming: asyncio.Task[None] | None = None
        self.today: Any = date.today  # tests: a fixed day

    # ---- what's read, kept and refreshed ------------------------------------------------------

    def _key(self, kind: Video, last: tuple[int, str] | None) -> tuple[str, ...]:
        p = self.discovery.provider()
        lang = self.discovery.config.current.tmdb.language
        source = "tmdb" if isinstance(p, TmdbProvider) else "open"
        # (the "because" row depends on the title added last: TMDB's only)
        return (kind, source, lang, str(last) if source == "tmdb" else "")

    def _keep(self, key: tuple[str, ...]) -> float:
        return KEEP_TMDB if key[1] == "tmdb" else KEEP_OPEN[key[0]]

    async def _kept_for(self, kind: Video, last: tuple[int, str] | None) -> _Kept:
        """The kept lists (read now the first time; old ones are given and read again in the
        background)."""
        key = self._key(kind, last)
        hit = self._kept.get(key)
        if hit is not None and time.monotonic() - hit.at < self._keep(key):
            return hit
        task = self._reading.get(key)
        if task is None or task.done():
            task = asyncio.create_task(self._read(kind, last), name=f"explore-{kind}")
            self._reading[key] = task
            task.add_done_callback(partial(self._store, key))
        if hit is not None:
            return hit  # (old: this time, while the new one is read)
        return await asyncio.shield(task)

    def _store(self, key: tuple[str, ...], task: asyncio.Task[_Kept]) -> None:
        if task.cancelled() or task.exception() is not None:
            if not task.cancelled():
                log.warning("explore.read_failed", kind=key[0], error=repr(task.exception()))
            return
        got = task.result()
        if got.out.rows:
            self._kept = {k: v for k, v in self._kept.items() if k[:3] != key[:3]}
            self._kept[key] = got
        elif key not in self._kept:  # nothing read (offline): tried again in a few minutes
            got.at = time.monotonic() - self._keep(key) + RETRY_EMPTY
            self._kept[key] = got
        # (an empty read doesn't replace one that had something)

    def warm(self) -> None:
        """Read both types' lists in the background (at start), so the first visit is quick."""

        async def go() -> None:
            await asyncio.sleep(WARM_AFTER)  # (start-up's own work first)

            async def one(kind: Video) -> None:
                with contextlib.suppress(Exception):
                    _, last = await self._owned(kind)
                    await self._kept_for(kind, last)

            await asyncio.gather(one("movie"), one("series"))

        if self._warming is None or self._warming.done():
            self._warming = asyncio.create_task(go(), name="explore-warm")

    async def stop(self) -> None:
        for t in [*self._reading.values(), *([self._warming] if self._warming else [])]:
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    async def _owned(self, kind: Video) -> tuple[dict[int, str], tuple[int, str] | None]:
        """The library's titles of this type by TMDB id, and the one added last (id, name)."""
        titles = [t for t in await self.media.all_titles() if t.kind == kind and t.tmdb_id]
        last = max(titles, key=lambda t: t.added_at, default=None)
        return {int(t.tmdb_id): t.id for t in titles if t.tmdb_id}, (
            (int(last.tmdb_id), last.name) if last and last.tmdb_id else None
        )

    # ---- the API's ----------------------------------------------------------------------------

    async def get(self, kind: Video) -> ExploreOut:
        owned, last = await self._owned(kind)
        kept = await self._kept_for(kind, last)
        out = kept.out.model_copy(deep=True)
        for item in [*out.hero, *(i for r in out.rows for i in r.items)]:
            item.title_id = owned.get(item.tmdb_id)
        for r in out.rows:  # (more like what you have: not what you have)
            if r.key == "because":
                r.items = [i for i in r.items if i.title_id is None]
        out.rows = [r for r in out.rows if len(r.items) >= MIN_ROW]
        out.available = bool(out.rows)
        return out

    async def genre(self, kind: Video, genre: int) -> list[ExploreItem]:
        owned, last = await self._owned(kind)
        p = self.discovery.provider()
        if isinstance(p, TmdbProvider):
            what = "movie" if kind == "movie" else "tv"
            known = {"sort_by": "popularity.desc", "vote_count.gte": 50}
            items = await self._tmdb_list(p, kind, f"/discover/{what}", with_genres=genre, **known)
        else:
            items = [i.model_copy() for i in (await self._kept_for(kind, last)).pool.get(genre, [])]
        for i in items:
            i.title_id = owned.get(i.tmdb_id)
        return items

    async def _read(self, kind: Video, last: tuple[int, str] | None) -> _Kept:
        p = self.discovery.provider()
        if isinstance(p, TmdbProvider):
            return _Kept(time.monotonic(), await self._read_tmdb(p, kind, last))
        if isinstance(p, OpenProvider):
            return await self._read_open(p, kind)
        return _Kept(time.monotonic(), ExploreOut(available=False))

    # ---- with TMDB ----------------------------------------------------------------------------

    @staticmethod
    async def _tmdb_list(
        tmdb: TmdbProvider, kind: Video, path: str, **params: Any
    ) -> list[ExploreItem]:
        try:
            got = await tmdb.browse(kind, path, **params)
        except MetadataError as exc:
            log.info("explore.list_failed", path=path, error=exc.message)
            return []
        return [
            ExploreItem(**s.model_dump(), backdrop_url=b, genre_ids=g)
            for s, b, g in got
            if s.poster_url
        ][:ROW_ITEMS]

    async def _read_tmdb(
        self, tmdb: TmdbProvider, kind: Video, last: tuple[int, str] | None
    ) -> ExploreOut:
        what = "movie" if kind == "movie" else "tv"
        region = region_of(self.discovery.config.current.tmdb.language)
        try:
            services = await tmdb.watch_providers(kind, region)
        except MetadataError:
            services = []
        chosen: list[dict[str, Any]] = []
        for s in sorted(services, key=lambda s: s["order"]):
            # (2, 3, 10: Apple's, Google's and Amazon's stores, whatever they're called)
            name = None if s["id"] in (2, 3, 10) else service_name(s["name"])
            if name and all(c["name"] != name for c in chosen):
                chosen.append({**s, "name": name})
        chosen = chosen[:MAX_SERVICES]
        L = self._tmdb_list
        stream = {"watch_region": region, "with_watch_monetization_types": "flatrate",
                  "sort_by": "popularity.desc"}  # fmt: skip
        jobs: dict[str, Any] = {
            "trending": L(tmdb, kind, f"/trending/{what}/week"),
            **({"because": L(tmdb, kind, f"/{what}/{last[0]}/recommendations")} if last else {}),
            **{f"service:{c['id']}": L(tmdb, kind, f"/discover/{what}",
                                         with_watch_providers=c["id"], **stream)
               for c in chosen},
            **({"now_playing": L(tmdb, kind, "/movie/now_playing", region=region),
                "upcoming": L(tmdb, kind, "/movie/upcoming", region=region)}
               if kind == "movie" else {"on_the_air": L(tmdb, kind, "/tv/on_the_air")}),
            "top_rated": L(tmdb, kind, f"/{what}/top_rated"),
        }  # fmt: skip
        got = dict(zip(jobs, await asyncio.gather(*jobs.values()), strict=True))
        rows: list[ExploreRow] = []
        for k, items in got.items():
            if k.startswith("service:"):
                c = next(c for c in chosen if f"service:{c['id']}" == k)
                rows.append(ExploreRow(key="service", service=c["name"], service_logo=c["logo"],
                                       items=items))  # fmt: skip
            else:
                rows.append(ExploreRow(key=k, because=last[1] if k == "because" and last else "",
                                       items=items))  # fmt: skip
        hero = [i for i in got.get("trending") or [] if i.backdrop_url][:HERO_ITEMS]
        try:
            names = await tmdb.genres(kind)
        except MetadataError:
            names = {}
        return ExploreOut(source="tmdb", region=region, hero=hero, rows=rows,
                          genres=_tiles(names, [i for r in rows for i in r.items]))  # fmt: skip

    # ---- without a key ------------------------------------------------------------------------

    async def _read_open(self, p: OpenProvider, kind: Video) -> _Kept:
        region = region_of(self.discovery.config.current.tmdb.language)
        today = self.today()
        if kind == "movie":
            # (one after another: Wikidata answers each better alone)
            new = await _films(p, today - timedelta(days=120), today)
            soon = await _films(p, today + timedelta(days=1), today + timedelta(days=150))
            year = await _films(p, today - timedelta(days=480), today - timedelta(days=121))
            rows = [
                ExploreRow(key="new_releases", items=new),
                ExploreRow(key="upcoming", items=soon),
                ExploreRow(key="past_year", items=year),
            ]
            # genre tiles: each with a poster (films have no wide pictures here)
            films: dict[int, list[ExploreItem]] = {}
            for i in [*new, *year, *soon]:
                for g in i.genre_ids:
                    if all(x.tmdb_id != i.tmdb_id for x in films.get(g, [])):
                        films.setdefault(g, []).append(i)
            names = {genre_id(n): n for _, n in GENRES}
            used: set[int] = set()
            genres: list[ExploreGenre] = []
            for g in sorted(films, key=lambda g: -len(films[g])):
                pic = next((i for i in films[g] if i.tmdb_id not in used), None)
                if pic is None or len(films[g]) < MIN_ROW or g not in names:
                    continue
                used.add(pic.tmdb_id)
                genres.append(ExploreGenre(id=g, name=names[g], backdrop_url=pic.poster_url))
            out = ExploreOut(source="open", region=region, hero=new[:HERO_ITEMS], rows=rows,
                             genres=genres[:OPEN_TILES])  # fmt: skip
            return _Kept(time.monotonic(), out, films)
        week = [today - timedelta(days=n) for n in range(7)]
        web = await p.schedule_shows(week, web=True)
        tv = await p.schedule_shows(week, web=False, country=region)
        popular = sorted([*web, *tv], key=lambda s: -(s.get("weight") or 0))
        popular = list({s["id"]: s for s in popular}.values())
        # the most popular, and each streaming service's own top ones (for their rows)
        per_service: dict[str, int] = {}
        chosen = []
        for n, s in enumerate(popular):
            service = service_name((s.get("webChannel") or {}).get("name") or "")
            if n < OPEN_SHOWS or (service and per_service.get(service, 0) < ROW_ITEMS):
                chosen.append(s)
                if service:
                    per_service[service] = per_service.get(service, 0) + 1
        popular = chosen
        try:
            tmdb_ids = await p.shows_tmdb(popular)
        except MetadataError:
            tmdb_ids = {}
        known = [s for s in popular if s["id"] in tmdb_ids and s.get("image")]

        def item(s: dict[str, Any]) -> ExploreItem:
            summary = p.show_summary(s, tmdb_ids[s["id"]])
            return ExploreItem(**summary.model_dump(),
                               genre_ids=[genre_id(g) for g in s.get("genres") or []])  # fmt: skip

        items = {s["id"]: item(s) for s in known}
        # wide pictures: the banner's and the genre tiles' (TVmaze's backgrounds)
        tiles: dict[str, dict[str, Any]] = {}
        for s in known:
            for g in s.get("genres") or []:
                if (
                    g not in tiles
                    and len(tiles) < OPEN_TILES
                    and s["id"] not in [t["id"] for t in tiles.values()]
                ):
                    tiles[g] = s
        for s in [*known[:HERO_ITEMS], *tiles.values()]:
            if items[s["id"]].backdrop_url is None:
                items[s["id"]].backdrop_url = await p.show_background(s["id"])
        hero = [items[s["id"]] for s in known if items[s["id"]].backdrop_url][:HERO_ITEMS]
        rows = [ExploreRow(key="popular_week", items=[items[s["id"]] for s in known][:ROW_ITEMS])]
        by_service: dict[str, list[ExploreItem]] = {}
        for s in known:
            name = service_name((s.get("webChannel") or {}).get("name") or "")
            if name:
                by_service.setdefault(name, []).append(items[s["id"]])
        for name, its in sorted(by_service.items(), key=lambda x: -len(x[1]))[:MAX_SERVICES]:
            rows.append(ExploreRow(key="service", service=name, items=its[:ROW_ITEMS]))
        on_tv = [items[s["id"]] for s in known if s.get("network") and not s.get("webChannel")]
        rows.append(ExploreRow(key="on_the_air", items=on_tv[:ROW_ITEMS]))
        pool: dict[int, list[ExploreItem]] = {}
        for s in known:
            for g in s.get("genres") or []:
                pool.setdefault(genre_id(g), []).append(items[s["id"]])
        genres = [
            ExploreGenre(id=genre_id(g), name=g,
                         backdrop_url=items[s["id"]].backdrop_url or items[s["id"]].poster_url)
            for g, s in tiles.items()
            if len(pool.get(genre_id(g), [])) >= MIN_ROW
        ]  # fmt: skip
        out = ExploreOut(source="open", region=region, hero=hero, rows=rows, genres=genres)
        return _Kept(time.monotonic(), out, pool)


async def _films(p: OpenProvider, start: date, end: date) -> list[ExploreItem]:
    got: list[tuple[TitleSummary, list[str]]] = []
    for attempt in range(2):  # (Wikidata's query service sometimes gives up on one)
        try:
            got = await p.films_between(start, end)
            break
        except MetadataError as exc:
            log.warning("explore.films_failed", error=exc.message, attempt=attempt + 1)
            await asyncio.sleep(RETRY_AFTER)
    return [
        ExploreItem(**s.model_dump(), genre_ids=[genre_id(g) for g in gs])
        for s, gs in got
        if s.poster_url
    ][:ROW_ITEMS]


def _tiles(names: dict[int, str], pool: list[ExploreItem]) -> list[ExploreGenre]:
    """Genre tiles, the commonest first, each with a wide picture from the rows (one not
    used by another tile)."""
    seen: set[int] = set()
    pics = [i for i in pool if i.backdrop_url]
    counts = {g: sum(g in i.genre_ids for i in pics) for g in names}
    out: list[ExploreGenre] = []
    for gid in sorted(names, key=lambda g: -counts[g]):
        pic = next((i for i in pics if gid in i.genre_ids and i.tmdb_id not in seen), None)
        if pic is None:
            continue
        seen.add(pic.tmdb_id)
        out.append(ExploreGenre(id=gid, name=names[gid], backdrop_url=pic.backdrop_url))
    return out
