"""Downloadable: which titles can actually be downloaded now, for a mark on their posters.

A title is downloadable when a release of it is in the top quality of its type's default
quality list (Download rules: 1080p, say, or Lossless), passes the Download rules (Never,
Must include), and has at least Fewest seeders (a Usenet release has none to count: it
counts as it is). Judged the way a search for a new title would judge it (the same
decisions); a show by its newest episode (or a season pack with it); music by the album
(and an artist by an album of theirs out lately: "is the new one out?").

Two ways it's known, never by searching for every poster:
- the indexers' newest releases Trending reads every hour (with the titles it matched them
  to): worked out again each time the feeds are read; what they say about a title counts
  while it was seen in the last FRESH;
- one title checked when an admin looks at it: its poster on the screen a moment, or its
  dialog opened (a search of the indexers, kept a few hours; a few at a time, and at most
  PER_MINUTE new ones a minute).

Not known is not "not downloadable": a title with no mark is just not known to be."""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select

from fetchbox.core.db import Database, utcnow
from fetchbox.modules.media.availability import is_out
from fetchbox.modules.releases.decision import (
    Decision,
    DecisionContext,
    SeasonInfo,
    Target,
    WantedEpisode,
    decide,
)
from fetchbox.modules.releases.parser import parse_release
from fetchbox.modules.releases.search import SourceFailure, search_source
from fetchbox.modules.trending.models import TrendingRelease
from fetchbox.providers.indexers import ReleaseCandidate, SearchQuery

if TYPE_CHECKING:
    from fetchbox.modules.discovery.service import DiscoveryService
    from fetchbox.modules.releases.service import ReleasesService
    from fetchbox.modules.trending.service import TrendingService

log = structlog.get_logger(__name__)
KINDS = ("movie", "series", "music")
FRESH = timedelta(days=2)  # a feed's release counts while seen this lately
CHECK_KEEP = 3 * 3600.0  # s: a title checked, kept
CHECK_FAILED_KEEP = 300.0  # s: one that couldn't be checked (indexers down): asked again after
AT_ONCE = 4  # titles checked at a time (posters on an admin's screen)
PER_MINUTE = 40  # new checks a minute at most (posters on an admin's screen are checked):
# past it, "busy" (the page asks again later), so browsing never floods the indexers
CHECK_TIMEOUT = 10.0  # s: an indexer's answer waited for (a slow one doesn't hold it up)
WARM_AT_ONCE = 2  # a page's titles checked ahead, at a time (beside the posters' own)
WARM_MAX = 20  # titles of a page checked ahead (a genre's page: its 20)
NEW_ALBUM = 1  # years: an artist's album out this lately marks the artist
Kind = Literal["movie", "series", "music"]


def name_key(text: str) -> str:
    """A name compared loosely: lower case, accents and punctuation gone ("Beyoncé" and
    "beyonce" alike). The pages do the same (web/src/lib/ready.svelte.ts)."""
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode() or text
    return re.sub(r"[^0-9a-z]+", " ", t.casefold()).strip()


def album_keys(artist: str, album: str, mbid: str | None = None) -> list[str]:
    return [*([f"album:{mbid}"] if mbid else []), f"album:{name_key(artist)}|{name_key(album)}"]


def artist_keys(artist: str, mbid: str | None = None) -> list[str]:
    return [*([f"artist:{mbid}"] if mbid else []), f"artist:{name_key(artist)}"]


class Mark(BaseModel):
    quality: str = Field(description="Its quality: the top of the type's quality list (1080p)")
    seeders: int | None = Field(None, description="Torrents: seeders (the most seen); Usenet: none")
    checked_at: datetime = Field(description="When it was seen (its feed read, or checked)")
    episode: str = Field("", description="A show's: the episode it's of (S02E05), or the season")
    album: str = Field("", description="An artist's: the album of theirs that's downloadable")


class ReadyOut(BaseModel):
    movie: dict[str, Mark] = Field({}, description="By TMDB id")
    series: dict[str, Mark] = Field({}, description="By TMDB id")
    music: dict[str, Mark] = Field(
        {},
        description='Albums ("album:<mbid>", "album:<artist>|<album>") and artists '
        '("artist:<mbid>", "artist:<name>"), names as name_key makes them',
    )


class Busy(Exception):
    """Too many new checks lately: asked again in a while."""


@dataclass
class _Checked:
    at: float
    mark: Mark | None
    failed: bool = False


class Ready:
    def __init__(
        self,
        db: Database,
        trending: TrendingService,
        releases: ReleasesService,
        discovery: DiscoveryService,
    ) -> None:
        self.db = db
        self.trending = trending
        self.releases = releases
        self.discovery = discovery
        self._known: tuple[Any, ReadyOut] | None = None  # (for the feeds read at, marks)
        self._working: asyncio.Lock = asyncio.Lock()
        self._checked: dict[tuple[str, ...], _Checked] = {}
        self._checking: dict[tuple[str, ...], asyncio.Task[Mark | None]] = {}
        self._gate = asyncio.Semaphore(AT_ONCE)
        self._warm_gate = asyncio.Semaphore(WARM_AT_ONCE)
        self._started: list[float] = []  # when the last minute's new checks started
        self.today: Any = date.today  # tests: a fixed day
        self.explore: Any = None  # Explore: without a key, its lists are read first

    # ---- what's known -------------------------------------------------------------------------

    async def known(self) -> ReadyOut:
        """Every title known to be downloadable: from the feeds (worked out again once
        they've been read again) and the titles checked lately."""
        read = await self.trending.last_read()
        async with self._working:
            if self._known is None or self._known[0] != read:
                self._known = (read, await self._from_feeds())
        out = self._known[1].model_copy(deep=True)
        now = time.monotonic()
        for key, c in self._checked.items():
            if now - c.at >= CHECK_KEEP:
                continue
            kind, ids = key[0], self._mark_keys(key)
            book: dict[str, Mark] = getattr(out, kind)
            for k in ids:
                if c.mark is not None:
                    book[k] = c.mark
                elif not c.failed:  # (checked since: not downloadable now)
                    book.pop(k, None)
        return out

    @staticmethod
    def _mark_keys(key: tuple[str, ...]) -> list[str]:
        if key[0] == "music":
            return album_keys(key[1], key[2], key[3] or None)
        return [key[1]]

    async def _from_feeds(self) -> ReadyOut:
        out = ReadyOut()
        since = utcnow() - FRESH
        for kind in KINDS:
            try:
                ctx = await self.releases.default_context(kind)
            except Exception as exc:  # (no quality list to judge by: none of this type)
                log.info("ready.no_context", kind=kind, error=repr(exc))
                continue
            if ctx is None:
                continue
            async with self.db.sessionmaker() as s:
                rows = list((await s.execute(select(TrendingRelease).where(
                    TrendingRelease.kind == kind, TrendingRelease.last_seen >= since,
                ))).scalars())  # fmt: skip
            by_key: dict[str, list[TrendingRelease]] = {}
            for r in rows:
                by_key.setdefault(r.key, []).append(r)
            found = await self.trending.matches(kind, list(by_key))
            book: dict[str, Mark] = getattr(out, kind)
            for key, its in by_key.items():
                if (hit := found.get(key)) is None:
                    continue
                try:
                    self._feed_marks(kind, hit, its, ctx, book)
                except Exception as exc:  # (one title's odd data: the others still)
                    log.info("ready.title_failed", kind=kind, key=key, error=repr(exc))
        await self._only_out(out.movie)
        return out

    def _mode(self) -> str:
        """Movies' Start searching for a new title (Download rules): when one counts as out."""
        return self.releases.config.current.rules.of("movie").minimum_availability

    def _out(self, d: Any) -> bool:
        """A movie's out by its real dates (a release in cinemas weeks before any digital
        copy is a fake or a recording, whatever its name says)."""
        return is_out(self._mode(), self.today(), cinema=d.theatrical_date or d.release_date,
                      digital=d.digital_date, physical=d.physical_date)  # fmt: skip

    async def _only_out(self, book: dict[str, Mark]) -> None:
        """The feeds' movies kept only once they're out (their details, as Add shows them)."""
        if not book or self._mode() == "announced":
            return
        if self._mode() == "released" and not self.discovery.tmdb_key:
            book.clear()  # (no digital or disc dates without TMDB: none known to be out)
            return
        gate = asyncio.Semaphore(AT_ONCE)

        async def out(tmdb_id: str) -> bool:
            async with gate:
                try:
                    return self._out(await self.discovery.movie(int(tmdb_id)))
                except Exception as exc:  # (its details didn't come: not known to be out)
                    log.info("ready.no_dates", tmdb_id=tmdb_id, error=repr(exc))
                    return False

        ids = list(book)
        for tmdb_id, ok in zip(ids, await asyncio.gather(*(out(i) for i in ids)), strict=True):
            if not ok:
                book.pop(tmdb_id, None)

    def _feed_marks(
        self, kind: str, hit: dict[str, Any], rows: list[TrendingRelease],
        ctx: DecisionContext, book: dict[str, Mark],
    ) -> None:  # fmt: skip
        seen = max(r.last_seen for r in rows)
        cands = [_candidate(r) for r in rows]
        if kind in ("movie", "series"):
            s = hit.get("summary") or {}
            if not s.get("tmdb_id") or not s.get("name"):
                return
            names = tuple(dict.fromkeys(n for n in (s["name"], s.get("original_name")) if n))
            if kind == "movie":
                target = Target("movie", names, year=s.get("year"),
                                original_language=s.get("original_language"))  # fmt: skip
                episode = ""
            else:
                newest = _newest_episode(rows)
                if newest is None:
                    return
                target = Target("series", names, year=s.get("year"),
                                original_language=s.get("original_language"),
                                episodes=(WantedEpisode(*newest),))  # fmt: skip
                episode = f"S{newest[0]:02d}E{newest[1]:02d}"
            if (best := _best(cands, target, ctx)) is not None:
                book[str(s["tmdb_id"])] = _mark(best, seen, episode=episode)
            return
        artist, album = hit.get("artist") or {}, hit.get("album") or {}
        if not artist.get("name") or not album.get("name"):
            return
        target = Target("music", (artist["name"],), album=album["name"])
        if (best := _best(cands, target, ctx)) is None:
            return
        mark = _mark(best, seen)
        for k in album_keys(artist["name"], album["name"], album.get("mbid")):
            book[k] = mark
        year = album.get("year")
        if isinstance(year, int) and year >= self.today().year - NEW_ALBUM:
            for k in artist_keys(artist["name"], artist.get("mbid")):
                book[k] = mark.model_copy(update={"album": album["name"]})

    # ---- one title, checked -------------------------------------------------------------------

    async def check(
        self, kind: Kind, *, tmdb_id: int | None = None, artist: str = "", album: str = "",
        mbid: str = "",
    ) -> Mark | None:  # fmt: skip
        """Whether this title is downloadable now: the indexers searched for it (kept a few
        hours; the same title asked for again meanwhile waits for the same search)."""
        if kind == "music":
            if not artist.strip() or not album.strip():
                return None
            key: tuple[str, ...] = ("music", artist.strip(), album.strip(), mbid)
        else:
            if not tmdb_id:
                return None
            key = (kind, str(tmdb_id))
        hit = self._checked.get(key)
        keep = CHECK_FAILED_KEEP if hit is not None and hit.failed else CHECK_KEEP
        if hit is not None and time.monotonic() - hit.at < keep:
            return hit.mark
        task = self._checking.get(key)
        if task is None or task.done():
            now = time.monotonic()
            self._started = [t for t in self._started if now - t < 60.0]
            if len(self._started) >= PER_MINUTE:
                raise Busy
            self._started.append(now)
            task = asyncio.create_task(self._check(key), name="ready-check")
            self._checking[key] = task
            task.add_done_callback(lambda _t: self._checking.pop(key, None))
        return await asyncio.shield(task)

    def warm(self, kind: Kind, tmdb_ids: list[int]) -> None:
        """Check a page's titles ahead, in the background (a genre's page as it opens), so
        their posters' checks find the answer, or wait on the search already under way.
        Not counted against the posters' checks a minute; ones known already are skipped."""
        known = self._known[1] if self._known is not None else None
        book = getattr(known, kind, {}) if known is not None else {}
        started = 0
        for tmdb_id in tmdb_ids:
            if started >= WARM_MAX:
                break
            key: tuple[str, ...] = (kind, str(tmdb_id))
            hit = self._checked.get(key)
            if str(tmdb_id) in book or key in self._checking:
                continue
            if hit is not None and time.monotonic() - hit.at < CHECK_KEEP:
                continue
            task = asyncio.create_task(self._check(key, self._warm_gate), name="ready-warm")
            self._checking[key] = task
            task.add_done_callback(self._done(key))
            started += 1

    def _done(self, key: tuple[str, ...]) -> Callable[[asyncio.Task[Mark | None]], None]:
        def forget(_t: asyncio.Task[Mark | None]) -> None:
            self._checking.pop(key, None)

        return forget

    async def stop(self) -> None:
        for t in list(self._checking.values()):
            t.cancel()
        for t in list(self._checking.values()):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    async def _check(
        self, key: tuple[str, ...], gate: asyncio.Semaphore | None = None
    ) -> Mark | None:
        async with gate or self._gate:
            try:
                mark = await self._search(key)
            except Exception as exc:  # (the indexers or the title's details didn't answer)
                log.info("ready.check_failed", key=key, error=repr(exc))
                self._checked[key] = _Checked(time.monotonic(), None, failed=True)
                return None
        self._checked[key] = _Checked(time.monotonic(), mark)
        return mark

    async def _search(self, key: tuple[str, ...]) -> Mark | None:
        kind = key[0]
        ctx = await self.releases.default_context(kind)
        if ctx is None:
            return None
        episode = ""
        if kind != "music" and self.explore is not None:
            # (without a key the title's details come from Wikidata, which the lists Add
            # shows are being read from: they go first)
            await self.explore.settled(kind)
        if kind == "music":
            artist, album = key[1], key[2]
            target = Target("music", (artist,), album=album)
            query = SearchQuery("music", (f"{artist} {album}",))
        elif kind == "movie":
            d = await self.discovery.movie(int(key[1]))
            if not self._out(d):
                return None  # (not out on digital or disc yet, or no date known: not searched)
            names = tuple(dict.fromkeys(n for n in (d.name, d.original_name, *d.alt_titles) if n))
            target = Target("movie", names, year=d.year, original_language=d.original_language,
                            runtime_minutes=d.runtime)  # fmt: skip
            ids = {"tmdb": key[1], **({"imdb": d.imdb_id} if d.imdb_id else {})}
            query = SearchQuery("movie", (d.name,), year=d.year, ids=ids)
        else:
            sd = await self.discovery.series(int(key[1]))
            today = self.today()
            aired = [e for s in sd.seasons if s.number > 0 for e in s.episodes
                     if e.air_date is not None and e.air_date <= today]  # fmt: skip
            if not aired:
                return None  # (nothing out yet)
            last = max(aired, key=lambda e: (e.season, e.number))
            seasons = {s.number: SeasonInfo(len(s.episodes) or s.episode_count, all(
                e.air_date is not None and e.air_date <= today for e in s.episodes
            ) and bool(s.episodes)) for s in sd.seasons if s.number > 0}  # fmt: skip
            names = tuple(dict.fromkeys(n for n in (sd.name, sd.original_name, *sd.alt_titles)
                                        if n))  # fmt: skip
            target = Target("series", names, year=sd.year,
                            original_language=sd.original_language, runtime_minutes=sd.runtime,
                            episodes=(WantedEpisode(last.season, last.number, None,
                                                    last.air_date),),
                            seasons=seasons)  # fmt: skip
            ids = {"tmdb": key[1], **({"imdb": sd.imdb_id} if sd.imdb_id else {}),
                   **({"tvdb": str(sd.tvdb_id)} if sd.tvdb_id else {})}  # fmt: skip
            query = SearchQuery("series", (sd.name,), year=sd.year, season=last.season,
                                episode=last.number, ids=ids)  # fmt: skip
            episode = f"S{last.season:02d}E{last.number:02d}"
        sources = await each_indexer(await self.releases.sources.release_sources())
        if not sources:
            return None
        missed: list[str] = []
        best = await first_good(sources, query, lambda found: _best(found, target, ctx),
                                missed=missed)  # fmt: skip
        if best is None and missed:
            # (not all of them answered: not known either way, asked again in a few minutes
            # rather than said to be not downloadable for hours)
            raise RuntimeError(f"no answer from {', '.join(missed)}")
        return _mark(best, utcnow(), episode=episode) if best is not None else None


class _Part:
    """One of Prowlarr's indexers, searched on its own: a slow one doesn't hold up (or,
    timed out, throw away) the others' answers."""

    def __init__(self, src: Any, child: Any) -> None:
        self.id = f"{src.id}:{child.id}"
        self.name = f"{src.name}: {child.name}"
        self.priority = src.priority
        self._provider = child.provider

    async def search(self, query: SearchQuery) -> list[ReleaseCandidate]:
        found: list[ReleaseCandidate] = await self._provider.search(query)
        return found


async def each_indexer(sources: Sequence[Any]) -> list[Any]:
    """The indexers to search, Prowlarr's each on its own (Prowlarr itself, when its list
    can't be read)."""
    out: list[Any] = []
    for s in sources:
        listing = getattr(getattr(s, "provider", None), "indexers", None)
        if listing is None:
            out.append(s)
            continue
        try:
            children = await listing()
        except Exception as exc:
            log.info("ready.prowlarr_list_failed", source=s.name, error=repr(exc))
            out.append(s)
            continue
        out.extend(_Part(s, c) for c in children)
    return out


async def first_good(
    sources: Sequence[Any], query: SearchQuery,
    judge: Callable[[list[ReleaseCandidate]], Decision | None],
    *, wait: float | None = None, missed: list[str] | None = None,
) -> Decision | None:  # fmt: skip
    """The indexers searched together; the answer as soon as one has a release that counts
    (the rest stopped: one is all a mark needs), else once they've all answered (each
    waited for CHECK_TIMEOUT at most). None: nothing that counts; raises when none answered.
    ``missed``: the names of the ones that didn't answer, added to it."""
    each = CHECK_TIMEOUT if wait is None else wait
    tasks = [asyncio.create_task(search_source(s, query, source_timeout=each)) for s in sources]
    found: list[ReleaseCandidate] = []
    failed = answered = 0
    try:
        for done in asyncio.as_completed(tasks):
            got = await done
            if isinstance(got, SourceFailure):
                failed += 1
                if missed is not None:
                    missed.append(got.source_name)
                continue
            answered += 1
            found.extend(got)
            if (best := judge(found)) is not None:
                return best
    finally:
        for t in tasks:
            t.cancel()
    if failed and not answered:
        raise RuntimeError(f"no indexer answered ({failed} failed)")
    return None


# ---- judging ------------------------------------------------------------------------------------


def _candidate(r: TrendingRelease) -> ReleaseCandidate:
    """A feed's release as the indexer gave it, with the most seeders seen on it."""
    try:
        c = ReleaseCandidate.model_validate(r.release) if r.release else None
    except Exception:
        c = None
    if c is None:
        c = ReleaseCandidate(title=r.name, seeders=r.seeders or None, grabs=r.grabs or None,
                             source_id=r.source_id)  # fmt: skip
    return c.model_copy(update={"seeders": max(c.seeders or 0, r.seeders) or c.seeders})


def _newest_episode(rows: list[TrendingRelease]) -> tuple[int, int] | None:
    """A show's newest episode its releases are of (packs don't say which is newest)."""
    eps = [(max(p.seasons), max(p.episodes)) for r in rows
           if (p := parse_release(r.name)).seasons and p.episodes]  # fmt: skip
    return max(eps) if eps else None


_RES = re.compile(r"(\d{3,4})p\b", re.I)


def resolution(quality: str) -> str | None:
    """A video quality's resolution ("WEBDL-1080p": 1080p; SDTV, DVD: 480p); music's none."""
    if m := _RES.search(quality):
        return f"{m.group(1)}p"
    return "480p" if quality in ("SDTV", "DVD") else None


def goal(ctx: DecisionContext) -> tuple[str, Any]:
    """What counts, by the list's top (what it's after): video, any copy the list takes in
    its top's resolution (a "1080p" list's HDTV, Blu-ray and WEB alike; "Any": 1080p);
    music, the top itself (FLAC). Its name, and the test."""
    top = next((t for t in ctx.profile.ladder if t.name == ctx.profile.cutoff),
               ctx.profile.ladder[-1])  # fmt: skip
    res = {r for q in top.qualities if (r := resolution(q))}
    if len(res) == 1:
        want = next(iter(res))
        return want, lambda d: resolution(d.quality) == want
    return top.name, lambda d: d.tier == top.name


def _best(cands: list[ReleaseCandidate], target: Target, ctx: DecisionContext) -> Decision | None:
    """The most seeded release Fetchbox would take in what its list is after, if any."""
    _name, counts = goal(ctx)
    ok = [d for c in cands if (d := decide(c, target, ctx)).accepted and counts(d)]
    return max(ok, key=lambda d: d.candidate.seeders or 0, default=None)


def _mark(d: Decision, seen: datetime, *, episode: str = "") -> Mark:
    c = d.candidate
    if episode and d.season_pack:
        episode = f"S{d.episodes[0][0]:02d}" if d.episodes else episode
    seeders = c.seeders if c.protocol == "torrent" else None
    return Mark(quality=resolution(d.quality) or d.tier or d.quality, checked_at=seen,
                episode=episode, seeders=seeders)  # fmt: skip
