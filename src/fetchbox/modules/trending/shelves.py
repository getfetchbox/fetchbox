"""Explore for music and plugins' kinds (books, comics): a banner, rows, genre and mood
tiles, as movies and shows have (explore.py).

Music, without any key: the albums most listened to on ListenBrainz this week and this
year (with MusicBrainz ids), and Deezer's charts (the albums most played in the country now,
with big covers) for the banner, its row and the genres (Deezer's, with its pictures). Moods
are blends of Deezer's genre charts (Chill: jazz, soul, folk). A Deezer album is found on
MusicBrainz when it's picked, by its name and artist, as a search's are.

A plugin's kind: its ``explore()`` (plugin API 1.9) and ``browse()`` for a tile; a kind
without them has none (Trending's Popular list stays).

Each kind's are read in the background and kept a few hours; what's in the library is
marked on every call."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

import structlog
from pydantic import BaseModel, Field

from fetchbox.modules.trending.schemas import (
    TrendingAlbum,
    TrendingArtist,
    TrendingHit,
    TrendingSong,
)
from fetchbox.providers.metadata.deezer import ChartAlbum, Deezer, DeezerError, plain
from fetchbox.providers.metadata.listenbrainz import ListenBrainz, ListenBrainzError

if TYPE_CHECKING:
    from fetchbox.modules.media.service import MediaService

log = structlog.get_logger(__name__)
KEEP = {"music": 3 * 3600.0}
KEEP_PLUGIN = 6 * 3600.0
WARM_AFTER = 25.0  # seconds after start (after movies' and shows')
RETRY_EMPTY = 300.0  # seconds: a read that found nothing is tried again after
PLUGIN_SECONDS = 90  # a plugin's explore() that takes longer is stopped
BROWSE_SECONDS = 30
ROW_ITEMS = 24
TILE_ITEMS = 40  # a tile's page
CHART_MAX = 100  # Deezer's charts' most
ARTISTS_A_PAGE = 8  # past a chart's end: its genres' popular artists' albums, this many a page
_ArtistKey = tuple[int, frozenset[int], bool]  # (artist, genres, mostly of them)
MAX_EMPTY = 3  # batches in a row with no album in a genre's genres: its page's end
ARTISTS_KEPT = 2000  # artists' albums kept (genre pages ask again as they're scrolled)
MIN_ROW = 4
HERO_ITEMS = 5
# Music's moods: Deezer's genres that make each (their charts, mixed)
MUSIC_MOODS: dict[str, tuple[int, ...]] = {
    "chill": (129, 169, 466),  # jazz, soul & funk, folk
    "party": (113, 106, 116, 197),  # dance, electro, rap, latin
    "feel_good": (132, 144, 75, 169),  # pop, reggae, Brazilian, soul & funk
    "romantic": (165, 169, 197),  # R&B, soul & funk, latin
    "heavy": (464, 152),  # metal, rock
    "focus": (98, 173),  # classical, films and games
}


class ShelfItem(BaseModel):
    key: str = Field(description="Its id in the rows (stable between reads)")
    name: str
    year: int | None = None
    byline: str = Field("", description="Music: the artist; a book's author")
    overview: str = ""
    poster_url: str | None = None
    backdrop_url: str | None = Field(None, description="A wide (or bigger) picture")
    title_id: str | None = Field(None, description="Already in the library: its title")
    artist: TrendingArtist | None = Field(None, description="Music: the artist")
    album: TrendingAlbum | None = Field(
        None, description="Music: the album to add (no mbid: found by its name and artist)"
    )
    hit: TrendingHit | None = Field(None, description="A plugin's kind: its search result")
    song: TrendingSong | None = Field(None, description="Music: a song to add on its own")


class ShelfRow(BaseModel):
    key: str = Field(
        description="most_listened, top_albums, year_listened, because (music: "
        "more like an artist listened to or added lately); a plugin's: its own"
    )
    name: str = Field("", description="A plugin's row: its name (in English: the page translates)")
    because: str = Field("", description="because: the artist it's like")
    watched: bool = Field(False, description="because: an artist listened to lately (else: added)")
    items: list[ShelfItem]


class ShelfTile(BaseModel):
    ref: str = Field(description="GET /trending/shelves/tile takes it")
    name: str = Field("", description="A genre's name (a mood's: the page names it)")
    picture: str | None = None
    mood: str = Field("", description="A mood: which (chill, party, cozy, ...)")


class ShelvesOut(BaseModel):
    available: bool = Field(True, description="False: none (Trending's Popular list is the one)")
    square: bool = Field(False, description="Square covers (music)")
    credit: str = Field("", description="Where it's from (a plugin's: in English)")
    hero: list[ShelfItem] = []
    rows: list[ShelfRow] = []
    genres: list[ShelfTile] = []
    moods: list[ShelfTile] = []


@dataclass
class _Kept:
    at: float
    out: ShelvesOut
    tiles: dict[str, list[ShelfItem]] = field(default_factory=dict)  # music moods' albums


class Shelves:
    def __init__(self, media: MediaService) -> None:
        self.media = media
        self.plugins: Any = None  # plugin kinds' (set when plugins are on)
        self.transport: Any = None  # tests: a fake ListenBrainz
        self._kept: dict[str, _Kept] = {}
        self._reading: dict[str, asyncio.Task[_Kept]] = {}
        self._warming: asyncio.Task[None] | None = None
        self._genre_names: dict[str, tuple[float, dict[str, str]]] = {}  # music's, by language
        self._charts: dict[str, tuple[float, list[ShelfItem]]] = {}  # music tiles' charts
        self._chart_artists: dict[int, list[tuple[int, str]]] = {}  # each genre chart's artists
        self._genre_artists: dict[int, tuple[float, list[tuple[int, str]]]] = {}  # radios', more
        self._artist_kept: dict[_ArtistKey, tuple[float, list[ShelfItem]]] = {}  # their albums

    # ---- kept and read again ------------------------------------------------------------------

    def _keep(self, kind: str) -> float:
        return KEEP.get(kind, KEEP_PLUGIN)

    async def _kept_for(self, kind: str) -> _Kept:
        hit = self._kept.get(kind)
        if hit is not None and time.monotonic() - hit.at < self._keep(kind):
            return hit
        task = self._reading.get(kind)
        if task is None or task.done():
            task = asyncio.create_task(self._read(kind), name=f"shelves-{kind}")
            self._reading[kind] = task
            task.add_done_callback(partial(self._store, kind))
        if hit is not None:
            return hit  # (old: this time, while the new one is read)
        return await asyncio.shield(task)

    def _store(self, kind: str, task: asyncio.Task[_Kept]) -> None:
        if task.cancelled() or task.exception() is not None:
            if not task.cancelled():
                log.warning("shelves.read_failed", kind=kind, error=repr(task.exception()))
            return
        got = task.result()
        if got.out.rows:
            self._kept[kind] = got
        elif kind not in self._kept:  # nothing read: tried again in a few minutes
            got.at = time.monotonic() - self._keep(kind) + RETRY_EMPTY
            self._kept[kind] = got

    def warm(self, kinds: list[str]) -> None:
        """Read these kinds' rows in the background, so the first visit is quick."""

        async def go() -> None:
            await asyncio.sleep(WARM_AFTER)  # (start-up's own work first)

            async def one(kind: str) -> None:
                with contextlib.suppress(Exception):
                    await self._kept_for(kind)

            await asyncio.gather(*(one(k) for k in kinds))

        if self._warming is None or self._warming.done():
            self._warming = asyncio.create_task(go(), name="shelves-warm")

    async def stop(self) -> None:
        for t in [*self._reading.values(), *([self._warming] if self._warming else [])]:
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    async def _read(self, kind: str) -> _Kept:
        if kind == "music":
            return await self._read_music()
        return await self._read_plugin(kind)

    # ---- the API's ----------------------------------------------------------------------------

    async def get(
        self, kind: str, language: str = "en",
        mine: Callable[[], Awaitable[list[ShelfRow]]] | None = None,
    ) -> ShelvesOut:  # fmt: skip
        """``mine``: the rows for this person (music's "because"), after the first."""
        if kind != "music" and not self._explores(kind):
            return ShelvesOut(available=False)
        kept = await self._kept_for(kind)
        out = kept.out.model_copy(deep=True)
        if mine is not None and out.rows:
            try:
                out.rows[1:1] = await mine()
            except Exception as exc:  # (none this time)
                log.warning("shelves.mine_failed", kind=kind, error=repr(exc))
        if kind == "music" and language != "en":  # (Deezer's genres in the reader's language)
            names = await self._genres_in(language)
            for g in out.genres:
                g.name = names.get(g.ref, g.name)
        mark = await self._marker(kind)
        for i in [*out.hero, *(i for r in out.rows for i in r.items)]:
            mark(i)
        out.rows = [r for r in out.rows if len(r.items) >= MIN_ROW]
        out.available = bool(out.rows)
        return out

    async def tile(self, kind: str, ref: str, page: int = 1) -> list[ShelfItem]:
        """A genre's or a mood's titles, a page at a time (none: the end)."""
        if kind == "music":
            items = await self._music_tile(ref, page)
        else:
            items = await self._plugin_tile(kind, ref, page)
        mark = await self._marker(kind)
        for i in items:
            mark(i)
        return items

    async def _marker(self, kind: str) -> Any:
        """Marks an item that's in the library (its title_id): music by the artist's mbid,
        else their name; a plugin's by its ref."""
        titles = [t for t in await self.media.all_titles() if t.kind == kind]
        by_mbid = {t.mbid: t.id for t in titles if t.mbid}
        by_name = {t.name.casefold(): t.id for t in titles}
        by_ref = {str((t.meta or {}).get("ref")): t.id for t in titles if (t.meta or {}).get("ref")}

        def mark(i: ShelfItem) -> None:
            if i.artist is not None:
                mine = by_mbid.get(i.artist.mbid) if i.artist.mbid else None
                i.title_id = mine or by_name.get(i.artist.name.casefold())
                i.artist.in_library = i.title_id
            elif i.hit is not None:
                i.title_id = i.hit.title_id = by_ref.get(i.hit.ref)

        return mark

    # ---- music --------------------------------------------------------------------------------

    @staticmethod
    def _deezer_item(a: ChartAlbum) -> ShelfItem:
        name = plain(a.title)
        return ShelfItem(
            key=f"dz:{a.artist}|{name}".casefold(), name=name, byline=a.artist,
            poster_url=a.cover, backdrop_url=a.big,
            artist=TrendingArtist(mbid="", name=a.artist, sort_name=a.artist, type=None,
                                  country=None, disambiguation="", begin_year=None,
                                  in_library=None, deezer_id=a.artist_id or None),
            album=TrendingAlbum(mbid="", name=name, deezer_id=a.id or None),
        )  # fmt: skip

    async def _listened(self, range_: str) -> list[ShelfItem]:
        lb = ListenBrainz(transport=self.transport)
        try:
            top = await lb.top_albums(range_)
        except ListenBrainzError as exc:
            log.info("shelves.listenbrainz_failed", range=range_, error=str(exc))
            return []
        finally:
            await lb.aclose()
        cover = "https://coverartarchive.org/release-group/{}/front-{}"
        return [
            ShelfItem(
                key=f"mb:{a.album_mbid}", name=a.album, byline=a.artist,
                poster_url=cover.format(a.album_mbid, 250),
                backdrop_url=cover.format(a.album_mbid, 500),
                artist=TrendingArtist(mbid=a.artist_mbid, name=a.artist, sort_name=a.artist,
                                      type=None, country=None, disambiguation="",
                                      begin_year=None, in_library=None),
                album=TrendingAlbum(mbid=a.album_mbid, name=a.album),
            )
            for a in top
        ][:ROW_ITEMS]  # fmt: skip

    async def _chart(
        self, dz: Deezer, genre: int = 0, limit: int = ROW_ITEMS, start: int = 0
    ) -> list[ShelfItem]:
        try:
            got = await dz.chart_albums(genre, limit, start)
        except DeezerError as exc:
            log.info("shelves.deezer_failed", genre=genre, error=exc.message)
            return []
        if genre and not start:  # (whose other albums continue its page)
            self._chart_artists[genre] = list(dict.fromkeys((a.artist_id, a.artist) for a in got
                                                            if a.artist_id))  # fmt: skip
        return [self._deezer_item(a) for a in got if a.cover]

    async def _blend(self, dz: Deezer, genres: tuple[int, ...]) -> list[ShelfItem]:
        """A mood's albums: its genres' charts, taken in turn (each album once)."""
        charts = await asyncio.gather(*(self._chart(dz, g, CHART_MAX) for g in genres))
        out: dict[str, ShelfItem] = {}
        for n in range(max((len(c) for c in charts), default=0)):
            for c in charts:
                if n < len(c):
                    out.setdefault(c[n].key, c[n])
        return list(out.values())

    async def _read_music(self) -> _Kept:
        dz = Deezer()
        try:
            week, year, chart = await asyncio.gather(
                self._listened("week"), self._listened("year"), self._chart(dz, 0, 40)
            )
            try:
                genres = await dz.genres()
            except DeezerError:
                genres = []
            moods = dict(zip(MUSIC_MOODS, await asyncio.gather(
                *(self._blend(dz, g) for g in MUSIC_MOODS.values())), strict=True))  # fmt: skip
        finally:
            await dz.aclose()
        rows = [
            ShelfRow(key="most_listened", items=week),
            ShelfRow(key="top_albums", items=chart[:ROW_ITEMS]),
            ShelfRow(key="year_listened", items=year),
        ]
        used: set[str | None] = set()
        mood_tiles = []
        for m, its in moods.items():
            if len(its) < MIN_ROW:
                continue
            pic = next((i.backdrop_url for i in its if i.backdrop_url not in used), None)
            used.add(pic)
            mood_tiles.append(ShelfTile(ref=f"mood:{m}", mood=m, picture=pic))
        out = ShelvesOut(
            square=True, credit="listenbrainz_deezer",
            hero=[i for i in chart if i.backdrop_url][:HERO_ITEMS], rows=rows,
            genres=[ShelfTile(ref=f"genre:{g.id}", name=g.name, picture=g.picture)
                    for g in genres],
            moods=mood_tiles,
        )  # fmt: skip
        return _Kept(time.monotonic(), out, {t.ref: moods[t.mood] for t in mood_tiles})

    async def _genres_in(self, language: str) -> dict[str, str]:
        """Music's genre names in a language (Deezer's; read once a day)."""
        hit = self._genre_names.get(language)
        if hit is not None and time.monotonic() - hit[0] < 86400:
            return hit[1]
        dz = Deezer()
        try:
            names = {f"genre:{g.id}": g.name for g in await dz.genres(language)}
        except DeezerError:
            names = {}
        finally:
            await dz.aclose()
        if names or hit is None:
            self._genre_names[language] = (
                time.monotonic() - (86400 - RETRY_EMPTY if not names else 0),
                names,
            )
        return names if names else (hit[1] if hit else {})

    async def _music_tile(self, ref: str, page: int = 1) -> list[ShelfItem]:
        """A music genre's or mood's albums: its charts (a mood's genres', in turn), then, as
        the page is scrolled past their end, more albums of the artists in them, then of
        popular artists; only albums Deezer files under its genres (asked for a genre's
        popular artists, Deezer gives everyone's: a pianist's albums in Rap/Hip Hop)."""
        what, _, rest = ref.partition(":")
        if what == "mood" and rest in MUSIC_MOODS:
            genres = MUSIC_MOODS[rest]
        elif what == "genre" and rest.isdigit():
            genres = (int(rest),)
        else:
            return []
        chart = await self._tile_chart(ref, genres)
        pages = max(1, -(-len(chart) // TILE_ITEMS))
        if page <= pages:
            start = (page - 1) * TILE_ITEMS
            return [i.model_copy(deep=True) for i in chart[start : start + TILE_ITEMS]]
        n = page - pages - 1  # (the artists' page)
        dz = Deezer()
        try:
            charted = [self._chart_artists.get(g, []) for g in genres]
            lists = [*charted, *await asyncio.gather(*(self._artists(dz, g) for g in genres))]
            artists: list[tuple[int, str]] = []
            for group in (lists[: len(genres)], lists[len(genres) :]):  # (charted ones first)
                turns = range(max((len(x) for x in group), default=0))  # (each genre's in turn)
                artists += [x[t] for t in turns for x in group if t < len(x)]
            artists = list(dict.fromkeys(artists))
            charted_ids = {a for x in charted for a, _ in x}
            seen = {i.key for i in chart}
            # the n-th batch of artists with albums in its genres (one with none skipped, not
            # the page's end: the page asks for more until one comes back empty)
            found, empty = -1, 0
            for b in range(0, len(artists), ARTISTS_A_PAGE):
                if empty >= MAX_EMPTY:  # (none in its genres for a while: the end)
                    break
                chosen = artists[b : b + ARTISTS_A_PAGE]
                got = await asyncio.gather(*(  # (a popular artist: only one mostly of it)
                    self._albums_in(dz, a, set(genres), mostly=a[0] not in charted_ids)
                    for a in chosen))  # fmt: skip
                out: dict[str, ShelfItem] = {}
                for albums in got:
                    for i in albums:
                        if i.key not in seen:
                            out.setdefault(i.key, i)
                seen |= set(out)
                empty = 0 if out else empty + 1
                if out:
                    found += 1
                    if found == n:
                        return [i.model_copy(deep=True) for i in out.values()]
        finally:
            await dz.aclose()
        return []

    async def _tile_chart(self, ref: str, genres: tuple[int, ...]) -> list[ShelfItem]:
        """A tile's charts (kept with the rest; a mood's genres', in turn)."""
        kept = self._kept.get("music")
        if kept is not None and ref in kept.tiles:
            return kept.tiles[ref]
        hit = self._charts.get(ref)
        if hit is not None and time.monotonic() - hit[0] < self._keep("music"):
            return hit[1]
        dz = Deezer()
        try:
            got = await self._blend(dz, genres)
        finally:
            await dz.aclose()
        self._charts[ref] = (time.monotonic(), got)
        return got

    async def _artists(self, dz: Deezer, genre: int) -> list[tuple[int, str]]:
        """Artists for a genre's page after its chart's: those its radios play (chosen for
        the genre: from Japan its chart is a few albums), then Deezer's popular ones (the
        same for every genre: only those mostly of it are taken); kept a while."""
        hit = self._genre_artists.get(genre)
        if hit is not None and time.monotonic() - hit[0] < self._keep("music"):
            return hit[1]
        got: list[tuple[int, str]] = []
        for ask in (dz.radio_artists, dz.genre_artists):
            with contextlib.suppress(DeezerError):
                got += await ask(genre)
        got = list(dict.fromkeys(got))
        if got:
            self._genre_artists[genre] = (time.monotonic(), got)
        return got

    async def _albums_in(
        self, dz: Deezer, artist: tuple[int, str], genres: set[int], *, mostly: bool = False
    ) -> list[ShelfItem]:
        """An artist's albums in these genres (kept a while: a page asks again as it's
        scrolled); none when Deezer doesn't answer (asked again next time)."""
        key = (artist[0], frozenset(genres), mostly)
        hit = self._artist_kept.get(key)
        if hit is not None and time.monotonic() - hit[0] < self._keep("music"):
            return hit[1]
        try:
            got = await dz.albums_in(artist[0], artist[1], genres, mostly=mostly)
        except DeezerError:
            return []
        items = [self._deezer_item(a) for a in got if a.cover]
        if len(self._artist_kept) >= ARTISTS_KEPT:
            self._artist_kept.pop(next(iter(self._artist_kept)))
        self._artist_kept[key] = (time.monotonic(), items)
        return items

    # ---- plugins' kinds -----------------------------------------------------------------------

    def _kind(self, kind: str) -> tuple[Any, Any] | None:
        if self.plugins is None:
            return None
        try:
            return self.plugins.kind(kind)  # type: ignore[no-any-return]
        except Exception:
            return None

    def _explores(self, kind: str) -> bool:
        """The kind has its own Explore (plugin API 1.9's explore())."""
        got = self._kind(kind)
        if got is None:
            return False
        from fetchbox_plugin import MediaKind

        return type(got[0]).explore is not MediaKind.explore

    @staticmethod
    def _hit_item(h: Any) -> ShelfItem:
        return ShelfItem(
            key=f"ref:{h.ref}", name=h.name, year=h.year, byline=getattr(h, "byline", "") or "",
            overview=h.overview or "", poster_url=h.poster_url,
            backdrop_url=getattr(h, "backdrop_url", None),
            hit=TrendingHit(ref=h.ref, name=h.name, year=h.year, overview=h.overview or "",
                            poster_url=h.poster_url, byline=getattr(h, "byline", "") or "",
                            facts=list(getattr(h, "facts", None) or [])),
        )  # fmt: skip

    async def _read_plugin(self, kind: str) -> _Kept:
        got = self._kind(kind)
        if got is None:
            return _Kept(time.monotonic(), ShelvesOut(available=False))
        k, loaded = got
        try:
            async with asyncio.timeout(PLUGIN_SECONDS):
                sh = await k.explore(loaded.ctx)
        except Exception as exc:  # (a plugin's failing: logged, the page has its old list)
            log.warning("shelves.plugin_failed", kind=kind, error=repr(exc))
            sh = None
        if sh is None:
            return _Kept(time.monotonic(), ShelvesOut(available=False))

        def tile(t: Any) -> ShelfTile:
            return ShelfTile(ref=t.ref, name=t.name or "", picture=t.picture, mood=t.mood or "")

        rows = [
            ShelfRow(key=f"row{n}", name=s.name,
                     items=[self._hit_item(h) for h in s.hits if h.poster_url][:ROW_ITEMS])
            for n, s in enumerate(sh.rows)
        ]  # fmt: skip
        out = ShelvesOut(
            credit=sh.credit, hero=[self._hit_item(h) for h in sh.hero][:HERO_ITEMS], rows=rows,
            genres=[tile(t) for t in sh.genres], moods=[tile(t) for t in sh.moods if t.mood],
        )  # fmt: skip
        return _Kept(time.monotonic(), out)

    async def _plugin_tile(self, kind: str, ref: str, page: int = 1) -> list[ShelfItem]:
        got = self._kind(kind)
        if got is None:
            return []
        k, loaded = got
        try:
            async with asyncio.timeout(BROWSE_SECONDS):
                hits = list(await k.browse(loaded.ctx, ref, page))
        except Exception as exc:
            log.info("shelves.browse_failed", kind=kind, ref=ref, error=repr(exc))
            return []
        return [self._hit_item(h) for h in hits if h.poster_url][:TILE_ITEMS]
