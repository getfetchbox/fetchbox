"""The same person in movies and in Music: a film person's music on their page, a musician's
own page (their music; on TMDB too: their person page is theirs), and a Music artist's movies
and shows. Matched only by id, never by name: TMDB's person has a Wikidata item; MusicBrainz
links that item to its artist (else Wikidata's own MusicBrainz id for it), and the other way,
the artist's Wikidata item to TMDB's person (else Wikidata's TMDB id). Asked when a page
opens (after the rest of it: nothing waits), kept a few hours."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, Any

import httpx
import structlog
from pydantic import BaseModel, Field

from fetchbox.modules.trending.schemas import TrendingAlbum, TrendingArtist, TrendingSong
from fetchbox.modules.trending.shelves import ShelfItem, ShelfRow
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.deezer import DeezerError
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
MAX_ITEMS = 40  # a row's
MAX_SONGS = 20
ALBUM_PAGES = 5  # MusicBrainz requests for someone's music at most (100 each)
P_MUSICBRAINZ_ARTIST, P_TMDB_PERSON = "P434", "P4985"
MBID_SHAPE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
MAX_WORKED_WITH = 20
# credited on many, by no one: MusicBrainz's Various Artists, [unknown], [anonymous], ...
NOT_PEOPLE = frozenset({
    "89ad4ac3-39f7-470e-963a-56509c546377", "125ec42a-7229-4250-afc5-e057484327fe",
    "f731ccc4-e22a-43af-a747-64213329e088", "33cf029c-63b0-41a0-9855-be2a3665fb3b",
})  # fmt: skip


class PersonMusicOut(BaseModel):
    artist: TrendingArtist | None = Field(
        None, description="The same person in Music (in_library: their title), or none found"
    )
    rows: list[ShelfRow] = Field(
        [],
        description="Their music, a row each: music_songs (most played), music_albums, "
        "music_soundtracks, music_eps, music_singles, music_live, music_compilations; in the "
        "library: what you have first, then what's wanted; else newest first (undated last)",
    )


class ArtistPageOut(PersonMusicOut):
    """A musician's page (their MusicBrainz id): who they are and their music. On TMDB too
    (``person_tmdb_id``): their person page is theirs (movies, shows and music), no rows."""

    person_tmdb_id: int | None = Field(None, description="The same person on TMDB")


class WorkedWithPerson(BaseModel):
    mbid: str
    name: str
    releases: int = Field(description="How many of theirs credit both")
    in_library: str | None = Field(None, description="Their title, when they're in Music")


class WorkedWithOut(BaseModel):
    people: list[WorkedWithPerson] = Field(
        description="Who's credited with them most (feats, duets), the most often first"
    )


class ArtistPersonOut(BaseModel):
    tmdb_id: int | None = Field(None, description="The same person on TMDB, or none found")
    name: str = ""


# a release group's row: by its secondary type first (a live album is "live", whatever its
# primary type), then its primary; others (remixes, demos, interviews...) not listed
_SECONDARY = {"soundtrack": "music_soundtracks", "live": "music_live",
              "compilation": "music_compilations"}  # fmt: skip
_PRIMARY = {"album": "music_albums", "ep": "music_eps", "single": "music_singles"}
ROW_ORDER = ("music_songs", "music_albums", "music_soundtracks", "music_eps", "music_singles",
             "music_live", "music_compilations")  # fmt: skip


def row_of(primary: str | None, secondary: list[str]) -> str | None:
    sec = [x.lower() for x in secondary]
    for x in sec:
        if x in _SECONDARY:
            return _SECONDARY[x]
    if sec:
        return None
    return _PRIMARY.get((primary or "").lower())


def _name_key(name: str) -> str:
    return re.sub(r"[^\w]+", "", name.casefold())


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
        if isinstance(value, _Some):
            return True, value.got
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
        """Someone's music, when they're in Music too (their TMDB id)."""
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
        artist = await self._artist(mbid, who.name)
        return PersonMusicOut(artist=artist, rows=await self.rows(artist))

    # ---- a musician's page --------------------------------------------------------------------

    async def artist_page(self, mbid: str) -> ArtistPageOut | None:
        """A musician's page by their MusicBrainz id; None: MusicBrainz has no such artist.
        On TMDB too: their TMDB id (that page is theirs), no rows asked for here."""
        try:
            links = await self.music.links(mbid)
        except MusicBrainzError as exc:
            if exc.missing:
                return None
            log.info("person_music.artist_failed", mbid=mbid, error=exc.message)
            return ArtistPageOut()
        person = await self.of_artist(mbid)
        artist = await self._artist(mbid, links.name)
        if person.tmdb_id:
            return ArtistPageOut(artist=artist, person_tmdb_id=person.tmdb_id)
        return ArtistPageOut(artist=artist, rows=await self.rows(artist))

    async def _artist(self, mbid: str, name: str) -> TrendingArtist:
        mine = next((t for t in await self.music.artists() if t.mbid == mbid), None)
        return TrendingArtist(
            mbid=mbid, name=mine.name if mine else name or "?",
            sort_name=mine.sort_name if mine else name or "?", type=None, country=None,
            disambiguation="", begin_year=None, in_library=mine.id if mine else None,
        )  # fmt: skip

    # ---- their music --------------------------------------------------------------------------

    async def rows(self, artist: TrendingArtist) -> list[ShelfRow]:
        """Their music as rows: their most played songs, then their albums, soundtracks,
        EPs, singles, live albums and compilations (soundtracks before albums when they have
        more of them: a composer's)."""
        if artist.in_library:
            got = self._library_rows(artist, await self.music.albums(artist.in_library))
        else:
            got = await self._catalogue_rows(artist)
        if songs := await self._songs(artist):
            got["music_songs"] = songs
        order = list(ROW_ORDER)
        if len(got.get("music_soundtracks", [])) > len(got.get("music_albums", [])):
            order.remove("music_soundtracks")
            order.insert(1, "music_soundtracks")
        return [ShelfRow(key=k, items=got[k][:MAX_ITEMS]) for k in order if got.get(k)]

    def _item(self, artist: TrendingArtist, mbid: str, name: str, year: int | None) -> ShelfItem:
        return ShelfItem(
            key=f"mb:{mbid}", name=name, year=year, byline=artist.name,
            poster_url=cover_url(mbid, 250), backdrop_url=cover_url(mbid, 500),
            title_id=artist.in_library, artist=artist,
            album=TrendingAlbum(mbid=mbid, name=name, year=year),
        )  # fmt: skip

    def _library_rows(
        self, artist: TrendingArtist, albums: list[tuple[Album, WantedItem, Any]]
    ) -> dict[str, list[ShelfItem]]:
        """What the library has of theirs, a row a kind: what you have first, then what's
        wanted, then the rest; newest first in each."""

        def rank(row: tuple[Album, WantedItem, Any]) -> tuple[int, int]:
            a, w, _ = row
            when = a.release_date.toordinal() if a.release_date else 0  # (no date: last)
            return (0 if w.state == "acquired" else 1 if w.monitored else 2, -when)

        out: dict[str, list[ShelfItem]] = {}
        for a, _, _ in sorted(albums, key=rank):
            primary = a.kind if a.kind in ("album", "ep", "single") else None
            if key := row_of(primary, a.secondary_types or []):
                year = a.release_date.year if a.release_date else None
                out.setdefault(key, []).append(self._item(artist, a.mbid, a.name, year))
        return out

    async def _catalogue(self, mbid: str) -> list[AlbumResult] | None:
        """Everything MusicBrainz credits them on (up to 500), with who else each credits;
        kept; None: MusicBrainz not answering (asked again shortly)."""
        key = f"albums:{mbid}"
        found, got = self._get(key)
        if found:
            return got  # type: ignore[no-any-return]
        mb = self.music.client()
        try:
            got, whole = await mb.albums_some(mbid, pages=ALBUM_PAGES, credits=True)
        except MusicBrainzError as exc:
            log.info("person_music.albums_failed", mbid=mbid, error=exc.message)
            self._put(key, _Failed())
            return None
        finally:
            await mb.aclose()
        # (MusicBrainz refusing a later page: what was read, kept only a few minutes)
        self._put(key, got if whole else _Some(got))
        return got

    async def worked_with(self, mbid: str) -> WorkedWithOut:
        """Who they've made music with: everyone else credited on what they're credited on
        (a feat., a duet), the most often first (then the latest), by id; none when
        MusicBrainz doesn't answer."""
        got = await self._catalogue(mbid)
        if not got:
            return WorkedWithOut(people=[])
        count: dict[str, int] = {}
        names: dict[str, str] = {}
        latest: dict[str, int] = {}
        for g in got:
            when = g.release_date.toordinal() if g.release_date else 0
            for who, name in g.credits:
                if who == mbid or who in NOT_PEOPLE:
                    continue
                count[who] = count.get(who, 0) + 1
                names.setdefault(who, name)
                latest[who] = max(latest.get(who, 0), when)
        have = {t.mbid: t.id for t in await self.music.artists()}
        top = sorted(count, key=lambda w: (-count[w], -latest[w], names[w].casefold()))
        return WorkedWithOut(people=[
            WorkedWithPerson(mbid=w, name=names[w], releases=count[w], in_library=have.get(w))
            for w in top[:MAX_WORKED_WITH]
        ])  # fmt: skip

    async def _catalogue_rows(self, artist: TrendingArtist) -> dict[str, list[ShelfItem]]:
        """Their music from MusicBrainz, a row a kind: newest first (undated last); the same
        one entered twice (its name written two ways) once."""
        got = await self._catalogue(artist.mbid)
        if got is None:
            return {}

        def newest(g: AlbumResult) -> int:
            return -(g.release_date.toordinal() if g.release_date else 0)

        out: dict[str, list[ShelfItem]] = {}
        names: set[tuple[str, str]] = set()
        for g in sorted(got, key=newest):
            row = row_of(g.primary_type, g.secondary_types)
            if row is None or (row, _name_key(g.title)) in names:
                continue
            names.add((row, _name_key(g.title)))
            year = g.release_date.year if g.release_date else None
            out.setdefault(row, []).append(self._item(artist, g.id, g.title, year))
        return out

    async def _songs(self, artist: TrendingArtist) -> list[ShelfItem]:
        """Their most played songs: Deezer's, of the Deezer artist MusicBrainz links them to
        (and no one else: by id, never a namesake's); none when there's none, or it fails."""
        key = f"songs:{artist.mbid}"
        found, got = self._get(key)
        if found:
            return [i.model_copy(update={"title_id": artist.in_library}) for i in got]
        try:
            ids = await self.music.own_deezer(artist.mbid, await self.music.links(artist.mbid))
        except MusicBrainzError:
            return []
        if not ids:
            self._put(key, [])
            return []
        dz = self.music.deezer()
        try:
            songs = await dz.top_songs(ids[0], MAX_SONGS)
        except DeezerError as exc:
            log.info("person_music.songs_failed", mbid=artist.mbid, error=exc.message)
            self._put(key, _Failed())
            return []
        finally:
            await dz.aclose()
        items = [
            ShelfItem(
                key=f"song:{n}:{_name_key(s.title)}",
                name=s.title,
                byline=s.album or s.artist,
                poster_url=s.cover,
                title_id=artist.in_library,
                artist=artist,
                song=TrendingSong(name=s.title, artist=s.artist, isrc=s.isrc),
            )
            for n, s in enumerate(songs)
        ]
        self._put(key, items)
        return items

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


class _Some(_Failed):
    """Part of a list (MusicBrainz refused the rest): used, and asked again shortly."""

    def __init__(self, got: list[Any]) -> None:
        self.got = got
