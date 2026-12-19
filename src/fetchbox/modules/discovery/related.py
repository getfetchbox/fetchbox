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


class RelatedOut(BaseModel):
    name: str = Field("", description='A movie series\' name ("Dune Collection"); shows: none')
    items: list[RelatedItem] = []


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
        return RelatedOut(name=name, items=[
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

    async def artists(self, name: str) -> list[RelatedArtist]:
        """Artists like ``name`` (Deezer's), those in the library marked; none when Deezer
        doesn't know it or is down."""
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
