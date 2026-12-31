"""Related titles (after a title's cast, on its page and in Add's dialog): first its series
(a movie's TMDB collection: Part One, Part Two, ...; without a TMDB key, Wikidata's "part
of the series"; a show's sequels, prequels and spin-offs: Wikidata's "follows", "followed
by", "spin-off"), then titles like it (TMDB's recommendations; a TMDB key's). Each with
what's in the library marked, the title itself among its series. An artist's: artists
like it (Deezer's). Read once a title asks, kept a while; none to show: no items."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any, Literal

import structlog
from pydantic import BaseModel, Field

from fetchbox.providers.metadata import TitleSummary
from fetchbox.providers.metadata.deezer import Deezer
from fetchbox.providers.metadata.open import OpenProvider
from fetchbox.providers.metadata.tmdb import TmdbProvider

if TYPE_CHECKING:
    from fetchbox.modules.discovery.service import DiscoveryService
    from fetchbox.modules.media.service import MediaService

log = structlog.get_logger(__name__)
KEEP = 6 * 3600.0
SERIES_KEEP = 24 * 3600.0  # a title's series alone (Explore's gaps): changes seldom
MORE = 20  # titles like it, after its series
AT_ONCE = 4  # titles looked up at a time (their details: cached by discovery)
Video = Literal["movie", "series"]


class RelatedItem(TitleSummary):
    title_id: str | None = Field(None, description="In the library already: its title")
    this: bool = Field(False, description="The title asked about (its place in the series)")
    series: bool = Field(False, description="In its series (else: like it)")


class RelatedArtist(BaseModel):
    name: str
    picture_url: str | None = None
    title_id: str | None = Field(None, description="In the library already: its title")
    mbid: str | None = Field(
        None, description="Its MusicBrainz artist id, where MusicBrainz links its Deezer page "
        "to it alone (asked for by the artist's id)",
    )  # fmt: skip


class RelatedOut(BaseModel):
    name: str = Field("", description='A movie series\' name ("Dune Collection"); shows: none')
    items: list[RelatedItem] = []
    collection_id: int | None = Field(
        None,
        description="A movie series' TMDB collection (follow: themoviedb.org/collection/<id>)",
    )


def _summary(d: TitleSummary) -> TitleSummary:
    return TitleSummary.model_validate(d.model_dump(include=set(TitleSummary.model_fields)))


class Related:
    def __init__(self, discovery: DiscoveryService, media: MediaService) -> None:
        self.discovery = discovery
        self.media = media
        self.open_provider: OpenProvider | None = None  # (Wikidata's; tests: a fake)
        self._kept: dict[tuple[str, int], tuple[float, str, list[TitleSummary]]] = {}
        self._series_len: dict[tuple[str, int], int] = {}
        self._series_only: dict[tuple[str, int], tuple[float, str, list[TitleSummary]]] = {}
        self._artists: dict[str, tuple[float, list[tuple[str, str | None]]]] = {}
        self.deezer_transport: Any = None  # (tests: a fake Deezer)
        self.music: Any = None  # (MusicService: what MusicBrainz links an artist to)
        self.listenbrainz_transport: Any = None  # (tests: a fake ListenBrainz)
        self._by_id: dict[str, tuple[float, list[tuple[str, str | None, str | None]]]] = {}
        self._collections: dict[int, int] = {}  # movie -> its TMDB collection, when it has one

    def _wikidata(self) -> OpenProvider:
        p = self.discovery.provider()
        if isinstance(p, OpenProvider):
            return p
        if self.open_provider is None:
            self.open_provider = OpenProvider()
        return self.open_provider

    async def get(self, kind: Video, tmdb_id: int) -> RelatedOut:
        key = (kind, int(tmdb_id))
        hit = self._kept.get(key)
        if hit is None or time.monotonic() - hit[0] > KEEP:
            try:
                name, items = await (self._movie(tmdb_id) if kind == "movie"
                                     else self._series(tmdb_id))  # fmt: skip
            except Exception as exc:  # (a source down: nothing this time, asked again later)
                log.info("related.failed", kind=kind, tmdb_id=tmdb_id, error=repr(exc))
                return RelatedOut()
            self._series_len[key] = len(items)
            items = await self._with_more(kind, tmdb_id, items)
            hit = (time.monotonic(), name, items)
            self._kept[key] = hit
        _, name, items = hit
        owned = {int(t.tmdb_id): t.id for t in await self.media.all_titles()
                 if t.kind == kind and t.tmdb_id}  # fmt: skip
        n = self._series_len.get(key, len(items))
        cid = self._collections.get(int(tmdb_id)) if kind == "movie" else None
        return RelatedOut(name=name, collection_id=cid, items=[
            RelatedItem(**s.model_dump(), title_id=owned.get(s.tmdb_id), this=s.tmdb_id == tmdb_id,
                        series=at < n)
            for at, s in enumerate(items)
        ])  # fmt: skip

    async def series_of(self, kind: Video, tmdb_id: int) -> tuple[str, list[TitleSummary]]:
        """A title's series alone, without titles like it (a movie's: itself among them; a
        show's sequels, prequels and spin-offs), kept a day. Raises when its source is down."""
        source = "tmdb" if isinstance(self.discovery.provider(), TmdbProvider) else "open"
        key = (f"{kind}:{source}", int(tmdb_id))  # (a TMDB key added: its collections)
        hit = self._series_only.get(key)
        if hit is None or time.monotonic() - hit[0] > SERIES_KEEP:
            name, items = await (self._movie(tmdb_id) if kind == "movie"
                                 else self._series(tmdb_id))  # fmt: skip
            hit = (time.monotonic(), name, items)
            self._series_only[key] = hit
        return hit[1], hit[2]

    async def _with_more(
        self, kind: Video, tmdb_id: int, series: list[TitleSummary]
    ) -> list[TitleSummary]:
        """Its series, then TMDB's recommendations (each once; not itself): with a TMDB key
        only; a failure leaves the series alone."""
        p = self.discovery.provider()
        if not isinstance(p, TmdbProvider):
            return series
        try:
            recs = await p.recommendations(kind, tmdb_id)
        except Exception as exc:
            log.info("related.recommendations_failed", kind=kind, tmdb_id=tmdb_id, error=repr(exc))
            return series
        seen = {s.tmdb_id for s in series} | {tmdb_id}
        more = [r for r in recs if r.tmdb_id not in seen and not seen.add(r.tmdb_id)]  # type: ignore[func-returns-value]
        return [*series, *more[:MORE]]

    async def artists(self, name: str, mbid: str | None = None) -> list[RelatedArtist]:
        """Artists like this one (Deezer's), those in the library marked. ``mbid``: by the
        Deezer page MusicBrainz links to that artist alone (never a namesake's, as by name:
        the 60s Nirvana's would be the grunge band's); none when it links none. Each
        one's own MusicBrainz artist, where MusicBrainz links its Deezer page to one: marked
        in the library by it, not by name. Without ``mbid``: by name (older pages)."""
        if mbid and self.music is not None:
            return await self._artists_of(mbid)
        key = name.strip().casefold()
        hit = self._artists.get(key)
        if hit is None or time.monotonic() - hit[0] > KEEP:
            dz = Deezer(transport=self.deezer_transport)
            try:
                found = await dz.related_artists(name)
            except Exception as exc:
                log.info("related.artists_failed", name=name, error=repr(exc))
                return []
            finally:
                await dz.aclose()
            hit = (time.monotonic(), found)
            self._artists[key] = hit
        owned = {
            t.name.casefold(): t.id for t in await self.media.all_titles() if t.kind == "music"
        }
        return [RelatedArtist(name=n, picture_url=pic, title_id=owned.get(n.casefold()))
                for n, pic in hit[1]]  # fmt: skip

    async def _artists_of(self, mbid: str) -> list[RelatedArtist]:
        from fetchbox.providers.metadata.deezer import DeezerError
        from fetchbox.providers.metadata.musicbrainz import MusicBrainzError

        hit = self._by_id.get(mbid)
        if hit is None or time.monotonic() - hit[0] > KEEP:
            music = self.music
            dz = Deezer(transport=self.deezer_transport)
            mb = music.client()
            try:
                own = await music.own_deezer(mbid, await music.links(mbid))
                page = await dz.fans_of(own) if len(own) > 1 else (own[0] if own else None)
                if not page:  # no Deezer page of theirs alone: ListenBrainz's, by their id
                    return await self._similar(mbid)
                found = await dz.related_to(page)
                try:  # (whose each is: one MusicBrainz request for them all)
                    owners: dict[int, list[str]] | None = await mb.deezer_owners(
                        [i for i, _n, _p in found]
                    )
                except MusicBrainzError:
                    owners = None  # (not known now: marked by name, as before)
            except (DeezerError, MusicBrainzError) as exc:
                log.info("related.artists_failed", mbid=mbid, error=repr(exc))
                return []
            finally:
                await dz.aclose()
                await mb.aclose()

            def whose(i: int) -> str | None:
                mine = (owners or {}).get(i, [])
                return mine[0] if len(mine) == 1 else None

            rows = [(n, pic, whose(i)) for i, n, pic in found]
            hit = (time.monotonic(), rows)
            if owners is not None:  # (kept only when whose each is was known)
                self._by_id[mbid] = hit
            known = owners is not None
        else:
            known = True
        titles = [t for t in await self.media.all_titles() if t.kind == "music"]
        by_mbid = {t.mbid: t.id for t in titles if t.mbid}
        by_name = {t.name.casefold(): t.id for t in titles}
        return [RelatedArtist(name=n, picture_url=pic, mbid=m,
                              title_id=by_mbid.get(m) if m else (None if known
                                                                 else by_name.get(n.casefold())))
                for n, pic, m in hit[1]]  # fmt: skip

    async def _similar(self, mbid: str) -> list[RelatedArtist]:
        """Artists ListenBrainz's listeners of this one also listen to (by its MusicBrainz
        id: never a namesake's), without pictures; none when it doesn't answer."""
        from fetchbox.providers.metadata.listenbrainz import ListenBrainz, ListenBrainzError

        key = f"lb:{mbid}"
        hit = self._by_id.get(key)
        if hit is None or time.monotonic() - hit[0] > KEEP:
            lb = ListenBrainz(transport=self.listenbrainz_transport)
            try:
                found = await lb.similar_artists(mbid)
            except ListenBrainzError as exc:
                log.info("related.similar_failed", mbid=mbid, error=str(exc))
                return []
            finally:
                await lb.aclose()
            hit = (time.monotonic(), [(n, None, m) for m, n in found])
            self._by_id[key] = hit
        by_mbid = {t.mbid: t.id for t in await self.media.all_titles()
                   if t.kind == "music" and t.mbid}  # fmt: skip
        return [RelatedArtist(name=n, picture_url=None, mbid=m, title_id=by_mbid.get(m or ""))
                for n, _p, m in hit[1]]  # fmt: skip

    async def _details(self, kind: Video, ids: list[int]) -> list[TitleSummary]:
        gate = asyncio.Semaphore(AT_ONCE)

        async def one(i: int) -> TitleSummary | None:
            async with gate:
                try:
                    d = await (self.discovery.movie(i) if kind == "movie"
                               else self.discovery.series(i))  # fmt: skip
                except Exception:
                    return None
            return _summary(d)

        return [s for s in await asyncio.gather(*(one(i) for i in ids)) if s is not None]

    async def _movie(self, tmdb_id: int) -> tuple[str, list[TitleSummary]]:
        p = self.discovery.provider()
        if isinstance(p, TmdbProvider):
            cid = await p.collection_of(tmdb_id)
            if cid is None:
                return "", []
            name, parts = await p.collection(cid)
            if len(parts) > 1:
                self._collections[int(tmdb_id)] = int(cid)
            return (name, parts) if len(parts) > 1 else ("", [])
        name, ids = await self._wikidata().movie_series(tmdb_id)
        return (name, await self._details("movie", ids)) if ids else ("", [])

    async def _series(self, tmdb_id: int) -> tuple[str, list[TitleSummary]]:
        ids = await self._wikidata().show_relations(tmdb_id)
        if not ids:
            return "", []
        found = await self._details("series", ids)
        found.sort(key=lambda s: (s.year is None, s.year or 0, s.name))
        return "", found
