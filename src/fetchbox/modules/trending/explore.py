"""Explore: Add's and Explore's movies and shows as rows to browse, with a TMDB key or
without one.

With TMDB: a banner (this week's top few, with their wide pictures), then rows: trending
this week, more like what you watched or added lately and what's missing from your series
(personal.py: per person, not kept here), popular on each big streaming service in the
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
import json
import os
import time
import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import parse_qs, urlsplit

import structlog
from pydantic import BaseModel, Field

from fetchbox.modules.trending.personal import Personal, Who
from fetchbox.providers.metadata import MetadataError, PersonCredit, PersonDetail, TitleSummary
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
KEEP_PERSON = 6 * 3600.0  # s: a person's page, kept
MAX_PEOPLE = 200
PERSON_ROW_ITEMS = 80
TRAILER_WAIT = 20.0  # s: the banner's trailers looked up (when kept lists are read)
MAX_SERVICES = 7
OPEN_SHOWS = 150  # without a key: the most popular shows of the week looked up on Wikidata
OPEN_TILES = 10
WARM_AFTER = 20.0  # seconds after start
RETRY_AFTER = 5.0  # seconds before one failed list is asked for again
RETRY_EMPTY = 300.0  # seconds: a read that found nothing is tried again after
SETTLE_WAIT = 180.0  # s: the most a poster's check waits for the keyless lists' read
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


# Moods: genres that fit one, and genres that don't (by their English names; TMDB's by id,
# as its names are in the chosen language). A title is in a mood with any of the first and
# none of the second (TMDB's discover can ask just that: with any, without all). Cozy needs
# a family or children's genre: animation alone is no sign (animated Batman, Akira); mind
# bending keeps out the action and adventure blockbusters sci-fi is mostly made of
MOODS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "cozy": (("family", "kids", "children"), ("horror", "thriller", "crime", "war", "action")),
    "funny": (("comedy",), ("horror", "war")),
    "romantic": (("romance",), ("horror", "war", "thriller", "crime")),
    "thrilling": (("thriller", "action", "espionage"),
                  ("animation", "family", "kids", "children", "comedy", "documentary")),
    "spooky": (("horror", "supernatural"), ("comedy", "family", "kids", "children", "animation")),
    "mind_bending": (("science fiction", "mystery"),
                     ("animation", "family", "kids", "children", "comedy", "action",
                      "adventure", "fantasy")),
    "epic": (("adventure", "fantasy", "war"),
             ("comedy", "animation", "kids", "children", "family", "documentary", "horror")),
    "true_stories": (("documentary", "history"), ("animation",)),
}  # fmt: skip
TMDB_GENRES: dict[str, dict[str, tuple[int, ...]]] = {
    "movie": {"action": (28,), "adventure": (12,), "animation": (16,), "comedy": (35,),
              "crime": (80,), "documentary": (99,), "family": (10751,), "fantasy": (14,),
              "history": (36,), "horror": (27,), "mystery": (9648,), "romance": (10749,),
              "science fiction": (878,), "thriller": (53,), "war": (10752,)},
    "series": {"action": (10759,), "adventure": (10759,), "animation": (16,), "comedy": (35,),
               "crime": (80,), "documentary": (99,), "family": (10751,), "kids": (10762,),
               "mystery": (9648,), "science fiction": (10765,), "fantasy": (10765,),
               "war": (10768,)},
}  # fmt: skip


def mood_genres(kind: str, mood: str) -> tuple[set[int], set[int]]:
    """A mood's TMDB genre ids for the type: those in it, those kept out (never one that's
    in it too: shows' Sci-Fi & Fantasy is one genre, in mind bending for its sci-fi)."""
    ids = TMDB_GENRES["movie" if kind == "movie" else "series"]
    inc, exc = MOODS[mood]
    yes = {i for g in inc for i in ids.get(g, ())}
    return yes, {i for g in exc for i in ids.get(g, ())} - yes


def in_mood(mood: str, genres: list[str]) -> bool:
    """A title (its genres' names, any language's English ones) fits the mood."""
    names = [g.casefold().replace("-", " ") for g in genres]
    inc, exc = MOODS[mood]
    return any(w in n for n in names for w in inc) and not any(w in n for n in names for w in exc)


# Genre tiles' pictures: a gentle genre's never shows a title also in one of these (an
# animated Batman for Animation, a thriller with a love story for Romance)
CLASH: dict[str, tuple[str, ...]] = {
    "family": ("horror", "thriller", "crime", "war"),
    "kids": ("horror", "thriller", "crime", "war"),
    "children": ("horror", "thriller", "crime", "war"),
    "animation": ("horror", "thriller", "crime", "war"),
    "comedy": ("horror", "war"),
    "romance": ("horror", "war", "thriller", "crime"),
}


def clash_ids(kind: str, gid: int, name: str = "") -> set[int]:
    """The genres a genre tile's picture mustn't be in too: TMDB's ids for the type, or
    (a genre known by its name only) those names' ids."""
    if gid < 1_000_000:
        ids = TMDB_GENRES["movie" if kind == "movie" else "series"]
        words = {w for g, v in ids.items() if gid in v for w in CLASH.get(g, ())}
        return {i for w in words for i in ids.get(w, ())} - {gid}
    return {genre_id(w) for w in CLASH.get(name.casefold(), ())}


def tile_fit(gid: int, ids: list[int], clash: set[int]) -> tuple[bool, int, int]:
    """How well a title shows a genre's tile (lower: better): not in a clashing genre, the
    genre its first (its main one), then the fewest genres (only that genre, best)."""
    return (bool(clash & set(ids)), ids.index(gid) if gid in ids else len(ids), len(ids))


def region_of(language: str, region: str | None = None) -> str:
    """The country chosen (Settings > Metadata), else the one in TMDB's language setting
    ("en-GB": GB), else the US."""
    if region:
        return region
    return language.split("-")[1] if "-" in language else "US"


def genre_id(name: str) -> int:
    """An id for a genre known by its name only (TVmaze's): the same every time."""
    return 1_000_000 + zlib.crc32(name.casefold().encode()) % 1_000_000


Video = Literal["movie", "series"]


class ExploreItem(TitleSummary):
    backdrop_url: str | None = Field(None, description="Its wide picture, when there's one")
    genre_ids: list[int] = Field(default_factory=list)
    title_id: str | None = Field(None, description="In the library already: its title")
    has_trailer: bool | None = Field(
        None,
        description="The banner's titles (and the same titles in the rows): whether it has a "
        "trailer to play (YouTube); null: not looked up, or the lookup failed",
    )


class PersonItem(ExploreItem):
    part: str | None = Field(None, description="Acting: who they played")


class ExploreRow(BaseModel):
    key: str = Field(
        description="trending, because (more like a title watched or added lately), complete "
        "(missing from the film series, or the shows' sequels and spin-offs, in the library), "
        "service (on a streaming "
        "service), now_playing, on_the_air, upcoming, top_rated, popular_week (without a "
        "key: shows with new episodes this week), new_releases (without a key: films out lately)"
    )
    service: str = Field("", description="service: its name (Netflix)")
    service_logo: str | None = None
    because: str = Field("", description="because: the title it's like")
    watched: bool = Field(False, description="because: a title watched lately (else: added)")
    items: list[ExploreItem]


class PersonRow(ExploreRow):
    items: list[PersonItem]  # type: ignore[assignment]


class ExploreGenre(BaseModel):
    id: int
    name: str
    backdrop_url: str | None = None
    mood: str = Field("", description="A mood tile: which (cozy, funny, ...; named by the page)")


class ExploreOut(BaseModel):
    available: bool = Field(True, description="False: nothing to browse (none could be read)")
    source: str = Field("", description="tmdb, or open (TVmaze for shows, Wikidata for films)")
    region: str = Field("", description="The country the services' and TV rows are for (US)")
    hero: list[ExploreItem] = []
    rows: list[ExploreRow] = []
    genres: list[ExploreGenre] = []
    moods: list[ExploreGenre] = Field([], description="Mood tiles (cozy, funny, ...)")


class PersonInfo(BaseModel):
    tmdb_id: int
    name: str
    photo_url: str | None = None
    biography: str = ""
    birthday: date | None = None
    deathday: date | None = None
    place_of_birth: str | None = None
    known_for: str | None = Field(None, description="TMDB's department: Acting, Directing…")
    imdb_id: str | None = None
    wikidata_id: str | None = Field(None, description="Their Wikidata item (Q76364)")


class PersonOut(ExploreOut):
    """Someone's page: who they are; a banner of what they're best known for; rows of what's
    in the library with them, then what they acted in, directed, created (movies and shows
    together, newest first: the coming ones included)."""

    person: PersonInfo | None = None
    rows: list[PersonRow] = []  # type: ignore[assignment]
    hero: list[PersonItem] = []  # type: ignore[assignment]


@dataclass
class _Kept:
    at: float
    out: ExploreOut
    pool: dict[int, list[ExploreItem]] = field(default_factory=dict)  # keyless genres' titles
    moods: dict[str, list[ExploreItem]] = field(default_factory=dict)  # keyless moods' titles
    partial: bool = False  # some of the lists, while the rest are read


class Explore:
    def __init__(self, discovery: DiscoveryService, media: MediaService) -> None:
        self.discovery = discovery
        self.media = media
        self._kept: dict[tuple[str, ...], _Kept] = {}
        self._reading: dict[tuple[str, ...], asyncio.Task[_Kept]] = {}
        self._warming: asyncio.Task[None] | None = None
        self._marking: set[asyncio.Task[None]] = set()  # the banners' trailers, looked up
        self.today: Any = date.today  # tests: a fixed day
        self._people: dict[tuple[int, str], tuple[float, PersonOut]] = {}
        self.personal: Personal | None = None  # (the rows for you; tests: none, or a fake)
        # where the lists are saved, so a restart shows them at once (read again in the
        # background when they're old) rather than asking Wikidata or TMDB first; None: not
        self.data_dir: Path | None = None
        self._loaded: set[tuple[str, ...]] = set()
        self._shown: dict[tuple[str, ...], asyncio.Event] = {}  # (some lists read: shown)

    # ---- what's read, kept and refreshed ------------------------------------------------------

    def _key(self, kind: Video) -> tuple[str, ...]:
        p = self.discovery.provider()
        lang = self.discovery.config.current.tmdb.language
        source = "tmdb" if isinstance(p, TmdbProvider) else "open"
        chosen = self.discovery.config.current.tmdb.region  # (none chosen: as before)
        return (kind, source, lang, chosen) if chosen else (kind, source, lang)

    def _region(self) -> str:
        tmdb = self.discovery.config.current.tmdb
        return region_of(tmdb.language, tmdb.region)

    def _keep(self, key: tuple[str, ...]) -> float:
        return KEEP_TMDB if key[1] == "tmdb" else KEEP_OPEN[key[0]]

    async def _kept_for(self, kind: Video) -> _Kept:
        """The kept lists (read now the first time; old ones are given and read again in the
        background)."""
        key = self._key(kind)
        if key not in self._kept and key not in self._loaded:
            self._loaded.add(key)
            if (saved := self._load(key)) is not None:
                self._kept[key] = saved
        hit = self._kept.get(key)
        if hit is not None and time.monotonic() - hit.at < self._keep(key):
            return hit
        task = self._reading.get(key)
        if task is None or task.done():
            task = asyncio.create_task(self._read(kind), name=f"explore-{kind}")
            self._reading[key] = task
            task.add_done_callback(partial(self._store, key))
        if hit is not None:
            return hit  # (old: this time, while the new one is read)
        # nothing yet: the first lists as soon as they're read (the rest follow), else all
        shown = self._shown.setdefault(key, asyncio.Event())
        waiting = asyncio.ensure_future(shown.wait())
        try:
            await asyncio.wait({task, waiting}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiting.cancel()
        if not task.done() and (part := self._kept.get(key)) is not None:
            return part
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
            self._save(key, got)
        elif key not in self._kept:  # nothing read (offline): tried again in a few minutes
            got.at = time.monotonic() - self._keep(key) + RETRY_EMPTY
            self._kept[key] = got
        # (an empty read doesn't replace one that had something)

    def _partial(self, key: tuple[str, ...], got: _Kept) -> None:
        """Lists read so far (the rest still being read): shown meanwhile, when there's
        nothing better (kept as old, so they're never mistaken for a finished read)."""
        hit = self._kept.get(key)
        if hit is None or not hit.out.rows or hit.partial:
            got.at, got.partial = time.monotonic() - self._keep(key), True
            self._kept[key] = got
            if (shown := self._shown.pop(key, None)) is not None:
                shown.set()

    async def settled(self, kind: Video) -> None:
        """Without a key, wait while the type's lists are being read (Wikidata's query time
        goes to them first; the posters' checks look titles up there too), a while at most."""
        key = self._key(kind)
        task = self._reading.get(key)
        if key[1] != "open" or task is None or task.done():
            return
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.shield(task), SETTLE_WAIT)

    def _file(self, key: tuple[str, ...]) -> Path | None:
        if self.data_dir is None:
            return None
        safe = "-".join("".join(c for c in k if c.isalnum() or c in "_") for k in key)
        return self.data_dir / "explore" / f"{safe}.json"

    def _save(self, key: tuple[str, ...], got: _Kept) -> None:
        if (path := self._file(key)) is None:
            return
        data = {"saved": time.time() - (time.monotonic() - got.at),
                "out": got.out.model_dump(mode="json"),
                "pool": {str(g): [i.model_dump(mode="json") for i in items]
                         for g, items in got.pool.items()},
                "moods": {m: [i.model_dump(mode="json") for i in items]
                          for m, items in got.moods.items()}}  # fmt: skip
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:  # (not saved: read again after a restart, as before)
            log.info("explore.save_failed", error=repr(exc))

    def _load(self, key: tuple[str, ...]) -> _Kept | None:
        if (path := self._file(key)) is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            out = ExploreOut.model_validate(data["out"])
            pool = {int(g): [ExploreItem.model_validate(i) for i in items]
                    for g, items in (data.get("pool") or {}).items()}  # fmt: skip
            moods = {m: [ExploreItem.model_validate(i) for i in items]
                     for m, items in (data.get("moods") or {}).items()}  # fmt: skip
            age = max(0.0, time.time() - float(data["saved"]))
        except Exception as exc:  # (an older or damaged file: read again)
            log.info("explore.load_failed", error=repr(exc))
            return None
        if not out.rows:
            return None
        return _Kept(time.monotonic() - age, out, pool, moods)

    def warm(self) -> None:
        """Read both types' lists in the background (at start), so the first visit is quick."""

        async def go() -> None:
            await asyncio.sleep(WARM_AFTER)  # (start-up's own work first)

            async def one(kind: Video) -> None:
                with contextlib.suppress(Exception):
                    await self._kept_for(kind)
                    if self.personal is not None:
                        await self.personal.warm(kind)

            await asyncio.gather(one("movie"), one("series"))

        if self._warming is None or self._warming.done():
            self._warming = asyncio.create_task(go(), name="explore-warm")

    async def stop(self) -> None:
        for t in [*self._reading.values(), *([self._warming] if self._warming else []),
                  *self._marking]:  # fmt: skip
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        if self.personal is not None:
            await self.personal.stop()

    async def _owned(self, kind: Video) -> dict[int, str]:
        """The library's titles of this type by TMDB id."""
        titles = [t for t in await self.media.all_titles() if t.kind == kind and t.tmdb_id]
        return {int(t.tmdb_id): t.id for t in titles if t.tmdb_id}

    # ---- the API's ----------------------------------------------------------------------------

    async def get(self, kind: Video, who: Who | None = None) -> ExploreOut:
        """Everyone's rows, with this person's own after the first (more like what they
        watched or added lately, what's missing from their series)."""
        owned = await self._owned(kind)
        kept = await self._kept_for(kind)
        out = kept.out.model_copy(deep=True)
        out.rows = [r for r in out.rows if len(r.items) >= MIN_ROW]
        if self.personal is not None and out.rows:
            try:
                mine = await self.personal.rows(kind, who or Who())
            except Exception as exc:  # (everyone's rows still)
                log.warning("explore.personal_failed", kind=kind, error=repr(exc))
                mine = []
            out.rows[1:1] = mine
        for item in [*out.hero, *(i for r in out.rows for i in r.items)]:
            item.title_id = owned.get(item.tmdb_id)
        out.available = bool(out.rows)
        return out

    async def person(self, person_id: int) -> PersonOut:
        """Someone's page (kept a few hours). Without a TMDB key: none (available false)."""
        p = self.discovery.provider()
        if not isinstance(p, TmdbProvider):
            return PersonOut(available=False)
        key = (person_id, self.discovery.config.current.tmdb.language)
        kept = self._people.get(key)
        if kept is None or time.monotonic() - kept[0] > KEEP_PERSON:
            out = _person_out(await p.person(person_id))
            if len(self._people) >= MAX_PEOPLE:
                self._people.pop(next(iter(self._people)))
            kept = self._people[key] = (time.monotonic(), out)
        out = kept[1].model_copy(deep=True)
        owned = {"movie": await self._owned("movie"), "series": await self._owned("series")}
        items = [*out.hero, *(i for r in out.rows for i in r.items)]
        for i in items:
            i.title_id = owned[i.kind].get(i.tmdb_id)
        for r in out.rows:  # (each list: what's in the library first, else newest first)
            r.items.sort(key=lambda i: i.title_id is None)
        mine = {(i.kind, i.tmdb_id): i for i in items if i.title_id}
        if mine:
            had = sorted(mine.values(), key=_newest)
            out.rows.insert(0, PersonRow(key="person_library", items=had))
        return out

    async def genre(
        self, kind: Video, genre: int | None, mood: str = "", page: int = 1
    ) -> list[ExploreItem]:
        """A genre's (or a mood's) most popular titles, a page (20) at a time."""
        owned = await self._owned(kind)
        p = self.discovery.provider()
        if isinstance(p, TmdbProvider):
            what = "movie" if kind == "movie" else "tv"
            known: dict[str, Any] = {"sort_by": "popularity.desc", "vote_count.gte": 50}
            if mood:
                inc, exc = mood_genres(kind, mood)
                if not inc:
                    return []
                known["with_genres"] = "|".join(map(str, sorted(inc)))  # (any of them)
                if exc:
                    known["without_genres"] = ",".join(map(str, sorted(exc)))
            else:
                known["with_genres"] = genre
            if page > 1:
                known["page"] = page
            items = await self._tmdb_list(p, kind, f"/discover/{what}", **known)
        else:
            kept = await self._kept_for(kind)
            got = kept.moods.get(mood, []) if mood else kept.pool.get(genre or 0, [])
            items = [i.model_copy() for i in got[(page - 1) * ROW_ITEMS : page * ROW_ITEMS]]
        for i in items:
            i.title_id = owned.get(i.tmdb_id)
        return items

    async def _read(self, kind: Video) -> _Kept:
        p = self.discovery.provider()
        if isinstance(p, TmdbProvider):
            got = _Kept(time.monotonic(), await self._read_tmdb(p, kind))
        elif isinstance(p, OpenProvider):
            got = await self._read_open(p, kind)
        else:
            return _Kept(time.monotonic(), ExploreOut(available=False))
        # (after: the lists aren't kept waiting for it; until then the page asks itself)
        task = asyncio.create_task(
            self._trailers(kind, got.out.hero), name=f"explore-trailers-{kind}"
        )
        self._marking.add(task)
        task.add_done_callback(self._marking.discard)
        return got

    async def _trailers(self, kind: Video, hero: list[ExploreItem]) -> None:
        """Mark the banner's titles with whether each has a trailer (read with the lists, once
        for everyone, so the page needn't ask about each); one not read stays unknown."""

        async def one(item: ExploreItem) -> None:
            try:
                d = await (self.discovery.movie(item.tmdb_id) if kind == "movie"
                           else self.discovery.series(item.tmdb_id))  # fmt: skip
            except Exception as exc:  # (unknown: the page looks it up itself)
                log.debug("explore.trailer_unknown", tmdb_id=item.tmdb_id, error=repr(exc))
                return
            urls = [v.url for v in d.trailers or []] or ([d.trailer_url] if d.trailer_url else [])
            item.has_trailer = any(youtube_id(u) for u in urls)

        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(TRAILER_WAIT):
                await asyncio.gather(*(one(i) for i in hero))

    # ---- with TMDB ----------------------------------------------------------------------------

    @staticmethod
    async def _tmdb_list(
        tmdb: TmdbProvider, kind: Video, path: str, **params: Any
    ) -> list[ExploreItem]:
        """A list's first titles with posters (ROW_ITEMS of them)."""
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

    async def _read_tmdb(self, tmdb: TmdbProvider, kind: Video) -> ExploreOut:
        what = "movie" if kind == "movie" else "tv"
        region = self._region()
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
                rows.append(ExploreRow(key=k, items=items))
        hero = [i for i in got.get("trending") or [] if i.backdrop_url][:HERO_ITEMS]
        try:
            names = await tmdb.genres(kind)
        except MetadataError:
            names = {}
        pool = [i for r in rows for i in r.items]
        genres = _tiles(kind, names, pool)
        taken: set[str | None] = {g.backdrop_url for g in genres}

        def fits(mood: str, i: ExploreItem) -> bool:
            inc, exc = mood_genres(kind, mood)
            return bool(inc & set(i.genre_ids)) and not exc & set(i.genre_ids)

        moods = _mood_tiles(kind, {m: [i for i in pool if fits(m, i)] for m in MOODS}, taken,
                            any_count=True)  # fmt: skip
        return ExploreOut(source="tmdb", region=region, hero=hero, rows=rows, genres=genres,
                          moods=moods)  # fmt: skip

    # ---- without a key ------------------------------------------------------------------------

    async def _read_open(self, p: OpenProvider, kind: Video) -> _Kept:
        region = self._region()
        today = self.today()
        if kind == "movie":
            # First what people are reading about (Wikipedia's most read: quick, needing only
            # Wikipedia's and Wikidata's own APIs), shown at once; then, one after another, the
            # films out lately, coming and of the past year (Wikidata's query service: heavy
            # queries it gives an address a minute of a minute, and some places reach too
            # slowly; any it doesn't answer leaves those rows to the most read ones)
            key = self._key(kind)
            got: dict[str, list[ExploreItem]] = {"read": [], "new": [], "soon": [], "year": []}
            got["read"] = await _most_read(p, today)
            if got["read"]:
                self._partial(key, self._films_kept(kind, region, today, **got))
            day = timedelta(days=1)
            spans = {"new": (today - 120 * day, today),
                     "soon": (today + day, today + 150 * day),
                     "year": (today - 480 * day, today - 121 * day)}  # fmt: skip
            for name, (start, end) in spans.items():
                got[name] = await _films(p, start, end)
                if name != "year" and got[name]:
                    self._partial(key, self._films_kept(kind, region, today, **got))
            return self._films_kept(kind, region, today, **got)
        return await self._shows_kept(p, kind, region, today)

    def _films_kept(
        self, kind: Video, region: str, today: date, read: list[ExploreItem],
        new: list[ExploreItem], soon: list[ExploreItem], year: list[ExploreItem],
    ) -> _Kept:  # fmt: skip
        """Without a key: the films' rows, genre and mood tiles and banner, from the lists."""
        # (the query service's lists not read: the most read ones out lately, and coming)
        if not new:
            new = [i for i in read if i.released and today - timedelta(days=120)
                   <= i.released <= today]  # fmt: skip
        if not soon:
            soon = [i for i in read if i.released and i.released > today]
        rows = [
            ExploreRow(key="trending", items=read[:ROW_ITEMS]),
            ExploreRow(key="new_releases", items=new),
            ExploreRow(key="upcoming", items=soon),
            ExploreRow(key="past_year", items=year),
        ]
        # genre tiles: each with a poster (films have no wide pictures here)
        films: dict[int, list[ExploreItem]] = {}
        for i in [*read, *new, *year, *soon]:
            for g in i.genre_ids:
                if all(x.tmdb_id != i.tmdb_id for x in films.get(g, [])):
                    films.setdefault(g, []).append(i)
        names = {genre_id(n): n for _, n in GENRES}
        used: set[int] = set()
        genres: list[ExploreGenre] = []
        for g in sorted(films, key=lambda g: -len(films[g])):
            if len(films[g]) < MIN_ROW or g not in names:
                continue
            clash = clash_ids(kind, g, names[g])
            pic = min((i for i in films[g] if i.tmdb_id not in used),
                      key=lambda i: tile_fit(g, i.genre_ids, clash), default=None)  # fmt: skip
            if pic is None:
                continue
            used.add(pic.tmdb_id)
            genres.append(ExploreGenre(id=g, name=names[g], backdrop_url=pic.poster_url))
        every = list({i.tmdb_id: i for i in [*read, *new, *year, *soon]}.values())
        by_mood = {m: [i for i in every
                       if in_mood(m, [names[g] for g in i.genre_ids if g in names])]
                   for m in MOODS}  # fmt: skip
        taken: set[str | None] = {g.backdrop_url for g in genres}
        # the banner: films with a wide picture (their trailer's), out lately then coming;
        # posters only when none has one
        wide = [i for i in [*read, *new, *soon] if i.backdrop_url][:HERO_ITEMS]
        out = ExploreOut(source="open", region=region, hero=wide or (read or new)[:HERO_ITEMS],
                         rows=rows,
                         genres=genres[:OPEN_TILES],
                         moods=_mood_tiles(kind, by_mood, taken, poster=True))  # fmt: skip
        return _Kept(time.monotonic(), out, films, by_mood)

    async def _shows_kept(self, p: OpenProvider, kind: Video, region: str, today: date) -> _Kept:
        """Without a key: the shows' rows, from TVmaze's schedule (TMDB ids from Wikidata)."""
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
        tmdb_ids: dict[int, int] = {}
        for attempt in range(2):  # (Wikidata, busy with the films' lists, may give up once)
            try:
                tmdb_ids = await p.shows_tmdb(popular)
                break
            except MetadataError as exc:
                log.warning("explore.shows_failed", error=exc.message, attempt=attempt + 1)
                await asyncio.sleep(RETRY_AFTER)
        known = [s for s in popular if s["id"] in tmdb_ids and s.get("image")]

        def item(s: dict[str, Any]) -> ExploreItem:
            summary = p.show_summary(s, tmdb_ids[s["id"]])
            return ExploreItem(**summary.model_dump(),
                               genre_ids=[genre_id(g) for g in s.get("genres") or []])  # fmt: skip

        items = {s["id"]: item(s) for s in known}
        # wide pictures: the banner's and the genre tiles' (TVmaze's backgrounds)
        tiles: dict[str, dict[str, Any]] = {}
        order = list(dict.fromkeys(g for s in known for g in s.get("genres") or []))
        for g in order:  # (in the order they come up; each its best fit)
            if len(tiles) >= OPEN_TILES:
                break
            gid, taken_ids = genre_id(g), {t["id"] for t in tiles.values()}
            clash = clash_ids(kind, gid, g)
            fits = [s for s in known if g in (s.get("genres") or []) and s["id"] not in taken_ids]
            if fits:
                tiles[g] = min(fits, key=lambda s: tile_fit(
                    gid, [genre_id(x) for x in s.get("genres") or []], clash))  # fmt: skip
        # (all at once: about a dozen of TVmaze's quick answers, well within its limits)
        need = list({s["id"]: s for s in [*known[:HERO_ITEMS], *tiles.values()]
                     if items[s["id"]].backdrop_url is None})  # fmt: skip
        for sid, picture in zip(need, await asyncio.gather(*(p.show_background(i) for i in need)),
                                strict=True):  # fmt: skip
            items[sid].backdrop_url = picture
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
        by_mood = {m: [items[s["id"]] for s in known if in_mood(m, s.get("genres") or [])]
                   for m in MOODS}  # fmt: skip
        taken = {g.backdrop_url for g in genres}
        out = ExploreOut(
            source="open",
            region=region,
            hero=hero,
            rows=rows,
            genres=genres,
            moods=_mood_tiles(kind, by_mood, taken),
        )
        return _Kept(time.monotonic(), out, pool, by_mood)


def _newest(i: ExploreItem) -> tuple[bool, int]:
    """Newest first (the coming ones first of all); one with no date at all, last."""
    when = i.released or (date(i.year, 1, 1) if i.year else None)
    return (when is None, -(when or date.min).toordinal())


PERSON_ROLES = ("acting", "directing", "creator", "writing", "music", "cinematography", "editing")


def _person_out(d: PersonDetail) -> PersonOut:
    def item(c: PersonCredit) -> PersonItem:
        return PersonItem(**c.summary.model_dump(), backdrop_url=c.backdrop_url,
                          genre_ids=c.genre_ids, part=c.character)  # fmt: skip

    shown = [c for c in d.credits if c.summary.poster_url]
    rows = []
    # what they're known for first: a director's films before the parts they played, a
    # composer's scores, a writer's scripts (and shows they created)
    first = {"Directing": ("directing",), "Writing": ("writing", "creator"),
             "Creator": ("creator",), "Sound": ("music",), "Camera": ("cinematography",),
             "Editing": ("editing",)}.get(d.known_for or "", ("acting",))  # fmt: skip
    for role in sorted(PERSON_ROLES, key=lambda r: r not in first):
        got = sorted((item(c) for c in shown if c.role == role), key=_newest)
        if got:
            rows.append(PersonRow(key=f"person_{role}", items=got[:PERSON_ROW_ITEMS]))
    # the banner: what they're best known for (TMDB's most popular), with a wide picture
    best: dict[tuple[str, int], PersonCredit] = {}
    for c in sorted(shown, key=lambda c: -c.popularity):
        guest = c.role == "acting" and c.summary.kind == "series" and (c.episodes or 0) < 5
        if c.backdrop_url and not guest and (c.summary.kind, c.summary.tmdb_id) not in best:
            best[(c.summary.kind, c.summary.tmdb_id)] = c
    info = PersonInfo(**d.model_dump(exclude={"credits"}))
    return PersonOut(source="tmdb", person=info, rows=rows,
                     hero=[item(c) for c in list(best.values())[:HERO_ITEMS]],
                     available=bool(rows))  # fmt: skip


def youtube_id(url: str | None) -> str | None:
    """A YouTube watch link's video id (youtube.com/watch?v=..., youtu.be/...), else None."""
    if not url:
        return None
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    if host == "youtu.be":
        return u.path.lstrip("/") or None
    if host == "youtube.com" or host.endswith(".youtube.com"):
        return next(iter(parse_qs(u.query).get("v") or []), None)
    return None


def trailer_still(video_id: str) -> str:
    """A frame from the middle of a YouTube video, 1280x720 (YouTube's own pick from the
    video: a scene, unlike the uploader's thumbnail, which often has the title on it). The page
    may choose another of its three for one without black bars, and falls back to a smaller
    one when there's none that big."""
    return f"https://i.ytimg.com/vi/{video_id}/maxres2.jpg"


async def _most_read(p: OpenProvider, today: date) -> list[ExploreItem]:
    got: list[tuple[TitleSummary, list[str], str | None]] = []
    for attempt in range(2):
        try:
            got = await p.popular_films(today)
            break
        except MetadataError as exc:
            log.warning("explore.most_read_failed", error=exc.message, attempt=attempt + 1)
            await asyncio.sleep(RETRY_AFTER)
    return _film_items(got)


async def _films(p: OpenProvider, start: date, end: date) -> list[ExploreItem]:
    got: list[tuple[TitleSummary, list[str], str | None]] = []
    for attempt in range(2):  # (Wikidata's query service sometimes gives up on one)
        try:
            got = await p.films_between(start, end)
            break
        except MetadataError as exc:
            log.warning("explore.films_failed", error=exc.message, attempt=attempt + 1)
            await asyncio.sleep(RETRY_AFTER)
    return _film_items(got)


def _film_items(got: list[tuple[TitleSummary, list[str], str | None]]) -> list[ExploreItem]:
    # (Wikidata has films' posters, no wide pictures: a film's trailer gives one, for the
    # banner — and says it has a trailer)
    return [
        ExploreItem(
            **s.model_dump(),
            genre_ids=[genre_id(g) for g in gs],
            backdrop_url=trailer_still(yt) if yt else None,
            has_trailer=True if yt else None,
        )
        for s, gs, yt in got
        if s.poster_url
    ][:ROW_ITEMS]


def _tiles(kind: str, names: dict[int, str], pool: list[ExploreItem]) -> list[ExploreGenre]:
    """Genre tiles, the commonest first, each with a wide picture from the rows (one not
    used by another tile): the title that shows the genre best (tile_fit)."""
    seen: set[int] = set()
    pics = [i for i in pool if i.backdrop_url]
    counts = {g: sum(g in i.genre_ids for i in pics) for g in names}
    out: list[ExploreGenre] = []
    for gid in sorted(names, key=lambda g: -counts[g]):
        clash = clash_ids(kind, gid)
        fits = [i for i in pics if gid in i.genre_ids and i.tmdb_id not in seen]
        pic = min(fits, key=lambda i: tile_fit(gid, i.genre_ids, clash), default=None)
        if pic is None:
            continue
        seen.add(pic.tmdb_id)
        out.append(ExploreGenre(id=gid, name=names[gid], backdrop_url=pic.backdrop_url))
    return out


def _mood_tiles(
    kind: str,
    by_mood: dict[str, list[ExploreItem]],
    used: set[str | None],
    *,
    poster: bool = False,
    any_count: bool = False,
) -> list[ExploreGenre]:
    """Mood tiles, in MOODS' order: each with a picture of one of its titles (one no other
    tile shows). Without a key a mood needs a row's worth of titles (its page is them);
    with TMDB its page is read when opened, so one title for the picture is enough."""
    out: list[ExploreGenre] = []
    for n, mood in enumerate(MOODS):
        its = by_mood.get(mood, [])
        if any_count and not mood_genres(kind, mood)[0]:
            continue  # (TMDB has no such genre for shows: Horror, Romance)
        if not its or (not any_count and len(its) < MIN_ROW):
            continue
        pics = [(i.poster_url if poster else i.backdrop_url or i.poster_url) for i in its]
        pic = next((p for p in pics if p and p not in used), None) or next(
            (p for p in pics if p), None
        )
        used.add(pic)
        out.append(ExploreGenre(id=2_000_000 + n, name=mood, backdrop_url=pic, mood=mood))
    return out
