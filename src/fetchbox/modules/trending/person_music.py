"""The same person in movies and in Music: a film person's albums on their page, and a Music
artist's movies and shows. Matched only by id, never by name: TMDB's person has a Wikidata
item; MusicBrainz links that item to its artist (else Wikidata's own MusicBrainz id for it),
and the other way, the artist's Wikidata item to TMDB's person (else Wikidata's TMDB id).
Asked when a page opens (after the rest of it: nothing waits), kept a few hours."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, Any

import httpx
import structlog
from pydantic import BaseModel, Field

from fetchbox.modules.trending.schemas import TrendingAlbum, TrendingArtist
from fetchbox.modules.trending.shelves import ShelfItem
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.musicbrainz import AlbumResult, MusicBrainzError, cover_url
from fetchbox.providers.metadata.open import USER_AGENT, WIKIDATA_API
from fetchbox.providers.metadata.tmdb import QID, TmdbProvider

if TYPE_CHECKING:
    from fetchbox.modules.media.models import Album, WantedItem
    from fetchbox.modules.media.music import MusicService
    from fetchbox.modules.trending.explore import Explore

log = structlog.get_logger(__name__)

KEEP = 6 * 3600.0  # seconds a match (or none) is kept
KEEP_FAILED = 300.0  # ... a lookup that failed: asked again after this
MAX_KEPT = 500
MAX_ALBUMS = 40  # the row's
ALBUM_PAGES = 5  # MusicBrainz requests for someone's albums at most (100 each)
P_MUSICBRAINZ_ARTIST, P_TMDB_PERSON = "P434", "P4985"
MBID_SHAPE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


class PersonMusicOut(BaseModel):
    artist: TrendingArtist | None = Field(
        None, description="The same person in Music (in_library: their title), or none found"
    )
    items: list[ShelfItem] = Field(
        [],
        description="Their albums: what's in the library first, soundtracks, newest first "
        "(undated last)",
    )


class ArtistPersonOut(BaseModel):
    tmdb_id: int | None = Field(None, description="The same person on TMDB, or none found")
    name: str = ""


def _soundtrack(secondary: list[str]) -> bool:
    return any(s.lower() == "soundtrack" for s in secondary)


def _studio(secondary: list[str]) -> bool:
    """An album of their own or a soundtrack (not a live one, a compilation, a remix...)."""
    return all(s.lower() == "soundtrack" for s in secondary)


class PersonMusic:
    def __init__(self, explore: Explore, music: MusicService) -> None:
        self.explore = explore
        self.music = music
        self.wiki_transport: Any = None  # tests: a fake Wikidata
        self._kept: dict[str, tuple[float, Any]] = {}

    # ---- kept ---------------------------------------------------------------------------------

    def _get(self, key: str) -> tuple[bool, Any]:
        hit = self._kept.get(key)
        if hit is None:
            return False, None
        at, value = hit
        failed = isinstance(value, _Failed)
        if time.monotonic() - at > (KEEP_FAILED if failed else KEEP):
            self._kept.pop(key, None)
            return False, None
        return (False, None) if failed else (True, value)

    def _put(self, key: str, value: Any) -> None:
        if key not in self._kept and len(self._kept) >= MAX_KEPT:
            self._kept.pop(next(iter(self._kept)))
        self._kept[key] = (time.monotonic(), value)

    # ---- Wikidata -----------------------------------------------------------------------------

    async def _claim(self, qid: str, prop: str) -> str | None:
        """The one value Wikidata gives the item for this property (an external id), or None:
        none, more than one, or Wikidata not answering."""
        try:
            async with httpx.AsyncClient(
                timeout=10.0, transport=self.wiki_transport,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            ) as http:  # fmt: skip
                ask = {"action": "wbgetclaims", "entity": qid, "property": prop, "format": "json"}
                r = await http.get(WIKIDATA_API, params=ask)
                r.raise_for_status()
                data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("person_music.wikidata_failed", qid=qid, error=type(exc).__name__)
            return None
        values = set()
        for c in (data.get("claims") or {}).get(prop) or []:
            if c.get("rank") == "deprecated":
                continue
            v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if isinstance(v, str) and v:
                values.add(v)
        return values.pop() if len(values) == 1 else None

    # ---- a film person's music ----------------------------------------------------------------

    async def artist_of(self, qid: str) -> str | None:
        """The MusicBrainz artist of this Wikidata item: MusicBrainz's own link to it, else
        Wikidata's MusicBrainz id for it; None: neither (or not one)."""
        key = f"artist:{qid}"
        found, value = self._get(key)
        if found:
            return value  # type: ignore[no-any-return]
        mb = self.music.client()
        try:
            mbid = await mb.artist_by_wikidata(qid)
        except MusicBrainzError as exc:
            log.info("person_music.musicbrainz_failed", qid=qid, error=exc.message)
            self._put(key, _Failed())
            return None
        finally:
            await mb.aclose()
        if mbid is None:
            got = await self._claim(qid, P_MUSICBRAINZ_ARTIST)
            mbid = got if got and re.fullmatch(MBID_SHAPE, got) else None
        self._put(key, mbid)
        return mbid

    async def of_person(self, person_id: int) -> PersonMusicOut:
        """Someone's albums, when they're in Music too (their TMDB id)."""
        try:
            out = await self.explore.person(person_id)
        except MetadataError:
            return PersonMusicOut()
        who = out.person
        if who is None or not who.wikidata_id:
            return PersonMusicOut()
        mbid = await self.artist_of(who.wikidata_id)
        if not mbid:
            return PersonMusicOut()
        mine = next((t for t in await self.music.artists() if t.mbid == mbid), None)
        artist = TrendingArtist(
            mbid=mbid, name=mine.name if mine else who.name,
            sort_name=mine.sort_name if mine else who.name, type=None, country=None,
            disambiguation="", begin_year=None, in_library=mine.id if mine else None,
        )  # fmt: skip
        if mine is not None:
            items = self._library_items(artist, await self.music.albums(mine.id))
        else:
            items = await self._catalogue_items(artist)
        return PersonMusicOut(artist=artist, items=items)

    def _item(self, artist: TrendingArtist, mbid: str, name: str, year: int | None) -> ShelfItem:
        return ShelfItem(
            key=f"mb:{mbid}", name=name, year=year, byline=artist.name,
            poster_url=cover_url(mbid, 250), backdrop_url=cover_url(mbid, 500),
            title_id=artist.in_library, artist=artist,
            album=TrendingAlbum(mbid=mbid, name=name, year=year),
        )  # fmt: skip

    def _library_items(
        self, artist: TrendingArtist, albums: list[tuple[Album, WantedItem, Any]]
    ) -> list[ShelfItem]:
        """What the library has of theirs: what you have first, then the albums and
        soundtracks it wants, then their others; soundtracks first in each, newest first."""

        def rank(row: tuple[Album, WantedItem, Any]) -> tuple[int, int, int]:
            a, w, _ = row
            have = w.state == "acquired"
            wanted = w.monitored and _studio(a.secondary_types or [])
            when = a.release_date.toordinal() if a.release_date else 0  # (no date: last)
            return (0 if have else 1 if wanted else 2,
                    0 if _soundtrack(a.secondary_types or []) else 1, -when)  # fmt: skip

        def listed(a: Album, w: WantedItem) -> bool:
            studio = a.kind in ("album", "ep", "other") and _studio(a.secondary_types or [])
            return w.state == "acquired" or studio

        shown = [r for r in albums if listed(r[0], r[1])]
        return [
            self._item(artist, a.mbid, a.name, a.release_date.year if a.release_date else None)
            for a, _, _ in sorted(shown, key=rank)[:MAX_ALBUMS]
        ]

    async def _catalogue_items(self, artist: TrendingArtist) -> list[ShelfItem]:
        """Their albums and soundtracks, from MusicBrainz: soundtracks first, newest first."""
        key = f"albums:{artist.mbid}"
        found, got = self._get(key)
        if not found:
            mb = self.music.client()
            try:
                got = await mb.albums(artist.mbid, types="album|ep", pages=ALBUM_PAGES)
            except MusicBrainzError as exc:
                log.info("person_music.albums_failed", mbid=artist.mbid, error=exc.message)
                self._put(key, _Failed())
                return []
            finally:
                await mb.aclose()
            self._put(key, got)

        def rank(g: AlbumResult) -> tuple[int, int]:
            when = g.release_date.toordinal() if g.release_date else 0  # (no date: last)
            return (0 if _soundtrack(g.secondary_types) else 1, -when)

        shown, names = [], set()
        for g in sorted((g for g in got if _studio(g.secondary_types)), key=rank):
            # (the same album entered twice, its name written two ways: once)
            if (name := re.sub(r"[^\w]+", "", g.title.casefold())) not in names:
                names.add(name)
                shown.append(g)
        return [
            self._item(artist, g.id, g.title, g.release_date.year if g.release_date else None)
            for g in shown[:MAX_ALBUMS]
        ]

    # ---- a Music artist's movies and shows ----------------------------------------------------

    async def of_artist(self, mbid: str) -> ArtistPersonOut:
        """The TMDB person a Music artist is (their MusicBrainz id): through the Wikidata
        item MusicBrainz links them to; none without a TMDB key."""
        p = self.explore.discovery.provider()
        if not isinstance(p, TmdbProvider):
            return ArtistPersonOut()
        key = f"person:{mbid}"
        found, value = self._get(key)
        if found:
            return value  # type: ignore[no-any-return]
        try:
            qid = (await self.music.links(mbid)).wikidata
        except MusicBrainzError as exc:
            log.info("person_music.links_failed", mbid=mbid, error=exc.message)
            self._put(key, _Failed())
            return ArtistPersonOut()
        out = ArtistPersonOut()
        if qid and QID.fullmatch(qid):
            try:
                hit = await p.person_by_wikidata(qid)
            except MetadataError as exc:
                log.info("person_music.tmdb_failed", qid=qid, error=exc.message)
                self._put(key, _Failed())
                return out
            if hit is None and (tid := await self._claim(qid, P_TMDB_PERSON)) and tid.isdigit():
                hit = (int(tid), "")
            if hit is not None:
                out = ArtistPersonOut(tmdb_id=hit[0], name=hit[1])
        self._put(key, out)
        return out


class _Failed:
    """A lookup that failed (asked again shortly, not kept for hours)."""
