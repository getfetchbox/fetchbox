"""Music: artists (titles of kind ``music``), their albums and the tracks of each album.

An artist is added from MusicBrainz with all of its albums (release groups). Each album
is one wanted item, the same unit as a movie or an episode, so music goes through the
same states, queue, import, history and "download again" as video.

Which albums are wanted is the artist's monitor mode (``all``, ``future``: released
after adding, ``latest``: the newest one and future ones, ``none``) applied to the album
types chosen for the artist (studio albums only, by default: no singles, live records
or compilations). An album's track list comes from one edition (a MusicBrainz release),
picked automatically and changeable; it's fetched in the background, at MusicBrainz's
pace, only for albums that are wanted.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Any, Literal

import structlog
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from fetchbox.core.db import Database, utcnow
from fetchbox.core.errors import ConflictError, NotFoundError
from fetchbox.core.events import Actor, EventBus
from fetchbox.core.jobs import JobContext, JobRunner
from fetchbox.core.reading import UI_LANGUAGES
from fetchbox.core.schedules import ScheduleDef, Scheduler
from fetchbox.modules.media.models import ALBUM_KINDS, Album, Title, Track, WantedItem
from fetchbox.modules.media.service import GONE, MediaService, _invalid
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.fanart import ArtistArt
from fetchbox.providers.metadata.musicbrainz import (
    AlbumResult,
    ArtistLinks,
    ArtistResult,
    EditionResult,
    MusicBrainzClient,
    MusicBrainzError,
    TrackResult,
    _group,
    _same,
    cover_url,
    pick_edition,
)
from fetchbox.providers.metadata.open import _commons
from fetchbox.providers.metadata.wiki import About, Wiki

log = structlog.get_logger(__name__)


class MusicUnavailable(ConflictError):
    """MusicBrainz didn't answer (busy, down, unreachable): asking again later may work."""


def _problem(exc: MusicBrainzError) -> ConflictError:
    """MusicBrainz's answer as the API's 409: it has no such thing, or it didn't answer."""
    return ConflictError(exc.message) if exc.missing else MusicUnavailable(exc.message)


ABOUT_CACHE = 200  # Add's lookups kept
LINKS_KEEP = 24 * 3600.0  # what MusicBrainz links an artist to (their photo), kept a day
LINKS_CACHE = 1000
# fanart.tv's artwork for an artist (with the user's own key): kept a week; none there, a
# day (one may be added); fanart.tv not answering, a few minutes
ART_KEEP = 7 * 24 * 3600.0
ART_NONE_KEEP = 24 * 3600.0
ART_FAILED_KEEP = 300.0


def _key(text: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "", text.casefold())


ArtistMode = Literal["all", "future", "latest", "none"]
ARTIST_MODES: tuple[str, ...] = ("all", "future", "latest", "none")
DEFAULT_KINDS = ["album"]
EDITIONS_JOB = "music.editions"
REFRESH_JOB = "music.refresh"
DESCRIBE_JOB = "music.describe"
CATALOGUE_JOB = "music.catalogue"  # an artist's albums, after their page has opened
CATALOGUE_ATTEMPTS = 12  # (MusicBrainz busy: asked again, longer between, for hours)
# what the bell says of one that couldn't be added (fetchbox.core.lang words them)
NOT_FOUND = (
    "{name} by {artist} isn't on MusicBrainz, so it wasn't added: search the indexers for it on Add"
)
NO_ANSWER = (
    "{name} by {artist} wasn't added: MusicBrainz didn't answer for hours. Add it again later"
)
DESCRIBE_EVERY = timedelta(days=30)  # an artist's words and photos are fetched again after
# how the photos were found: by what MusicBrainz links (0.21.39; before, a Deezer artist of
# the name with one of their albums: a namesake's could be taken): ones found before, again
PHOTOS_BY = "links"
# how long a music search's answer waits for its artists' photos once the rest is in (the
# list asks for them after when they're later: the same lookup, not another), and how long
# a finished lookup is kept for that
PHOTOS_GRACE = 0.5
LINKING_KEEP = 60.0
FIND_KEEP = 30 * 60.0  # a search's answer kept: the same words again, at once
FIND_KEPT = 200  # (the most answers kept: the oldest go first)
DESCRIBE_BATCH = 20  # artists a run (MusicBrainz: a request a second); the next run goes on


def monitor_flags(
    mode: str, kinds: list[str], albums: list[tuple[str, str, date | None]], today: date
) -> dict[str, bool]:
    """(id, kind, release date) per album -> monitored, for an artist's mode and kinds."""
    chosen = [a for a in albums if a[1] in kinds]
    released = [a for a in chosen if a[2] is not None and a[2] <= today]
    latest = max(released, key=lambda a: a[2] or date.min, default=None)
    out = {}
    for aid, kind, released_on in albums:
        future = released_on is None or released_on > today
        out[aid] = kind in kinds and (
            mode == "all"
            or (mode == "future" and future)
            or (mode == "latest" and (future or (latest is not None and aid == latest[0])))
        )
    return out


def wanted_flags(
    mode: str, kinds: list[str], albums: list[AlbumResult], today: date
) -> dict[str, bool]:
    """Album id -> monitored, for a newly added artist."""
    return monitor_flags(mode, kinds, [(a.id, a.kind, a.release_date) for a in albums], today)


def _about(a: About | None) -> dict[str, dict[str, str]]:
    """Wikipedia's summaries, as kept in a title's or album's details: language -> text
    and the article's address."""
    return {lang: {"text": t, "url": u} for lang, (t, u) in (a.text if a else {}).items()}


class MusicService:
    def __init__(self, db: Database, bus: EventBus, jobs: JobRunner, media: MediaService) -> None:
        self.db = db
        self.bus = bus
        self.jobs = jobs
        self.media = media
        self.transport: Any = None  # tests: a fake MusicBrainz
        self.deezer_transport: Any = None  # tests: a fake Deezer
        self.wiki_transport: Any = None  # tests: a fake Wikidata and Wikipedia
        # a line in someone's bell: (user ids, kind, text) (set at startup)
        self.notify: Callable[[list[str], str, str], Awaitable[None]] | None = None
        self._about_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._links: dict[str, tuple[float, ArtistLinks]] = {}
        self._photos: dict[tuple[str, bool], tuple[float, str | None]] = {}
        # an album's track list before it's added (to choose songs), by (album, song)
        self._tracks: dict[tuple[str, str], tuple[float, list[TrackResult]]] = {}
        self._linkings: dict[str, asyncio.Task[Any]] = {}  # (_linking's, by their words)
        # (find's answers: by part, words and sources)
        self._found: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
        self.covers: Any = None  # (albums' covers, kept: the app's Covers)
        self.config: Any = None  # (the settings: the user's fanart.tv key; set at startup)
        self.fanart_transport: Any = None  # tests: a fake fanart.tv
        self._art: dict[str, tuple[float, float, ArtistArt]] = {}  # mbid -> (when, kept for, art)
        self.interval: float | None = None  # tests: no 1 s spacing
        self._locks: dict[str, asyncio.Lock] = {}

    def client(self) -> MusicBrainzClient:
        kw: dict[str, Any] = {"transport": self.transport}
        if self.interval is not None:
            kw["interval"] = self.interval
        return MusicBrainzClient(**kw)

    def register_jobs(self, scheduler: Scheduler) -> None:
        @self.jobs.handler(EDITIONS_JOB, queue="net", max_attempts=3)
        async def editions(ctx: JobContext) -> dict[str, Any]:
            return await self.fill_editions(progress=ctx.progress)

        @self.jobs.handler(REFRESH_JOB, queue="net", max_attempts=1)
        async def refresh(ctx: JobContext) -> dict[str, Any]:
            added = 0
            for t in await self.artists():
                try:
                    added += await self.refresh_artist(t.id)
                except MusicBrainzError as exc:
                    log.warning("music.refresh_failed", artist=t.name, error=exc.message)
            await self.fill_editions()
            return {"albums_added": added}

        @self.jobs.handler(CATALOGUE_JOB, queue="net", max_attempts=CATALOGUE_ATTEMPTS)
        async def catalogue(ctx: JobContext) -> dict[str, Any]:
            p = ctx.payload
            later = p.get("search_after")
            when = datetime.fromisoformat(later) if later else None
            n = await self.fill_catalogue(p["title_id"], p["monitor_mode"], p["kinds"], when)
            return {"albums_added": n}

        @self.jobs.handler(DESCRIBE_JOB, queue="net", max_attempts=1)
        async def describe(ctx: JobContext) -> dict[str, Any]:
            if tid := (ctx.payload or {}).get("title_id"):
                await self.describe(tid)
                return {"artists": 1}
            return await self.describe_stale()

        scheduler.define(
            ScheduleDef(
                "music_describe", DESCRIBE_JOB, timedelta(hours=6),
                "Artists' and albums' descriptions (Wikipedia) and artists' photos (Deezer, "
                "Wikimedia Commons)", run_at_start=True,
            )
        )  # fmt: skip
        scheduler.define(
            ScheduleDef(
                "music_refresh",
                REFRESH_JOB,
                timedelta(days=1),
                "Look for new albums of the artists in the library (MusicBrainz)",
            )
        )

    # ---- lookups ------------------------------------------------------------------------------

    async def search(self, query: str) -> list[ArtistResult]:
        mb = self.client()
        try:
            return await mb.search_artists(query)
        finally:
            await mb.aclose()

    def deezer(self) -> Any:
        from fetchbox.providers.metadata.deezer import Deezer

        return Deezer(transport=self.deezer_transport)

    async def albums_about(self, query: str) -> tuple[list[str], list[dict[str, Any]]]:
        """Albums about a subject ("christmas"): MusicBrainz's tag of those words, the most
        tagged first, each with its cover from the Cover Art Archive; (the subjects found,
        the albums). Several subjects ("christmas or winter"): the phrase if it's a tag,
        else each word's, taken in turn. None when nobody tagged any, or MusicBrainz
        doesn't answer (the name search is the one that matters)."""
        from fetchbox.modules.discovery.service import FILLER

        whole = " ".join(query.casefold().split())
        if not whole:
            return [], []
        mb = self.client()
        subjects: list[str] = []
        found: list[dict[str, Any]] = []
        try:
            found = await mb.albums_tagged(whole)
            if found:
                subjects = [whole]
            else:
                each = [w for w in whole.split() if w not in FILLER]
                lists: list[list[dict[str, Any]]] = []
                for w in each if len(each) > 1 else []:
                    got = await mb.albums_tagged(w, limit=12)
                    if got:
                        subjects.append(w)
                        lists.append(got)
                seen: set[str] = set()
                for row in zip(*[lst + [None] * (12 - len(lst)) for lst in lists], strict=False):
                    for a in row:
                        if a is not None and a["mbid"] not in seen:
                            seen.add(a["mbid"])
                            found.append(a)
        except MusicBrainzError:
            return [], []
        finally:
            await mb.aclose()
        for a in found:
            a["cover"] = f"https://coverartarchive.org/release-group/{a['mbid']}/front-250"
        return subjects, found

    async def find(
        self, query: str, part: Literal["all", "songs", "artists"] = "all"
    ) -> dict[str, Any]:
        """Songs, albums and artists for a search: songs and albums from Deezer (ranked by
        popularity, with covers), artists from MusicBrainz (what's added) with Deezer's
        photos. ``first``: which group answers the search best. ``part``: just the songs
        and albums (Deezer: quick), or just the artists (MusicBrainz: a request a second,
        can take seconds), asked side by side so the quick part isn't held up. An answer
        with nothing missing is kept a while: the same words again, at once."""
        # (each source as it is: another one put in, as tests do, is asked afresh)
        key = (part, _key(query), id(self.transport), id(self.deezer_transport))
        kept = self._found.get(key)
        if kept is not None and time.monotonic() - kept[0] < FIND_KEEP:
            return kept[1]
        got = await self._find(query, part)
        if not got["problem"]:
            if len(self._found) >= FIND_KEPT:
                self._found.pop(min(self._found, key=lambda k: self._found[k][0]))
            self._found[key] = (time.monotonic(), got)
        return got

    async def _find(self, query: str, part: str) -> dict[str, Any]:
        from fetchbox.providers.metadata.deezer import DeezerError

        songs_too = part != "artists"
        artists_too = part != "songs"
        dz = self.deezer()
        mb = self.client()

        async def deezer() -> Any:
            if not songs_too:
                return ([], [], [])
            try:
                return await dz.search(query)
            except DeezerError as exc:
                return exc

        async def artists() -> Any:
            if not artists_too:
                return []
            try:
                return await mb.search_artists(query)
            except MusicBrainzError as exc:
                return exc

        # the artists' photos meanwhile, not after (asked while its search is still out)
        linking = self._linking(query) if artists_too else None
        try:
            found, people = await asyncio.gather(deezer(), artists())
        finally:
            await dz.aclose()
            await mb.aclose()
        # with the answer when they're there by then; never holding it up long: a late
        # lookup carries on, and the list's photos (photos()) wait for it, not ask again
        pics = None
        if linking is not None:
            done, _ = await asyncio.wait({linking}, timeout=PHOTOS_GRACE)
            pics = linking.result() if linking in done else None
        problems = []
        if isinstance(people, Exception):
            problems.append("MusicBrainz didn't answer, so no artists")
        if isinstance(found, Exception):
            problems.append("Deezer didn't answer, so no songs or albums")
        songs, records, dz_artists = ([], [], []) if isinstance(found, Exception) else found
        people = [] if isinstance(people, Exception) else people
        if not songs_too and pics is not None:
            dz_artists = pics[0]  # (the artists alone: Deezer's, from the photos' lookup)
        # MusicBrainz's matches, the Deezer-known (popular) ones and exact names first
        known: dict[str, int] = {}
        for i, a in enumerate(dz_artists):
            known.setdefault(_key(a.name), i)  # (two of one name: the more popular one's place)
        people = [a for a in people if a.score >= 60]
        people.sort(key=lambda a: (_key(a.name) != _key(query), known.get(_key(a.name), 99),
                                   -a.score))  # fmt: skip
        q = _key(query)
        first = "songs"
        if people and _key(people[0].name) == q and (known.get(q, 99) == 0 or not songs_too):
            first = "artists"
        elif records and _key(records[0].title) == q and not (songs and _key(songs[0].title) == q):
            first = "albums"
        people = people[:8]
        # (no photo by name: a namesake's could be taken, as another U2's once was; only
        # what MusicBrainz links each to, as photos())
        photos = self._linked(*pics, {a.id for a in people}) if pics is not None else {}
        return {
            "songs": songs,
            "albums": records,
            "artists": [(a, photos.get(a.id)) for a in people],
            "photos": pics is not None or not artists_too,
            "first": first,
            "problem": "; ".join(problems) or None,
        }

    async def find_song(self, title: str, artist: str, isrc: str | None) -> Any:
        from fetchbox.providers.metadata.musicbrainz import find_song

        mb = self.client()
        try:
            return await find_song(mb, title, artist, isrc)
        except MusicBrainzError as exc:
            raise _problem(exc) from None
        finally:
            await mb.aclose()

    async def find_album(
        self, *, mbid: str | None = None, title: str | None = None, artist: str | None = None
    ) -> tuple[ArtistResult, AlbumResult] | None:
        """An album (release group) and its artist: by its MusicBrainz id, or its name and
        the artist's (an edition's extras, "Deluxe", left out)."""
        from fetchbox.providers.metadata.deezer import plain

        mb = self.client()
        try:
            if mbid:
                g = await mb._get(f"/release-group/{mbid}", inc="artists")
                credit = [c.get("artist") for c in g.get("artist-credit") or [] if c.get("artist")]
                if not credit:
                    return None
                a = credit[0]
                return (ArtistResult(id=a["id"], name=a.get("name") or "?",
                                     sort_name=a.get("sort-name") or a.get("name") or "?",
                                     type=a.get("type"), country=a.get("country"),
                                     disambiguation=a.get("disambiguation") or "",
                                     begin_year=None), _group(g))  # fmt: skip
            if title and artist:
                return await mb.find_album(artist, plain(title), min_score=85)
            return None
        except MusicBrainzError as exc:
            raise _problem(exc) from None
        finally:
            await mb.aclose()

    async def have(self, artist_mbid: str, album_mbid: str, recording: str | None,
                   song_title: str | None = None) -> str | None:  # fmt: skip
        """What of it the library has or wants: "album" (all of it), "song" (that song),
        "wanted" (on its way), or None."""
        async with self.db.sessionmaker() as s:
            row = (
                await s.execute(
                    select(Album, WantedItem)
                    .join(Title, Title.id == Album.title_id)
                    .join(WantedItem, WantedItem.album_id == Album.id)
                    .where(
                        Title.kind == "music", Title.mbid == artist_mbid, Album.mbid == album_mbid
                    )
                )
            ).first()
        if row is None:
            return None
        album, w = row
        covered = album.songs is None or any(
            (recording is not None and x.get("recording") == recording)
            or (song_title is not None and _same(x.get("title") or "", song_title))
            for x in album.songs
        )
        if not w.monitored or not covered:
            return None
        if w.state != "acquired":
            return "wanted"
        return "album" if album.songs is None else "song"

    async def artists(self) -> list[Title]:
        async with self.db.sessionmaker() as s:
            return list((await s.execute(select(Title).where(Title.kind == "music"))).scalars())

    async def albums(self, title_id: str) -> list[tuple[Album, WantedItem, list[Track]]]:
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(Album, WantedItem)
                    .join(WantedItem, WantedItem.album_id == Album.id)
                    .where(Album.title_id == title_id)
                    .order_by(Album.release_date.desc().nulls_first(), Album.name)
                )
            ).all()
            tracks: dict[str, list[Track]] = {}
            ids = [a.id for a, _ in rows]
            if ids:
                for t in (
                    await s.execute(
                        select(Track)
                        .where(Track.album_id.in_(ids))
                        .order_by(Track.disc, Track.number)
                    )
                ).scalars():
                    tracks.setdefault(t.album_id, []).append(t)
        return [(a, w, tracks.get(a.id, [])) for a, w in rows]

    # ---- add / refresh -----------------------------------------------------------------------

    async def add_artist(
        self,
        mbid: str,
        *,
        profile_id: str,
        monitor_mode: str = "all",
        album_kinds: list[str] | None = None,
        actor: Actor,
        search_after: datetime | None = None,
        folder: Callable[[], Awaitable[str | None]] | None = None,
        title_folder: str | None = None,
        catalogue_later: bool = False,
        with_album: AlbumResult | None = None,
    ) -> Title:
        """The artist and all their albums, the chosen kinds wanted per ``monitor_mode``.
        ``catalogue_later``: the artist (and ``with_album``) now, so their page can open
        at once; the rest of their albums loaded by a job (many MusicBrainz requests)."""
        if monitor_mode not in ARTIST_MODES:
            raise _invalid("body.monitor_mode", f"one of {', '.join(ARTIST_MODES)}")
        kinds = list(album_kinds or DEFAULT_KINDS)
        if bad := [k for k in kinds if k not in ALBUM_KINDS]:
            raise _invalid("body.album_kinds", f"unknown: {', '.join(bad)}")
        profile_id = await self.media._check_profile(profile_id, "music")
        async with self.db.sessionmaker() as s:
            dup = (
                await s.execute(select(Title).where(Title.kind == "music", Title.mbid == mbid))
            ).scalar_one_or_none()
            if dup is not None:
                raise ConflictError(f"{dup.name} is already in the library: {dup.id}")
        mb = self.client()
        try:
            artist = await mb.artist(mbid)
            albums = [] if catalogue_later else await mb.albums(mbid)
        except MusicBrainzError as exc:
            raise _problem(exc) from None
        finally:
            await mb.aclose()
        if with_album is not None and all(a.id != with_album.id for a in albums):
            albums.append(with_album)
        flags = wanted_flags(monitor_mode, kinds, albums, utcnow().date())
        destination_id = await folder() if folder else None  # its own library folder
        title = Title(
            kind="music",
            destination_id=destination_id,
            folder=title_folder,
            mbid=artist.id,
            name=artist.name,
            sort_name=artist.sort_name,
            year=artist.begin_year,
            profile_id=profile_id,
            monitor_mode=monitor_mode,
            refreshed_at=utcnow(),
            meta={
                # its photo: the one already found for it (its search's, its dialog's), at
                # once; else fetched next (describe); never an album's cover
                "poster_url": self.kept_photo(mbid),
                "album_kinds": kinds,
                "type": artist.type,
                "country": artist.country,
                "disambiguation": artist.disambiguation,
            },
        )
        async with self.db.sessionmaker() as s:
            s.add(title)
            await s.flush()
            for a in albums:
                await self._add_album(s, title, a, flags[a.id], search_after)
            try:
                await s.commit()
            except IntegrityError:
                await s.rollback()
                raise ConflictError(f"{artist.name} is already in the library") from None
        await self.media._emit("title.added", title, actor, albums=len(albums))
        if catalogue_later:
            await self.jobs.enqueue(CATALOGUE_JOB, {
                "title_id": title.id, "monitor_mode": monitor_mode, "kinds": kinds,
                "search_after": search_after.isoformat() if search_after else None,
            }, dedupe_key=f"{CATALOGUE_JOB}:{title.id}")  # fmt: skip
        await self.jobs.enqueue(EDITIONS_JOB, {}, dedupe_key=EDITIONS_JOB)
        await self.jobs.enqueue(DESCRIBE_JOB, {"title_id": title.id},
                                dedupe_key=f"{DESCRIBE_JOB}:{title.id}")  # fmt: skip
        self._warm_covers([a.id for a in albums])
        return title

    def _warm_covers(self, albums: list[str]) -> None:
        """Their covers fetched meanwhile, for the artist's page (kept by Fetchbox)."""
        if self.covers is not None:
            self.covers.warm(albums)

    async def fill_catalogue(
        self, title_id: str, monitor_mode: str, kinds: list[str], search_after: datetime | None
    ) -> int:
        """An artist added with ``catalogue_later``: the rest of their albums, wanted per
        the mode and kinds they were added with (as adding them all at once would)."""
        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None or not title.mbid:
                return 0
            mbid = title.mbid
        mb = self.client()
        try:
            albums = await mb.albums(mbid)
        except MusicBrainzError as exc:
            raise _problem(exc) from None  # (busy: the job tries again later)
        finally:
            await mb.aclose()
        flags = wanted_flags(monitor_mode, kinds, albums, utcnow().date())
        async with self.db.sessionmaker() as s:
            t = await s.get(Title, title_id)
            if t is None:
                return 0
            known = set(
                (await s.execute(select(Album.mbid).where(Album.title_id == title_id))).scalars()
            )
            new = [a for a in albums if a.id not in known]
            for a in new:
                await self._add_album(s, t, a, flags[a.id], search_after)
            t.refreshed_at = utcnow()
            if (t.meta or {}).get(GONE):  # (found again)
                t.meta = {k: v for k, v in (t.meta or {}).items() if k != GONE}
            await s.commit()
        await self.jobs.enqueue(EDITIONS_JOB, {}, dedupe_key=EDITIONS_JOB)
        self._warm_covers([a.id for a in new])
        return len(new)

    async def want(
        self,
        artist_mbid: str,
        album_mbid: str,
        *,
        song: dict[str, str] | None = None,
        songs: list[dict[str, str]] | None = None,
        profile_id: str,
        actor: Actor,
        search_after: datetime | None = None,
        folder: Callable[[], Awaitable[str | None]] | None = None,
        title_folder: str | None = None,
        catalogue_later: bool = False,
    ) -> tuple[Title, Album]:
        """One album, or some songs of it (``song``, or ``songs``: each ``{"recording",
        "title"}``), and nothing else of the artist's: the artist is added first when new,
        with nothing else wanted."""
        picked = [*(songs or []), *([song] if song else [])] or None
        async with self.db.sessionmaker() as s:
            title = (
                await s.execute(
                    select(Title).where(Title.kind == "music", Title.mbid == artist_mbid)
                )
            ).scalar_one_or_none()
        if title is None:
            first = None
            if catalogue_later:  # just this album now: the rest loaded after its page opens
                mb = self.client()
                try:
                    first = _group(await mb._get(f"/release-group/{album_mbid}"))
                except MusicBrainzError as exc:
                    raise _problem(exc) from None
                finally:
                    await mb.aclose()
            try:
                title = await self.add_artist(
                    artist_mbid, profile_id=profile_id, monitor_mode="none", actor=actor,
                    search_after=search_after, folder=folder, title_folder=title_folder,
                    catalogue_later=catalogue_later, with_album=first,
                )  # fmt: skip
            except ConflictError:  # added meanwhile; else (MusicBrainz) as it is
                async with self.db.sessionmaker() as s:
                    found = (
                        await s.execute(
                            select(Title).where(Title.kind == "music", Title.mbid == artist_mbid)
                        )
                    ).scalar_one_or_none()
                if found is None:
                    raise
                title = found
        async with self.db.sessionmaker() as s:
            album = (
                await s.execute(
                    select(Album).where(Album.title_id == title.id, Album.mbid == album_mbid)
                )
            ).scalar_one_or_none()
        if album is None:  # (credited to someone else too: not in the artist's own list)
            mb = self.client()
            try:
                g = await mb._get(f"/release-group/{album_mbid}")
            except MusicBrainzError as exc:
                raise _problem(exc) from None
            finally:
                await mb.aclose()
            async with self.db.sessionmaker() as s:
                await self._add_album(s, title, _group(g), False, search_after)
                await s.commit()
                album = (
                    await s.execute(
                        select(Album).where(Album.title_id == title.id, Album.mbid == album_mbid)
                    )
                ).scalar_one()
        lock = self._locks.setdefault(album.id, asyncio.Lock())
        async with lock:
            async with self.db.sessionmaker() as s:
                album = await s.get(Album, album.id)
                assert album is not None
                w = (
                    await s.execute(select(WantedItem).where(WantedItem.album_id == album.id))
                ).scalar_one()
                whole_wanted = album.songs is None and w.monitored
                if picked is None:
                    if album.songs is not None and w.state == "acquired" and w.lock == "acquired":
                        w.state, w.lock = "missing", None  # (some songs here: the rest got)
                    album.songs = None
                elif not whole_wanted:
                    have = list(album.songs or [])
                    for x in picked:
                        if not any(h.get("recording") == x["recording"] for h in have):
                            have.append({"recording": x["recording"], "title": x["title"]})
                    album.songs = have
                    if w.state == "acquired" and w.lock == "acquired":
                        # another song of an album already here: downloaded again for it
                        w.state, w.lock = "missing", None
                w.monitored = True
                w.next_search_at = search_after
                await s.commit()
                songs = album.songs
                edition = album.edition_mbid
            if songs:
                await self._edition_with(album.id, songs, edition)
        if not songs and edition is None:
            await self.jobs.enqueue(EDITIONS_JOB, {}, dedupe_key=EDITIONS_JOB)
        await self.media._emit("album.wanted", title, actor, album=album.name,
                               album_id=album.id,
                               songs=[x["title"] for x in songs or []])  # fmt: skip
        return title, await self._album(album.id)

    async def album_of(
        self, artist_mbid: str, album_mbid: str
    ) -> tuple[Album, WantedItem, list[Track]] | None:
        """The library's album (by its artist's and its MusicBrainz ids), its wanted item and
        its track list; None when it isn't in the library."""
        async with self.db.sessionmaker() as s:
            row = (
                await s.execute(
                    select(Album, WantedItem)
                    .join(Title, Title.id == Album.title_id)
                    .join(WantedItem, WantedItem.album_id == Album.id)
                    .where(
                        Title.kind == "music", Title.mbid == artist_mbid, Album.mbid == album_mbid
                    )
                )
            ).first()
            if row is None:
                return None
            tracks = list(
                (
                    await s.execute(
                        select(Track)
                        .where(Track.album_id == row[0].id)
                        .order_by(Track.disc, Track.number)
                    )
                ).scalars()
            )
        return row[0], row[1], tracks

    async def set_songs(
        self,
        title_id: str,
        album_id: str,
        songs: list[dict[str, str]] | None,
        *,
        here: set[str],
        search_after: datetime | None,
        actor: Actor,
        add: bool = False,
    ) -> list[str]:
        """The songs of an album wanted, as ticked on its artist's page: ``None`` all of it,
        ``[]`` none (no longer monitored; its files stay, counted as here), else just those
        (``add``: those as well as the ones wanted already; all of it wanted: unchanged).
        A song newly wanted that isn't here (``here``: the tracks with a file) is looked
        for; the album counts as here once every song wanted is. Returns the tracks no
        longer wanted (their ids), for their files to go when asked."""

        def wants(t: Track, picked: list[dict[str, str]]) -> bool:
            return any((t.recording_mbid is not None and x["recording"] == t.recording_mbid)
                       or _same(x["title"], t.name) for x in picked)  # fmt: skip

        lock = self._locks.setdefault(album_id, asyncio.Lock())
        async with lock:
            async with self.db.sessionmaker() as s:
                album = await s.get(Album, album_id)
                title = await s.get(Title, title_id)
                if album is None or title is None or album.title_id != title_id:
                    raise NotFoundError("album", album_id)
                w = (
                    await s.execute(select(WantedItem).where(WantedItem.album_id == album_id))
                ).scalar_one()
                tracks = list(
                    (await s.execute(select(Track).where(Track.album_id == album_id))).scalars()
                )
                was = album.songs
                before = [t for t in tracks if w.monitored and (was is None or wants(t, was))]
                if add and songs is not None and w.monitored:
                    songs = None if was is None else [*was, *songs]
                if songs is not None and tracks and all(wants(t, songs) for t in tracks):
                    songs = None  # (every song ticked: the album)
                if songs == []:
                    w.monitored = False
                    album.songs = None
                    after: list[Track] = []
                else:
                    if songs is None:
                        album.songs = None
                    else:
                        kept: list[dict[str, str]] = []
                        for x in songs:
                            if not any(k["recording"] == x["recording"] for k in kept):
                                kept.append({"recording": x["recording"], "title": x["title"]})
                        album.songs = kept
                    w.monitored = True
                    after = [t for t in tracks if album.songs is None or wants(t, album.songs)]
                    new = [t for t in after if t not in before]
                    short = [t for t in after if t.id not in here]
                    if short and w.state == "acquired":  # more wanted than here: got
                        w.state, w.lock = "missing", None
                    elif not short and after and w.state == "missing" and here:
                        w.state, w.lock = "acquired", "acquired"  # (every one wanted: here)
                    if w.state == "missing" and (new or not before):
                        w.next_search_at = search_after
                w.version += 1
                await s.commit()
                picked = album.songs
                edition = album.edition_mbid
                name = album.name
            if picked:
                await self._edition_with(album_id, picked, edition)
        if w.monitored:
            await self.media._emit("album.wanted", title, actor, album=name, album_id=album_id,
                                   songs=[x["title"] for x in picked or []])  # fmt: skip
        else:
            await self.media._emit("title.updated", title, actor, fields=[f"{name} monitored"])
        return [t.id for t in before if t not in after]

    async def album_tracks(
        self, album_mbid: str, recording: str | None = None
    ) -> list[TrackResult]:
        """An album's track list (by its MusicBrainz id), to choose songs from before adding
        it: its standard edition's, or (a song searched for) the edition with that song on
        it. Kept a day."""
        key = (album_mbid, recording or "")
        kept = self._tracks.get(key)
        if kept is not None and time.monotonic() - kept[0] < LINKS_KEEP:
            return kept[1]
        mb = self.client()
        try:
            eds = await mb.editions(album_mbid)
        except MusicBrainzError as exc:
            raise _problem(exc) from None
        finally:
            await mb.aclose()
        fits = [e for e in eds if any(t.recording_id == recording for t in e.tracks)]
        chosen = pick_edition(fits or eds) if recording else pick_edition(eds)
        got = list(chosen.tracks) if chosen else []
        if len(self._tracks) > 200:
            self._tracks.pop(next(iter(self._tracks)))
        self._tracks[key] = (time.monotonic(), got)
        return got

    async def album_item(self, title_id: str, album_id: str) -> str:
        """The album's wanted item (the album is this artist's: else not found)."""
        async with self.db.sessionmaker() as s:
            album = await s.get(Album, album_id)
            if album is None or album.title_id != title_id:
                raise NotFoundError("album", album_id)
            w = (
                await s.execute(select(WantedItem.id).where(WantedItem.album_id == album_id))
            ).scalar_one()
        return str(w)

    async def unwant_album(self, title_id: str, album_id: str, *, actor: Actor) -> None:
        """An album (or the songs of it wanted) taken off: no longer wanted or looked for,
        and not counted as here (its files are gone or forgotten by then). It stays in the
        artist's list, to want again."""
        async with self.db.sessionmaker() as s:
            album = await s.get(Album, album_id)
            title = await s.get(Title, title_id)
            if album is None or title is None or album.title_id != title_id:
                raise NotFoundError("album", album_id)
            w = (
                await s.execute(select(WantedItem).where(WantedItem.album_id == album_id))
            ).scalar_one()
            album.songs = None
            w.monitored = False
            w.state, w.lock, w.next_search_at = "missing", None, None
            await s.commit()
            name = album.name
        await self.media._emit("album.removed", title, actor, album=name, album_id=album_id)

    async def skip_for(self, grab_id: str, paths: list[str]) -> list[str] | str:
        """A torrent's files to skip: of an album, those of songs it isn't for (not wanted,
        here already when a search found it, or not the song it was chosen for)."""
        from fetchbox.modules.library import music_files as mfiles
        from fetchbox.modules.library.models import MediaFile, MediaFileItem
        from fetchbox.modules.releases.models import Grab, GrabItem

        async with self.db.sessionmaker() as s:
            rows_ = (
                await s.execute(
                    select(Album, WantedItem.id)
                    .join(WantedItem, WantedItem.album_id == Album.id)
                    .join(GrabItem, GrabItem.wanted_item_id == WantedItem.id)
                    .where(GrabItem.grab_id == grab_id)
                )
            ).all()
            grab = await s.get(Grab, grab_id)
            if len(rows_) != 1 or grab is None:
                return []
            album, item = rows_[0]
            chosen = (grab.release or {}).get("songs") or None
            if not album.songs and not chosen and grab.reason not in ("search", "rss"):
                return []
            rows = list(
                (
                    await s.execute(
                        select(Track)
                        .where(Track.album_id == album.id)
                        .order_by(Track.disc, Track.number)
                    )
                ).scalars()
            )
            here = {
                str(t)
                for t in (
                    await s.execute(
                        select(MediaFile.track_id)
                        .join(MediaFileItem, MediaFileItem.media_file_id == MediaFile.id)
                        .where(
                            MediaFileItem.wanted_item_id == item, MediaFile.track_id.is_not(None)
                        )
                    )
                ).scalars()
            }
        every = [mfiles.WantedTrack(t.id, t.disc, t.number, t.name, t.length_ms) for t in rows]
        songs = mfiles.to_take(every, rows, album.songs, chosen=chosen, reason=grab.reason,
                               here=here)  # fmt: skip
        if not songs or len(songs) == len(every):
            return []
        return mfiles.files_to_skip(paths, every, songs)

    async def _edition_with(
        self, album_id: str, songs: list[dict[str, str]], edition: str | None
    ) -> None:
        """An edition whose track list has every wanted song (the chosen one if it does)."""

        def has(tracks: list[tuple[str | None, str]]) -> bool:
            return all(any(r == x["recording"] or _same(n, x["title"]) for r, n in tracks)
                       for x in songs)  # fmt: skip

        if edition is not None:
            async with self.db.sessionmaker() as s:
                rows = (
                    await s.execute(
                        select(Track.recording_mbid, Track.name).where(Track.album_id == album_id)
                    )
                ).all()
            if rows and has([(r, n) for r, n in rows]):
                return
        eds = await self.editions(album_id)
        fits = [e for e in eds if has([(t.recording_id, t.title) for t in e.tracks])]
        chosen = pick_edition(fits or eds)
        if chosen is not None:
            await self._choose(album_id, chosen.id, False)

    async def _add_album(
        self, s: Any, title: Title, a: AlbumResult, monitored: bool, search_after: datetime | None
    ) -> None:
        album = Album(
            title_id=title.id,
            mbid=a.id,
            name=a.title,
            kind=a.kind,
            secondary_types=a.secondary_types,
            release_date=a.release_date,
            meta={
                "cover": cover_url(a.id),
                "primary_type": a.primary_type,
                "wikidata": a.wikidata,
            },
        )
        s.add(album)
        await s.flush()
        s.add(
            WantedItem(
                title_id=title.id,
                album_id=album.id,
                monitored=monitored,
                next_search_at=search_after,
            )
        )

    # ---- added in the background ---------------------------------------------------------------

    async def add_later(self, payload: dict[str, Any], *, last: bool = False) -> dict[str, Any]:
        """A song or album (``what``) found on MusicBrainz by ``find`` (a song's title,
        artist and ISRC; an album's id, or its title and artist), or already known
        (``pick``), then added as ``want`` adds it. Nothing found: said to who added it
        (the bell). MusicBrainz not answering: raised, so the job tries again later; at the
        last try, said too."""
        what, f = payload.get("what"), payload.get("find") or {}
        name, artist = str(f.get("title") or ""), str(f.get("artist") or "")
        user = payload.get("user")
        try:
            pick = payload.get("pick")
            if not pick:
                pick = await self._pick(what, f)
                if pick is None:
                    await self._tell(
                        user, "music_not_found", NOT_FOUND.format(name=name, artist=artist)
                    )
                    return {"added": False, "why": "not on MusicBrainz"}
            later = payload.get("search_after")
            dest = payload.get("destination_id")

            async def folder() -> str | None:
                return str(dest) if dest else None

            t, _ = await self.want(
                pick["artist_mbid"], pick["album_mbid"], song=pick.get("song"),
                songs=pick.get("songs"),
                profile_id=payload["profile_id"], actor=Actor(**(payload.get("actor") or {})),
                search_after=datetime.fromisoformat(later) if later else None,
                folder=folder, title_folder=payload.get("title_folder"), catalogue_later=True,
            )  # fmt: skip
            return {"added": True, "title_id": t.id}
        except MusicUnavailable:
            if last:
                await self._tell(user, "music_failed", NO_ANSWER.format(name=name, artist=artist))
            raise
        except ConflictError as exc:  # MusicBrainz has no such thing (an id it doesn't know)
            await self._tell(user, "music_not_found", NOT_FOUND.format(name=name, artist=artist))
            return {"added": False, "why": exc.problem.detail}

    async def _pick(self, what: Any, f: dict[str, Any]) -> dict[str, Any] | None:
        if what == "song":
            p = await self.find_song(str(f.get("title") or ""), str(f.get("artist") or ""),
                                     f.get("isrc"))  # fmt: skip
            if p is None:
                return None
            return {"artist_mbid": p.artist.id, "album_mbid": p.album.id,
                    "song": {"recording": p.recording_id, "title": p.title}}  # fmt: skip
        got = await self.find_album(mbid=f.get("mbid"), title=f.get("title"),
                                    artist=f.get("artist"))  # fmt: skip
        if got is None:
            return None
        a, g = got
        return {"artist_mbid": a.id, "album_mbid": g.id, "song": None}

    async def _tell(self, user: Any, kind: str, text: str) -> None:
        """A line in the bell of who added it (none for an API key)."""
        if user and self.notify is not None:
            try:
                await self.notify([str(user)], kind, text)
            except Exception:
                log.warning("music.notice_failed", kind=kind)

    # ---- words and pictures -------------------------------------------------------------------

    def wiki(self) -> Wiki:
        return Wiki(transport=self.wiki_transport)

    async def describe(self, title_id: str) -> None:
        """The artist's and their albums' Wikipedia summaries (each language Fetchbox is
        read in), and the artist's photos: Deezer's (when that Deezer artist has one of
        their albums) and Wikimedia Commons'. The artist's picture is the photo, however
        they were added (an album's cover shows in their list); one chosen shows over it."""
        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None or title.kind != "music" or not title.mbid:
                return
            mbid, name = title.mbid, title.name
        links = await self.links(mbid, fresh=True)
        qid = links.wikidata
        # the photo first, saved on its own: it doesn't wait for their albums and
        # Wikipedia (a new artist's page shows it sooner), nor go unsaved when they fail
        dz = self.deezer()
        try:
            photo = await dz.linked_photo(await self.own_deezer(mbid, links))
        finally:
            await dz.aclose()
        if photo or links.commons:
            await self._save_meta(title_id, poster_url=photo or _commons(links.commons))
        mb = self.client()
        try:
            groups = await mb.albums(mbid)
        finally:
            await mb.aclose()
        album_items = {g.id: g.wikidata for g in groups if g.wikidata}
        wiki = self.wiki()
        try:
            about = await wiki.about([q for q in [qid, *album_items.values()] if q],
                                     list(UI_LANGUAGES))  # fmt: skip
        except MetadataError as exc:
            log.info("music.describe_failed", artist=name, error=exc.message)
            return  # (tried again at the next run)
        finally:
            await wiki.aclose()
        mine = about.get(qid or "")
        photos = {k: v for k, v in {
            "deezer": photo,
            "commons": _commons(links.commons) or (mine.image_url() if mine else None),
        }.items() if v}  # fmt: skip
        words = _about(mine)
        for attempt in range(3):
            try:
                async with self.db.sessionmaker() as s:
                    t = await s.get(Title, title_id)
                    if t is None:
                        return
                    meta = dict(t.meta or {})
                    meta.update(about=words, photos=photos, wikidata=qid, photos_by=PHOTOS_BY,
                                described_at=utcnow().isoformat())  # fmt: skip
                    meta["overview"] = (words.get("en") or {}).get("text") or ""
                    # the artist's own picture, however they were added (a song's, an
                    # album's cover is in their list of albums); one chosen stays over it
                    meta.pop("picture_from", None)
                    meta["poster_url"] = photos.get("deezer") or photos.get("commons")
                    t.meta = meta
                    rows = await s.execute(select(Album).where(Album.title_id == title_id))
                    for a in rows.scalars():
                        item = album_items.get(a.mbid) or (a.meta or {}).get("wikidata")
                        a.meta = {**(a.meta or {}), "wikidata": item,
                                  "about": _about(about.get(item or ""))}  # fmt: skip
                    await s.commit()
                return
            except StaleDataError:  # changed meanwhile (a picture chosen): on the new version
                if attempt == 2:
                    raise

    async def _save_meta(self, title_id: str, **fields: Any) -> None:
        """Set some of a title's details (on the newest version, when changed meanwhile)."""
        for attempt in range(3):
            try:
                async with self.db.sessionmaker() as s:
                    t = await s.get(Title, title_id)
                    if t is None:
                        return
                    t.meta = {**(t.meta or {}), **fields}
                    await s.commit()
                return
            except StaleDataError:
                if attempt == 2:
                    raise

    def kept_photo(self, mbid: str) -> str | None:
        """The artist's photo, when found lately (large, else small); never asked for."""
        for big in (True, False):
            kept = self._photos.get((mbid, big))
            if kept is not None and kept[1] and time.monotonic() - kept[0] < LINKS_KEEP:
                return kept[1]
        return None

    async def describe_stale(self) -> dict[str, Any]:
        """Describe the artists never described, or not for a while (a batch a run)."""
        cutoff = (utcnow() - DESCRIBE_EVERY).isoformat()
        stale = [t for t in await self.artists()
                 if str((t.meta or {}).get("described_at") or "") < cutoff
                 or (t.meta or {}).get("photos_by") != PHOTOS_BY]  # fmt: skip
        done = 0
        for t in stale[:DESCRIBE_BATCH]:
            try:
                await self.describe(t.id)
                done += 1
            except MusicBrainzError as exc:
                log.info("music.describe_failed", artist=t.name, error=exc.message)
        if len(stale) > DESCRIBE_BATCH:
            await self.jobs.enqueue(DESCRIBE_JOB, {}, dedupe_key=DESCRIBE_JOB,
                                    run_after=utcnow() + timedelta(minutes=1))  # fmt: skip
        return {"artists": done, "left": max(0, len(stale) - DESCRIBE_BATCH)}

    async def about(self, artist_mbid: str | None, album_mbid: str | None) -> dict[str, Any]:
        """An artist's and an album's Wikipedia summaries, for one not in the library yet
        (Add's dialog); kept a while."""
        key = (artist_mbid or "", album_mbid or "")
        if (hit := self._about_cache.get(key)) is not None:
            return hit
        links = await self.links(artist_mbid) if artist_mbid else ArtistLinks()
        qid = links.wikidata
        mb = self.client()
        try:
            album_qid = await mb.album_wikidata(album_mbid) if album_mbid else None
        finally:
            await mb.aclose()
        wiki = self.wiki()
        try:
            got = await wiki.about([q for q in (qid, album_qid) if q], list(UI_LANGUAGES))
        finally:
            await wiki.aclose()
        mine = got.get(qid or "")
        out = {
            "artist": _about(mine),
            "album": _about(got.get(album_qid or "")),
            "photo": await self.photo(artist_mbid, links=links, wiki=mine) if artist_mbid else None,
        }
        if len(self._about_cache) >= ABOUT_CACHE:
            self._about_cache.pop(next(iter(self._about_cache)))
        self._about_cache[key] = out
        return out

    async def links(self, mbid: str, *, fresh: bool = False) -> ArtistLinks:
        """What MusicBrainz links an artist to (kept a day)."""
        kept = self._links.get(mbid)
        if not fresh and kept is not None and time.monotonic() - kept[0] < LINKS_KEEP:
            return kept[1]
        mb = self.client()
        try:
            links = await mb.artist_links(mbid)
        finally:
            await mb.aclose()
        if len(self._links) >= LINKS_CACHE:
            self._links.pop(next(iter(self._links)))
        self._links[mbid] = (time.monotonic(), links)
        return links

    async def photo(
        self, mbid: str, *, big: bool = True, links: ArtistLinks | None = None,
        wiki: Any = None,
    ) -> str | None:  # fmt: skip
        """The artist's photo, only from what MusicBrainz links to them, so never another
        artist's (a namesake's: two U2s on Deezer): the Deezer artist it links to them alone
        (the most listened to, of several), else their Wikimedia Commons picture, else the one on
        their Wikidata item (``wiki``: it, when read already); else None. Kept a day."""
        key = (mbid, big)
        kept = self._photos.get(key)
        if kept is not None and time.monotonic() - kept[0] < LINKS_KEEP and kept[1]:
            return kept[1]
        links = links or await self.links(mbid)
        dz = self.deezer()
        try:
            got: str | None = await dz.linked_photo(await self.own_deezer(mbid, links), big=big)
        finally:
            await dz.aclose()
        got = got or _commons(links.commons, 500 if big else 250)
        got = got or (wiki.image_url() if wiki is not None else None)
        if not got and (art := await self.art(mbid)) is not None and art.photos:
            got = art.photos[0]  # (fanart.tv's, by the same id: with the user's own key)
        if len(self._photos) >= LINKS_CACHE:
            self._photos.pop(next(iter(self._photos)))
        self._photos[key] = (time.monotonic(), got)
        return got

    def fanart_keys(self) -> tuple[str, str] | None:
        """fanart.tv's two keys: Fetchbox's project key (a release carries it) and the
        user's own personal key (Settings > Posters & info). None without both: fanart.tv
        is then never asked."""
        from fetchbox.built_in import fanart_project_key

        project = fanart_project_key()
        cfg = self.config.current if self.config is not None else None
        personal = cfg.fanart.personal_key if cfg is not None else None
        if not project or personal is None:
            return None
        return project, personal.get_secret_value()

    async def art(self, mbid: str) -> ArtistArt | None:
        """fanart.tv's artwork for an artist (by their MusicBrainz id): backgrounds, photos,
        their albums' disc images. None when it isn't on (no personal key, or a copy with no
        project key); its nothing when fanart.tv has none or can't be reached."""
        from fetchbox.providers.metadata.fanart import NONE, Fanart, FanartError

        keys = self.fanart_keys()
        if keys is None:
            return None
        kept = self._art.get(mbid)
        if kept is not None and time.monotonic() - kept[0] < kept[1]:
            return kept[2]
        async with self._locks.setdefault(f"art:{mbid}", asyncio.Lock()):
            kept = self._art.get(mbid)
            if kept is not None and time.monotonic() - kept[0] < kept[1]:
                return kept[2]
            client = Fanart(*keys, transport=self.fanart_transport)
            try:
                got = await client.artist(mbid)
                keep = ART_KEEP if got != NONE else ART_NONE_KEEP
            except FanartError as exc:
                log.info("music.fanart_failed", error=exc.message)
                got, keep = NONE, ART_FAILED_KEEP
            finally:
                await client.aclose()
            if len(self._art) >= LINKS_CACHE:
                self._art.pop(next(iter(self._art)))
            self._art[mbid] = (time.monotonic(), keep, got)
            self._locks.pop(f"art:{mbid}", None)
            return got

    async def backgrounds(self, mbids: list[str], deezer: list[int]) -> dict[str, str]:
        """fanart.tv's best background for each artist ("mb:<id>"), and for Deezer's
        artists ("dz:<id>") the one of the MusicBrainz artist MusicBrainz links that Deezer
        page to (it alone: never by name). Only the ones found; nothing when it isn't on."""
        if self.fanart_keys() is None:
            return {}
        keys = {f"mb:{m}": m for m in dict.fromkeys(mbids)}
        if deezer:
            mb = self.client()
            try:
                owners = await mb.deezer_owners(deezer)
            except MusicBrainzError:
                owners = {}
            finally:
                await mb.aclose()
            keys |= {f"dz:{d}": who[0] for d, who in owners.items() if len(who) == 1}
        arts = await asyncio.gather(*(self.art(m) for m in keys.values()))
        return {k: a.backgrounds[0] for k, a in zip(keys, arts, strict=True)
                if a is not None and a.backgrounds}  # fmt: skip

    async def own_deezer(self, mbid: str, links: ArtistLinks) -> list[int]:
        """The Deezer artists MusicBrainz links to this artist and to no other: Deezer
        sometimes has one page for two artists of a name (both Nirvanas: the US band's and
        the 60s UK one's), whose photo is only one of them. None when that can't be asked."""
        if not links.deezer:
            return []
        mb = self.client()
        try:
            owners = await mb.deezer_owners(links.deezer)
        except MusicBrainzError:
            return []
        finally:
            await mb.aclose()
        return [i for i in links.deezer if owners.get(i) == [mbid]]

    async def photos(self, q: str, mbids: list[str], *, big: bool = False) -> dict[str, str]:
        """Photos for a search's artists all at once: Deezer's artists for the same words,
        and in one request which MusicBrainz artists MusicBrainz links each to (the same
        link photo() goes by, so never a namesake's); of several linked, the most listened
        to; a page MusicBrainz links to more than one artist, for none. Only the ones found
        (or kept): the rest keep their initial (their dialog's About: photo())."""
        out: dict[str, str] = {}
        for m in mbids:
            kept = self._photos.get((m, big))
            if kept is not None and kept[1] and time.monotonic() - kept[0] < LINKS_KEEP:
                out[m] = kept[1]
        rest = {m for m in mbids if m not in out}
        if not rest or not q.strip():
            return out
        got = await asyncio.shield(self._linking(q))  # (the search's, when still out)
        return out | self._linked(*got, rest, big=big) if got is not None else out

    def _linking(self, q: str) -> asyncio.Task[tuple[list[Any], dict[int, list[str]]] | None]:
        """Deezer's artists for these words, and which MusicBrainz artist MusicBrainz links
        each to (one request): the one under way or just done for the same words, else
        asked now. None when either couldn't answer (asked afresh next time)."""
        from fetchbox.providers.metadata.deezer import DeezerError

        key = _key(q)
        if (task := self._linkings.get(key)) is not None:
            return task

        async def ask() -> tuple[list[Any], dict[int, list[str]]] | None:
            dz = self.deezer()
            mb = self.client()
            try:
                found = [a for a in await dz.artists(q) if a.id and (a.picture or a.big)]
                return found, (await mb.deezer_owners([a.id for a in found]) if found else {})
            except (DeezerError, MusicBrainzError) as exc:
                log.info("music.photos_failed", error=str(exc))
                return None
            finally:
                await dz.aclose()
                await mb.aclose()

        def finished(t: asyncio.Task[Any]) -> None:
            def forget() -> None:
                if self._linkings.get(key) is t:
                    del self._linkings[key]

            if not t.cancelled() and t.exception() is None and t.result() is not None:
                asyncio.get_running_loop().call_later(LINKING_KEEP, forget)  # (for the list)
            else:
                forget()

        task = asyncio.create_task(ask())
        self._linkings[key] = task
        task.add_done_callback(finished)
        return task

    def _linked(
        self, found: list[Any], owners: dict[int, list[str]], mbids: set[str], *,
        big: bool = False,
    ) -> dict[str, str]:  # fmt: skip
        """Of ``mbids``, the photos of the Deezer artists ``found`` that MusicBrainz links
        to them (``owners``: deezer_owners'), kept: of several linked, the most listened to;
        a page MusicBrainz links to more than one artist, for none."""
        best: dict[str, Any] = {}  # (the Deezer artist chosen for each)
        for a in found:
            mine = owners.get(a.id, [])
            if len(mine) != 1:  # (a page Deezer shares between artists, as both Nirvanas': none)
                continue
            m = mine[0]
            if (
                m in mbids
                and (a.picture or a.big)
                and (m not in best or (a.fans or 0) > (best[m].fans or 0))
            ):
                best[m] = a
        out: dict[str, str] = {}
        for m, a in best.items():
            out[m] = (a.big or a.picture) if big else (a.picture or a.big)
            # both sizes kept: the dialog it opens shows the large one at once
            for size, pic in ((False, a.picture or a.big), (True, a.big or a.picture)):
                if len(self._photos) >= LINKS_CACHE:
                    self._photos.pop(next(iter(self._photos)))
                self._photos[(m, size)] = (time.monotonic(), pic)
        return out

    async def refresh_artist(self, title_id: str) -> int:
        """New albums of the artist; wanted when of a chosen type (mode not ``none``)."""
        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None or title.kind != "music" or not title.mbid:
                raise NotFoundError("artist", title_id)
            known = set(
                (await s.execute(select(Album.mbid).where(Album.title_id == title_id))).scalars()
            )
        mb = self.client()
        try:
            albums = await mb.albums(title.mbid)
        except MusicBrainzError as exc:
            if exc.missing:  # MusicBrainz no longer has the artist: said on its page
                async with self.db.sessionmaker() as s:
                    t = await s.get(Title, title_id)
                    if t is not None and not (t.meta or {}).get(GONE):
                        t.meta = {**(t.meta or {}), GONE: utcnow().date().isoformat()}
                        await s.commit()
            raise
        finally:
            await mb.aclose()
        kinds = (title.meta or {}).get("album_kinds") or DEFAULT_KINDS
        new = [a for a in albums if a.id not in known]
        async with self.db.sessionmaker() as s:
            t = await s.get(Title, title_id)
            assert t is not None
            for a in new:
                await self._add_album(
                    s, t, a, title.monitor_mode != "none" and a.kind in kinds, None
                )
            t.refreshed_at = utcnow()
            await s.commit()
        return len(new)

    # ---- editions ----------------------------------------------------------------------------

    async def fill_editions(self, *, progress: Any = None) -> dict[str, Any]:
        """Pick an edition (and so a track list) for wanted albums that have none yet."""
        async with self.db.sessionmaker() as s:
            todo = list(
                (
                    await s.execute(
                        select(Album.id)
                        .join(WantedItem, WantedItem.album_id == Album.id)
                        .where(WantedItem.monitored.is_(True), Album.edition_mbid.is_(None))
                    )
                ).scalars()
            )
        done = 0
        for n, album_id in enumerate(todo, 1):
            try:
                await self.choose_edition(album_id, only_if_unset=True)
                done += 1
            except MusicBrainzError as exc:
                log.warning("music.editions_failed", album_id=album_id, error=exc.message)
            if progress:
                await progress(n / len(todo), f"{n} of {len(todo)}")
        return {"albums": done}

    async def editions(self, album_id: str) -> list[EditionResult]:
        album = await self._album(album_id)
        mb = self.client()
        try:
            return await mb.editions(album.mbid)
        finally:
            await mb.aclose()

    async def choose_edition(
        self, album_id: str, edition_mbid: str | None = None, *, only_if_unset: bool = False
    ) -> Album:
        """Use ``edition_mbid`` (or the standard edition) as the album's track list.
        ``only_if_unset``: the background pick, which never replaces a chosen edition."""
        lock = self._locks.setdefault(album_id, asyncio.Lock())
        async with lock:  # one change at a time per album: track lists never interleave
            return await self._choose(album_id, edition_mbid, only_if_unset)

    async def _choose(self, album_id: str, edition_mbid: str | None, only_if_unset: bool) -> Album:
        if only_if_unset and (await self._album(album_id)).edition_mbid:
            return await self._album(album_id)
        eds = await self.editions(album_id)
        if edition_mbid is None:
            chosen = pick_edition(eds)
        else:
            chosen = next((e for e in eds if e.id == edition_mbid), None)
            if chosen is None:
                raise _invalid("body.edition", "not an edition of this album")
        async with self.db.sessionmaker() as s:
            album = await s.get(Album, album_id)
            assert album is not None
            if only_if_unset and album.edition_mbid:
                return album  # chosen meanwhile (by the user): keep it
            album.meta = {
                **(album.meta or {}),
                # every edition's shape, to tell which one a download is
                "editions": [
                    {
                        "id": e.id,
                        "tracks": e.track_count,
                        "length_ms": e.length_ms,
                        "country": e.country,
                        "date": e.date.isoformat() if e.date else None,
                        "formats": e.formats,
                    }
                    for e in eds
                ],
            }
            if chosen is not None:
                album.edition_mbid = chosen.id
                await s.execute(delete(Track).where(Track.album_id == album_id))
                for t in chosen.tracks:
                    s.add(
                        Track(
                            album_id=album_id,
                            disc=t.disc,
                            number=t.number,
                            name=t.title,
                            length_ms=t.length_ms,
                            recording_mbid=t.recording_id or None,
                        )
                    )
            await s.commit()
            await s.refresh(album)
            return album

    async def _album(self, album_id: str) -> Album:
        async with self.db.sessionmaker() as s:
            album = await s.get(Album, album_id)
        if album is None:
            raise NotFoundError("album", album_id)
        return album
