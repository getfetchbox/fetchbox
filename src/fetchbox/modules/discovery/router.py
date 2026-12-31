from __future__ import annotations

import asyncio
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from fetchbox.core.errors import ProblemError
from fetchbox.core.errors import problem_responses as pr
from fetchbox.modules.auth.deps import require
from fetchbox.modules.discovery.collections import Collections, CollectionsOut
from fetchbox.modules.discovery.related import Related, RelatedArtist, RelatedOut
from fetchbox.modules.discovery.service import DiscoveryService
from fetchbox.providers.metadata import (
    MediaKind,
    MovieDetail,
    PersonHit,
    SeriesDetail,
    TitleSummary,
)

router = APIRouter(prefix="/discovery", tags=["discovery"])
_read = [Depends(require("discovery:read"))]
_errors = pr(404, 502, 503)


def _svc(request: Request) -> DiscoveryService:
    svc: DiscoveryService = request.app.state.discovery
    return svc


class SearchHit(TitleSummary):
    in_library: str | None = Field(
        default=None, description="Already in the library: its title's id"
    )


@router.get("/search", response_model=list[SearchHit], dependencies=_read, responses=_errors)
async def search(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    kind: MediaKind = "movie",
    year: int | None = Query(None, ge=1870, le=2200),
) -> list[SearchHit]:
    """Search for movies or shows: TMDB with a key, else TVmaze (shows) and Wikidata
    (movies), no key needed. Each says if it's in the library already."""
    hits = await _svc(request).search(q, kind, year)
    mine = await request.app.state.media.ids_by_tmdb(kind, [h.tmdb_id for h in hits])
    return [SearchHit(**h.model_dump(), in_library=mine.get(h.tmdb_id)) for h in hits]


class SubjectOut(BaseModel):
    subjects: list[str] = Field(
        description='The subjects it found for the words ("food", '
        '"food truck"); empty: the words aren\'t one'
    )
    items: list[SearchHit] = Field(description="Titles about them, most popular first")


@router.get("/about", response_model=SubjectOut, dependencies=_read, responses=_errors)
async def about(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    kind: MediaKind = "movie",
) -> SubjectOut:
    """Movies or shows about a subject, for Add's search beside the names that match:
    "food" gives Chef, The Menu, Ratatouille. TMDB's subject keywords (needs a TMDB key;
    none without one). Each says if it's in the library already."""
    subjects, hits = await _svc(request).about(q, kind)
    mine = await request.app.state.media.ids_by_tmdb(kind, [h.tmdb_id for h in hits])
    return SubjectOut(subjects=subjects,
                    items=[SearchHit(**h.model_dump(), in_library=mine.get(h.tmdb_id))
                           for h in hits])  # fmt: skip


class EpisodeHitOut(BaseModel):
    name: str
    season: int
    episode: int
    show: TitleSummary = Field(description="Its show, as a search result gives it")
    wikidata: str = Field(description="Where it was found (a Wikidata item)")


@router.get("/episodes", response_model=list[EpisodeHitOut], dependencies=_read)
async def episodes(
    request: Request, q: str = Query(min_length=1, max_length=200)
) -> list[EpisodeHitOut]:
    """TV episodes by their name, for Add's search of shows ("Ozymandias": Breaking Bad's
    S5 E14), each with its show to add for just that episode; up to 5, an exact name first.
    From Wikidata (the episodes it has: most of the well-known shows'); none when it can't
    be reached."""
    return [
        EpisodeHitOut(
            name=h.name, season=h.season, episode=h.episode, show=show, wikidata=h.wikidata
        )
        for h, show in await _svc(request).episodes(q)
    ]


@router.get("/people", response_model=list[PersonHit], dependencies=_read)
async def people(request: Request, q: str = Query(min_length=1, max_length=200)) -> list[PersonHit]:
    """People by name, for Add's search of movies and shows: actors, directors, writers
    (known for at least one title; each word searched for starts a word of their name; the
    well known, or anyone whose whole name was typed),
    up to 8, the most known first. Each opens their page (``/trending/explore/person``).
    Needs a TMDB key: none without one, or when TMDB can't be reached."""
    return await _svc(request).people(q)


_LANG = Query(None, pattern=r"^[a-z]{2}(-[A-Z]{2})?$",
              description="For someone reading Fetchbox in another language (ja, pt-BR): "
              "what TMDB has in it in place of the English (a TMDB key needed; English "
              "where none)")  # fmt: skip


class MovieDates(BaseModel):
    tmdb_id: int
    cinema: date | None = Field(description="In cinemas (else its release date)")
    digital: date | None = Field(
        description="To buy or rent digitally: when it can usually be downloaded"
    )
    disc: date | None = Field(description="On disc")


MAX_DATES = 40  # (a list's worth: Add's results, a Trending list)


@router.get("/movies/dates", response_model=list[MovieDates], dependencies=_read,
            responses=pr(422))  # fmt: skip
async def movie_dates(request: Request, ids: str = Query(max_length=600)) -> list[MovieDates]:
    """Movies' cinema, digital and disc dates (``ids``: TMDB ids, comma-separated), for
    Add's lists to say when each can be downloaded. From the same cached details the Add
    dialog uses; one that can't be looked up is left out."""
    wanted = list(dict.fromkeys(int(i) for i in ids.split(",") if i.strip().isdigit()))
    if len(wanted) > MAX_DATES:
        raise ProblemError(422, "Validation Failed", f"at most {MAX_DATES} movies at once")
    svc, gate = _svc(request), asyncio.Semaphore(5)

    async def one(tmdb_id: int) -> MovieDates | None:
        async with gate:
            try:
                m = await svc.movie(tmdb_id)
            except Exception:  # not found, a source down: just not shown
                return None
        return MovieDates(tmdb_id=tmdb_id, cinema=m.theatrical_date or m.release_date,
                          digital=m.digital_date, disc=m.physical_date)  # fmt: skip

    return [d for d in await asyncio.gather(*(one(i) for i in wanted)) if d is not None]


@router.get("/movies/{tmdb_id}", response_model=MovieDetail, dependencies=_read, responses=_errors)
async def movie(tmdb_id: int, request: Request, language: str | None = _LANG) -> MovieDetail:
    if language and language != "en":
        return await _svc(request).local_detail("movie", tmdb_id, language)  # type: ignore[return-value]
    return await _svc(request).movie(tmdb_id)


@router.get("/series/{tmdb_id}", response_model=SeriesDetail, dependencies=_read, responses=_errors)
async def series(tmdb_id: int, request: Request, language: str | None = _LANG) -> SeriesDetail:
    if language and language != "en":
        return await _svc(request).local_detail("series", tmdb_id, language)  # type: ignore[return-value]
    return await _svc(request).series(tmdb_id)


class LocalSummary(BaseModel):
    name: str | None = None
    overview: str | None = None
    poster_url: str | None = None


@router.get("/local", response_model=dict[str, LocalSummary], dependencies=_read)
async def local(
    request: Request,
    language: str = Query(pattern=r"^[a-z]{2}(-[A-Z]{2})?$"),
    ids: str = Query(max_length=2000, description='"movie:603,series:95396", at most 60'),
) -> dict[str, LocalSummary]:
    """Search results' and trending titles' names, overviews and posters in
    ``language``, where TMDB has them (a TMDB key needed): "movie:603" -> them."""
    wanted: list[tuple[MediaKind, int]] = []
    for part in ids.split(",")[:60]:
        kind, _, num = part.partition(":")
        if kind in ("movie", "series") and num.isdigit():
            wanted.append((kind, int(num)))  # type: ignore[arg-type]
    found = await _svc(request).local_summaries(language, wanted)
    return {k: LocalSummary(name=t.name, overview=t.overview, poster_url=t.poster_url)
            for k, t in found.items()}  # fmt: skip


@router.get("/collections", response_model=CollectionsOut, dependencies=_read)
async def collections(
    request: Request, kind: Literal["movie", "series", "music"] = "movie"
) -> CollectionsOut:
    """Complete your collections: film series you have some of (TMDB collections, needs a
    key), shows with seasons out you don't have, artists with studio albums you don't have;
    each with what's missing, nearest to complete first. Which collections your films are
    in is found in the background: ``reading`` says it's still at it (ask again)."""
    c: Collections = request.app.state.collections
    return await c.get(kind)


@router.get("/related", response_model=RelatedOut, dependencies=_read)
async def related(
    request: Request, tmdb_id: int = Query(ge=1), kind: Literal["movie", "series"] = "movie"
) -> RelatedOut:
    """A movie's series (its TMDB collection; without a key, Wikidata's), in order, the movie
    among them; a show's sequels, prequels and spin-offs (Wikidata). What's in the library
    is marked. None: no items."""
    r: Related = request.app.state.related
    return await r.get(kind, tmdb_id)


@router.get("/related-artists", response_model=list[RelatedArtist], dependencies=_read)
async def related_artists(
    request: Request,
    name: str = Query(min_length=1),
    mbid: str | None = Query(None, min_length=36, max_length=36,
                             description="The artist's MusicBrainz id: by what MusicBrainz "
                             "links to them (never a namesake's); else by name"),
) -> list[RelatedArtist]:  # fmt: skip
    """Artists like this one (Deezer's), the most alike first; those in the library marked.
    Deezer doesn't know it: none."""
    r: Related = request.app.state.related
    return await r.artists(name, mbid)
