"""TMDB (themoviedb.org) metadata provider, API v3.

Accepts either a v3 API key (sent as the ``api_key`` query parameter) or a v4 read
access token (sent as ``Authorization: Bearer``). ``core.logging`` keeps the httpx
loggers at WARNING and redacts ``api_key=`` in any URL that is logged anyway.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime
from typing import Any, ClassVar, Literal

import httpx
from pydantic import BaseModel, Field, SecretStr

from fetchbox.core.providers import TestResult, registry
from fetchbox.providers.metadata import (
    SOURCE_LANGUAGES,
    EpisodeDetail,
    ExternalSource,
    LocalText,
    MediaKind,
    MetadataError,
    MetadataProvider,
    MovieDetail,
    PersonCredit,
    PersonDetail,
    PersonHit,
    SeasonDetail,
    SeriesDetail,
    TitleSummary,
    Video,
    episode_name,
    score,
)

API_URL = "https://api.themoviedb.org/3"
IMAGE_URL = "https://image.tmdb.org/t/p/w500"
BACKDROP_URL = "https://image.tmdb.org/t/p/w1280"  # wide pictures: Add's banner and tiles
BACKDROP_URL = "https://image.tmdb.org/t/p/w1280"
STILL_URL = "https://image.tmdb.org/t/p/w300"
MAX_BACKDROPS = 16  # a title's scenes (its slides show them all, before its posters)
MAX_POSTERS = 24  # posters offered to choose from
MAX_VIDEOS = 30  # a title's (or a season's) trailers, teasers and other videos
# TMDB's kinds of video, in the order they play: the trailers, the teasers, then the rest
# (a kind it adds later comes last)
VIDEO_KINDS = ("Trailer", "Teaser", "Featurette", "Behind the Scenes", "Clip", "Bloopers",
               "Opening Credits")  # fmt: skip
TRAILER_KINDS = ("Trailer", "Teaser")
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_RETRY_AFTER = 5.0
ENDED = {"Ended", "Canceled"}
_EXTERNAL_ID = {"imdb": re.compile(r"tt\d{1,10}"), "tvdb": re.compile(r"\d{1,10}")}


class TmdbSettings(BaseModel):
    api_key: SecretStr = Field(
        description="TMDB API key (v3) or API read access token (v4), from "
        "themoviedb.org/settings/api"
    )
    language: str = Field(
        default="en-US",
        pattern=r"^[a-z]{2}(-[A-Z]{2})?$",
        description="Language for titles and overviews",
    )
    include_adult: bool = False


def _date(v: Any) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except (TypeError, ValueError):
        return None


def _poster(path: Any) -> str | None:
    return f"{IMAGE_URL}{path}" if isinstance(path, str) and path else None


def _backdrops(block: Any) -> list[str]:
    """The title's backdrops: ones without text first (a language of null), then best rated."""
    shots = [b for b in (block or {}).get("backdrops") or [] if isinstance(b.get("file_path"), str)]
    shots.sort(key=lambda b: (b.get("iso_639_1") is not None, -(b.get("vote_average") or 0)))
    return [f"{BACKDROP_URL}{b['file_path']}" for b in shots[:MAX_BACKDROPS]]


def _posters(block: Any) -> list[str]:
    """The title's posters to choose from: best rated first (its own first of all)."""
    rows = [p for p in (block or {}).get("posters") or [] if isinstance(p.get("file_path"), str)]
    rows.sort(key=lambda p: -(p.get("vote_average") or 0))
    return list(dict.fromkeys(f"{IMAGE_URL}{p['file_path']}" for p in rows))[:MAX_POSTERS]


def _still(path: Any) -> str | None:
    return f"{STILL_URL}{path}" if isinstance(path, str) and path else None


def _release_dates(block: Any) -> dict[int, date]:
    """TMDB release type -> earliest date in any country (2 limited theatrical,
    3 theatrical, 4 digital, 5 physical)."""
    out: dict[int, date] = {}
    for country in (block or {}).get("results") or []:
        for r in country.get("release_dates") or []:
            kind, when = r.get("type"), _date((r.get("release_date") or "")[:10])
            if isinstance(kind, int) and when and (kind not in out or when < out[kind]):
                out[kind] = when
    return out


PROFILE_URL = "https://image.tmdb.org/t/p/w185"
QID = re.compile(r"Q[1-9]\d*")  # a Wikidata item
MAX_CREW = 3  # a title's directors or creators shown after its cast
PER_JOB = 2  # then its other main crew, in this order, up to this many each
OTHER_CREW = {"Screenplay": "writer", "Writer": "writer", "Teleplay": "writer",
              "Original Music Composer": "composer", "Director of Photography": "cinematography",
              "Editor": "editor"}  # fmt: skip
# a person's page: the crew jobs it lists, and the parts and shows that aren't acting
CrewRole = Literal["directing", "creator", "writing", "music", "cinematography", "editing"]
CREW_ROLES: dict[Any, CrewRole] = {
    "Director": "directing",
    "Creator": "creator",
    "Screenplay": "writing",
    "Writer": "writing",
    "Teleplay": "writing",
    "Original Music Composer": "music",
    "Director of Photography": "cinematography",
    "Editor": "editing",
}
SELF = re.compile(r"\b(self|himself|herself|themselves|themself)\b", re.IGNORECASE)
NOT_ACTING_GENRES = frozenset({10763, 10764, 10767})  # TMDB's News, Reality, Talk
DOCUMENTARY = 99


def _extras(r: dict[str, Any], certification: str | None) -> dict[str, Any]:
    """Tagline, rating, certification, the first-billed cast, and the trailer."""

    def person(c: dict[str, Any], **more: Any) -> dict[str, Any]:
        photo = c.get("profile_path")
        return {"name": c["name"], "photo_url": f"{PROFILE_URL}{photo}" if photo else None,
                "tmdb_id": c["id"] if isinstance(c.get("id"), int) else None, **more}  # fmt: skip

    # the first-billed cast, then who made it: a movie's directors, a show's creators, then
    # the other main crew (writers, composer, cinematographer, editor); one who also acts
    # is listed once, with the cast, labelled with their job too
    seen: set[Any] = set()

    def once(people: list[dict[str, Any]], most: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for c in people:
            if (key := c["tmdb_id"] or c["name"]) not in seen and len(out) < most:
                seen.add(key)
                out.append(c)
        return out

    credits = [c for c in (r.get("credits") or {}).get("crew") or []
               if isinstance(c, dict) and c.get("name")]  # fmt: skip
    crew = once([person(c, job="director") for c in credits if c.get("job") == "Director"]
                + [person(c, job="creator") for c in r.get("created_by") or []
                   if isinstance(c, dict) and c.get("name")], MAX_CREW)  # fmt: skip
    for job in dict.fromkeys(OTHER_CREW.values()):
        crew += once([person(c, job=job) for c in credits
                      if OTHER_CREW.get(c.get("job") or "") == job], PER_JOB)  # fmt: skip
    jobs = {c["tmdb_id"]: c for c in crew if c["tmdb_id"] is not None}
    cast: list[dict[str, Any]] = []
    for c in ((r.get("credits") or {}).get("cast") or [])[:12]:
        if isinstance(c, dict) and c.get("name"):
            them = person(c, character=c.get("character") or None)
            if c.get("id") in jobs:
                them["job"] = jobs.pop(c["id"])["job"]
            cast.append(them)
    cast += [c for c in crew if c["tmdb_id"] is None or c["tmdb_id"] in jobs]
    trailers = _videos(r.get("videos"))
    votes = r.get("vote_count")
    return {
        "tagline": (r.get("tagline") or "").strip() or None,
        "rating": score(r.get("vote_average"), votes),
        "votes": votes if isinstance(votes, int) else None,
        "certification": certification,
        "cast": cast,
        "trailer_url": trailers[0].url if trailers else None,
        "trailers": trailers,
    }


def _videos(block: Any) -> list[Video]:
    """The trailers (official first, newest first), then the teasers the same way, then the
    other videos (featurettes, behind the scenes, clips…) a kind at a time the same way:
    YouTube ones, each once, at most ``MAX_VIDEOS``. TMDB gives the ones in the language
    asked."""
    rows = block.get("results") if isinstance(block, dict) else None
    found = [v for v in (rows if isinstance(rows, list) else [])
             if isinstance(v, dict) and v.get("site") == "YouTube"
             and isinstance(v.get("type"), str) and v["type"].strip()
             and isinstance(v.get("key"), str) and v["key"]]  # fmt: skip
    kind = {k: i for i, k in enumerate(VIDEO_KINDS)}
    found.sort(key=lambda v: str(v.get("published_at") or ""), reverse=True)  # newest first
    found.sort(key=lambda v: (kind.get(v["type"], len(kind)), not v.get("official", True)))
    out: dict[str, Video] = {}
    for v in found:
        url = f"https://www.youtube.com/watch?v={v['key']}"
        if url not in out:
            name = v.get("name")
            name = (name.strip() or None) if isinstance(name, str) else None
            out[url] = Video(url=url, name=name, type=v["type"].strip(),
                             official=bool(v.get("official", True)))  # fmt: skip
    return list(out.values())[:MAX_VIDEOS]


def _show_trailers(own: list[Video], seasons: list[SeasonDetail]) -> list[Video]:
    """A show's own videos, without any a season has (each in one place). With no trailer
    of its own left, its newest season's trailers (not the specials') come first, so the
    show's Trailer button still starts on one."""
    theirs = {v.url for s in seasons for v in s.trailers}
    mine = [v for v in own if v.url not in theirs]
    if any(v.type in TRAILER_KINDS for v in mine):
        return mine
    with_some = [s for s in seasons if any(v.type in TRAILER_KINDS for v in s.trailers)]
    if not with_some:
        return mine
    newest = max(with_some, key=lambda s: (s.number > 0, s.number))
    return [v for v in newest.trailers if v.type in TRAILER_KINDS] + mine


def _show(extras: dict[str, Any], seasons: list[SeasonDetail]) -> dict[str, Any]:
    trailers = _show_trailers(extras["trailers"], seasons)
    return {**extras, "trailers": trailers, "trailer_url": trailers[0].url if trailers else None}


def _movie_certification(block: Any) -> str | None:
    """The US certification (PG-13, R…), else the first given anywhere."""
    rows = (block or {}).get("results") or []
    for country in sorted(rows, key=lambda c: c.get("iso_3166_1") != "US"):
        for r in country.get("release_dates") or []:
            if (r.get("certification") or "").strip():
                return str(r["certification"]).strip()
    return None


def _tv_certification(block: Any) -> str | None:
    rows = (block or {}).get("results") or []
    for c in sorted(rows, key=lambda c: c.get("iso_3166_1") != "US"):
        if (c.get("rating") or "").strip():
            return str(c["rating"]).strip()
    return None


def _translated_titles(block: Any, *exclude: str | None) -> list[str]:
    """Its title in each language TMDB's people translated it into ("Tony - Diario di un
    giovane cuoco"), once each."""
    rows = (block or {}).get("translations") if isinstance(block, dict) else None
    seen = {e for e in exclude if e}
    out: list[str] = []
    for r in rows or []:
        data = r.get("data") if isinstance(r, dict) else None
        t = ((data or {}).get("title") or (data or {}).get("name") or "").strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _alt_titles(block: Any, *exclude: str | None) -> list[str]:
    """``alternative_titles`` is {"titles": [...]} for movies, {"results": [...]} for TV."""
    if not isinstance(block, dict):
        return []
    rows = block.get("titles") or block.get("results") or []
    seen = {e for e in exclude if e}
    out: list[str] = []
    for r in rows:
        t = r.get("title") if isinstance(r, dict) else None
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


class TmdbProvider(MetadataProvider):
    kind: ClassVar[str] = "tmdb"
    Settings: ClassVar[type[BaseModel]] = TmdbSettings
    capabilities: ClassVar[frozenset[str]] = frozenset(
        {"search.movie", "search.series", "find.imdb", "find.tvdb", "changes"}
    )

    def __init__(
        self,
        settings: BaseModel,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        base_url: str = API_URL,
    ) -> None:
        super().__init__(settings)
        assert isinstance(settings, TmdbSettings)
        self.cfg = settings
        key = settings.api_key.get_secret_value().strip()
        headers = {"Accept": "application/json"}
        self._params: dict[str, str] = {"language": settings.language}
        if key.startswith("eyJ"):  # v4 token (a JWT)
            headers["Authorization"] = f"Bearer {key}"
        else:
            self._params["api_key"] = key
        self._http = httpx.AsyncClient(
            base_url=base_url, headers=headers, timeout=TIMEOUT, transport=transport
        )
        self._genres: dict[tuple[str, str], dict[int, str]] = {}  # genre names by language
        self._people: dict[tuple[int, str], str | None] = {}  # people's names by language

    async def aclose(self) -> None:
        await self._http.aclose()

    def _image_languages(self) -> str:
        """Images without text, then in English and in the chosen language."""
        return ",".join(dict.fromkeys(["null", "en", self._params["language"][:2]]))

    async def _get(self, path: str, **params: Any) -> dict[str, Any]:
        query = {**self._params, **{k: v for k, v in params.items() if v is not None}}
        for attempt in range(2):
            try:
                r = await self._http.get(path, params=query)
            except httpx.HTTPError as exc:
                raise MetadataError(
                    "unavailable", f"TMDB unreachable: {type(exc).__name__}"
                ) from None
            if r.status_code == 429 and attempt == 0:
                try:
                    wait = float(r.headers.get("Retry-After", "1"))
                except ValueError:
                    wait = 1.0
                await asyncio.sleep(min(max(wait, 0.0), MAX_RETRY_AFTER))
                continue
            break
        if r.status_code == 401:
            raise MetadataError("auth", "TMDB rejected the API key")
        if r.status_code == 404:
            raise MetadataError("not_found", f"TMDB has no {path}")
        if r.status_code == 429:
            raise MetadataError("rate_limited", "TMDB rate limit hit; try again shortly")
        if r.status_code >= 400:
            raise MetadataError("unavailable", f"TMDB returned HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError:
            raise MetadataError("unavailable", "TMDB returned invalid JSON") from None
        if not isinstance(data, dict):
            raise MetadataError("unavailable", "TMDB returned an unexpected response")
        return data

    # ---- Provider ---------------------------------------------------------------------------

    async def test(self) -> TestResult:
        try:
            await self._get("/configuration")
        except MetadataError as exc:
            return TestResult(ok=False, message=exc.message, details={"kind": exc.kind})
        return TestResult(ok=True, message="TMDB key works")

    # ---- MetadataProvider -------------------------------------------------------------------

    def _summary(self, kind: MediaKind, r: dict[str, Any]) -> TitleSummary:
        movie = kind == "movie"
        released = _date(r.get("release_date" if movie else "first_air_date"))
        return TitleSummary(
            kind=kind,
            tmdb_id=int(r["id"]),
            name=r.get("title" if movie else "name") or "",
            original_name=r.get("original_title" if movie else "original_name"),
            original_language=r.get("original_language") or None,
            year=released.year if released else None,
            released=released,
            overview=r.get("overview") or "",
            poster_url=_poster(r.get("poster_path")),
            rating=score(r.get("vote_average"), r.get("vote_count")),
            votes=r.get("vote_count") if isinstance(r.get("vote_count"), int) else None,
            animation=16 in r["genre_ids"] if isinstance(r.get("genre_ids"), list) else None,
        )

    async def search(
        self, query: str, kind: MediaKind, year: int | None = None
    ) -> list[TitleSummary]:
        if kind == "movie":
            data = await self._get(
                "/search/movie",
                query=query,
                year=year,
                include_adult=str(self.cfg.include_adult).lower(),
            )
        else:
            data = await self._get(
                "/search/tv",
                query=query,
                first_air_date_year=year,
                include_adult=str(self.cfg.include_adult).lower(),
            )
        return [self._summary(kind, r) for r in data.get("results", []) if r.get("id")]

    async def keywords(self, query: str) -> list[tuple[int, str]]:
        """TMDB's subject keywords for the words ("food": food, food truck, ...): (id, name)."""
        data = await self._get("/search/keyword", query=query)
        return [(int(r["id"]), str(r.get("name") or "")) for r in data.get("results", [])
                if isinstance(r.get("id"), int) and r.get("name")]  # fmt: skip

    async def about(
        self,
        kind: MediaKind,
        keyword_ids: list[int],
        page: int = 1,
        *,
        all_of: bool = False,
        genre_ids: list[int] | None = None,
    ) -> list[TitleSummary]:
        """Movies or shows tagged with any of these subjects (``all_of``: with every one),
        and of all these genres, most popular first (enough votes to be known, so a stray
        tag on an obscure title doesn't lead)."""
        what = "movie" if kind == "movie" else "tv"
        data = await self._get(
            f"/discover/{what}",
            with_keywords=(",".join if all_of else "|".join)(map(str, keyword_ids)) or None,
            with_genres=",".join(map(str, genre_ids or [])) or None,
            sort_by="popularity.desc", page=page,
            **{"vote_count.gte": 100 if kind == "movie" else 40},
        )  # fmt: skip
        return [self._summary(kind, r) for r in data.get("results", []) if r.get("id")]

    async def search_people(self, query: str) -> list[PersonHit]:
        """People by name (actors, directors, writers), TMDB's most known first."""
        adult = self.cfg.include_adult
        data = await self._get("/search/person", query=query, include_adult=str(adult).lower())
        out = []
        for r in data.get("results") or []:
            if not isinstance(r, dict) or not isinstance(r.get("id"), int) or not r.get("name"):
                continue
            if r.get("adult") and not adult:
                continue
            titles = [t for k in r.get("known_for") or [] if isinstance(k, dict)
                      if isinstance(t := k.get("title") or k.get("name"), str) and t]  # fmt: skip
            photo = r.get("profile_path")
            out.append(PersonHit(
                tmdb_id=r["id"], name=r["name"],
                photo_url=f"{PROFILE_URL}{photo}" if isinstance(photo, str) and photo else None,
                known_for=r.get("known_for_department") or None, known_titles=titles,
                popularity=r["popularity"] if isinstance(r.get("popularity"), int | float) else 0,
            ))  # fmt: skip
        return out

    async def trending(self, kind: MediaKind, window: str = "week") -> list[TitleSummary]:
        """TMDB's trending movies or shows, today or this week (its own popularity)."""
        what = "movie" if kind == "movie" else "tv"
        data = await self._get(f"/trending/{what}/{'day' if window == 'day' else 'week'}")
        return [self._summary(kind, r) for r in data.get("results", []) if r.get("id")]

    # ---- browsing (Add's and Discover's rows) ------------------------------------------------

    async def browse(
        self, kind: MediaKind, path: str, **params: Any
    ) -> list[tuple[TitleSummary, str | None, list[int]]]:
        """A TMDB list (popular, top rated, a discover query…): each title with its wide
        picture (its backdrop) and its genres' ids."""
        data = await self._get(path, **params)
        return [
            (
                self._summary(kind, r),
                f"{BACKDROP_URL}{r['backdrop_path']}" if isinstance(r.get("backdrop_path"), str)
                and r["backdrop_path"] else None,
                [g for g in r.get("genre_ids") or [] if isinstance(g, int)],
            )
            for r in data.get("results", [])
            if r.get("id")
        ]  # fmt: skip

    async def watch_providers(self, kind: MediaKind, region: str) -> list[dict[str, Any]]:
        """The streaming services TMDB knows in a country (their data is JustWatch's): id,
        name, logo and its order there."""
        what = "movie" if kind == "movie" else "tv"
        data = await self._get(f"/watch/providers/{what}", watch_region=region)
        return [
            {"id": r["provider_id"], "name": r.get("provider_name") or "",
             "logo": _poster(r.get("logo_path")),
             "order": (r.get("display_priorities") or {}).get(
                 region, r.get("display_priority", 999))}
            for r in data.get("results") or []
            if isinstance(r.get("provider_id"), int)
        ]  # fmt: skip

    async def genres_en(self, kind: MediaKind) -> dict[int, str]:
        """Genre names by id, in English (what a search's words are matched with too)."""
        return await self._genre_names("movie" if kind == "movie" else "tv", "en-US")

    async def genres(self, kind: MediaKind) -> dict[int, str]:
        """Genre names by id, in the chosen language."""
        return await self._genre_names(
            "movie" if kind == "movie" else "tv", self._params["language"]
        )

    async def get_movie(self, ext_id: str) -> MovieDetail:
        r = await self._get(
            f"/movie/{int(ext_id)}",
            append_to_response="alternative_titles,translations,release_dates,images,credits,videos",
            include_image_language=self._image_languages(),
        )
        dates = _release_dates(r.get("release_dates"))
        base = self._summary("movie", r)
        return MovieDetail(
            **base.model_dump(exclude={"rating", "votes"}),  # (the details say theirs)
            imdb_id=r.get("imdb_id") or None,
            runtime=r.get("runtime") or None,
            status=r.get("status"),
            release_date=_date(r.get("release_date")),
            theatrical_date=dates.get(3) or dates.get(2),
            digital_date=dates.get(4),
            physical_date=dates.get(5),
            genres=[g["name"] for g in r.get("genres", []) if g.get("name")],
            alt_titles=_alt_titles(r.get("alternative_titles"), base.name, base.original_name),
            translated_titles=_translated_titles(
                r.get("translations"), base.name, base.original_name
            ),
            backdrop_urls=_backdrops(r.get("images")),
            poster_urls=_posters(r.get("images")),
            **await self._with_imdb(_extras(r, _movie_certification(r.get("release_dates")))),
        )

    async def collection_of(self, movie_id: int) -> int | None:
        """The collection (a film series: "Dune Collection") a movie is part of, if any."""
        r = await self._get(f"/movie/{int(movie_id)}")
        c = r.get("belongs_to_collection")
        return int(c["id"]) if isinstance(c, dict) and c.get("id") else None

    async def recommendations(self, kind: MediaKind, tmdb_id: int) -> list[TitleSummary]:
        """TMDB's "if you liked this": titles of the same kind, the most alike first."""
        r = await self._get(
            f"/{'tv' if kind == 'series' else 'movie'}/{int(tmdb_id)}/recommendations"
        )
        return [self._summary(kind, x) for x in r.get("results") or [] if x.get("id")]

    async def collection(self, collection_id: int) -> tuple[str, list[TitleSummary]]:
        """A collection's name and its movies, in the order they came out (one not dated yet
        last)."""
        r = await self._get(f"/collection/{int(collection_id)}")
        parts = [self._summary("movie", p) for p in r.get("parts") or [] if p.get("id")]
        parts.sort(key=lambda s: (s.released is None, s.released or date.max, s.name))
        return str(r.get("name") or ""), parts

    async def get_series(self, ext_id: str, *, episodes: bool = True) -> SeriesDetail:
        """The show; ``episodes`` False: without its seasons' episodes (one request, not one
        a season: its page opens with this, its episodes fill in after)."""
        tv_id = int(ext_id)
        r = await self._get(
            f"/tv/{tv_id}",
            append_to_response=(
                "alternative_titles,translations,external_ids,images,credits,videos,content_ratings"
            ),
            include_image_language=self._image_languages(),
        )
        base = self._summary("series", r)
        ids = r.get("external_ids") or {}
        runtimes = [x for x in r.get("episode_run_time") or [] if isinstance(x, int) and x > 0]
        numbers = [
            s["season_number"]
            for s in r.get("seasons", [])
            if isinstance(s.get("season_number"), int)
        ]
        seasons = (await asyncio.gather(*(self._season(tv_id, n) for n in numbers))
                   if episodes else [])  # fmt: skip
        return SeriesDetail(
            **base.model_dump(exclude={"rating", "votes"}),  # (the details say theirs)
            imdb_id=ids.get("imdb_id") or None,
            tvdb_id=ids.get("tvdb_id") or None,
            status=r.get("status"),
            ended=r.get("status") in ENDED,
            runtime=min(runtimes) if runtimes else None,
            genres=[g["name"] for g in r.get("genres", []) if g.get("name")],
            alt_titles=_alt_titles(r.get("alternative_titles"), base.name, base.original_name),
            translated_titles=_translated_titles(
                r.get("translations"), base.name, base.original_name
            ),
            backdrop_urls=_backdrops(r.get("images")),
            poster_urls=_posters(r.get("images")),
            seasons=list(seasons),
            **await self._with_imdb(
                _show(_extras(r, _tv_certification(r.get("content_ratings"))), list(seasons))
            ),
        )

    async def person(self, person_id: int) -> PersonDetail:
        """Someone, and the movies and shows they acted in, directed or created (playing
        themselves, and talk, news and reality shows, left out)."""
        r = await self._get(
            f"/person/{int(person_id)}", append_to_response="combined_credits,external_ids"
        )
        if not r.get("name"):
            raise MetadataError("not_found", f"TMDB has no person {person_id}")
        credits: dict[tuple[str, str, int], PersonCredit] = {}
        block = r.get("combined_credits") or {}
        rows = [(c, "acting") for c in block.get("cast") or []]
        rows += [(c, CREW_ROLES[c.get("job")]) for c in block.get("crew") or []
                 if c.get("job") in CREW_ROLES]  # fmt: skip
        for c, role in rows:
            what = c.get("media_type")
            if what not in ("movie", "tv") or not isinstance(c.get("id"), int):
                continue
            genres = [g for g in c.get("genre_ids") or [] if isinstance(g, int)]
            part = (c.get("character") or "").strip() or None
            if role == "acting" and (
                (part and SELF.search(part))
                or NOT_ACTING_GENRES.intersection(genres)
                or (not part and DOCUMENTARY in genres)  # (one about them)
            ):
                continue
            if role == "creator" and what != "tv":
                continue
            kind: MediaKind = "movie" if what == "movie" else "series"
            key = (role, kind, c["id"])
            if key in credits:  # (another part in the same title)
                had = credits[key]
                if part and had.character and part not in had.character:
                    had.character = f"{had.character} / {part}"
                continue
            backdrop = c.get("backdrop_path")
            credits[key] = PersonCredit(
                summary=self._summary(kind, c),
                backdrop_url=f"{BACKDROP_URL}{backdrop}" if isinstance(backdrop, str) else None,
                genre_ids=genres,
                role=role,
                character=part,
                popularity=float(c.get("popularity") or 0.0),
                episodes=c["episode_count"] if isinstance(c.get("episode_count"), int) else None,
            )
        photo = r.get("profile_path")
        imdb = (r.get("external_ids") or {}).get("imdb_id") or r.get("imdb_id")
        wikidata = (r.get("external_ids") or {}).get("wikidata_id")
        return PersonDetail(
            tmdb_id=int(r.get("id") or person_id),
            name=r.get("name") or "",
            photo_url=f"{IMAGE_URL}{photo}" if isinstance(photo, str) and photo else None,
            biography=(r.get("biography") or "").strip(),
            birthday=_date(r.get("birthday")),
            deathday=_date(r.get("deathday")),
            place_of_birth=r.get("place_of_birth") or None,
            known_for=r.get("known_for_department") or None,
            imdb_id=imdb if isinstance(imdb, str) and imdb.startswith("nm") else None,
            wikidata_id=wikidata if isinstance(wikidata, str) and QID.fullmatch(wikidata) else None,
            credits=list(credits.values()),
        )

    async def _with_imdb(self, extras: dict[str, Any]) -> dict[str, Any]:
        """Each cast member's IMDb id (one small lookup each, together; one that fails
        just has none)."""

        async def one(person: dict[str, Any]) -> None:
            if person.get("tmdb_id") is None:
                return
            try:
                ids = await self._get(f"/person/{person['tmdb_id']}/external_ids")
            except MetadataError:
                return
            imdb = ids.get("imdb_id")
            if isinstance(imdb, str) and imdb.startswith("nm"):
                person["imdb_id"] = imdb

        await asyncio.gather(*(one(p) for p in extras["cast"]))
        return extras

    async def _season(self, tv_id: int, number: int) -> SeasonDetail:
        s = await self._get(f"/tv/{tv_id}/season/{number}", append_to_response="videos")
        episodes = [
            EpisodeDetail(
                season=number,
                number=e["episode_number"],
                name=e.get("name"),
                air_date=_date(e.get("air_date")),
                runtime=e.get("runtime") or None,
                still_url=_still(e.get("still_path")),
                overview=(e.get("overview") or "").strip(),
            )
            for e in s.get("episodes", [])
            if isinstance(e.get("episode_number"), int)
        ]
        return SeasonDetail(
            number=number,
            name=s.get("name"),
            air_date=_date(s.get("air_date")),
            episode_count=len(episodes),
            episodes=episodes,
            poster_url=f"{IMAGE_URL}{s['poster_path']}" if s.get("poster_path") else None,
            trailers=_videos(s.get("videos")),
        )

    async def get_changes(self, kind: MediaKind, since: datetime) -> list[str]:
        path = "/movie/changes" if kind == "movie" else "/tv/changes"
        out: list[str] = []
        page, pages = 1, 1
        while page <= pages and page <= 50:
            data = await self._get(path, start_date=since.date().isoformat(), page=page)
            out += [str(r["id"]) for r in data.get("results", []) if r.get("id")]
            pages = int(data.get("total_pages") or 1)
            page += 1
        return out

    async def find_by_external_id(self, source: ExternalSource, value: str) -> TitleSummary | None:
        if not _EXTERNAL_ID[source].fullmatch(value):
            raise MetadataError("not_found", f"{value!r} is not a valid {source} id")
        data = await self._get(f"/find/{value}", external_source=f"{source}_id")
        for kind, key in (("movie", "movie_results"), ("series", "tv_results")):
            rows = data.get(key) or []
            if rows:
                return self._summary(kind, rows[0])  # type: ignore[arg-type]
        return None

    async def person_by_wikidata(self, qid: str) -> tuple[int, str] | None:
        """The one person TMDB has for this Wikidata item (its id and name), or None."""
        if not QID.fullmatch(qid):
            return None
        rows = (await self._get(f"/find/{qid}", external_source="wikidata_id")).get(
            "person_results"
        ) or []
        got = {r["id"]: r.get("name") or "" for r in rows if isinstance(r.get("id"), int)}
        return next(iter(got.items())) if len(got) == 1 else None

    # ---- in another language --------------------------------------------------------------

    async def local_text(
        self, kind: MediaKind, tmdb_id: int, lang: str, *, episodes: bool = True
    ) -> LocalText:
        """The title's name, tagline, overview, genres, poster and (``episodes``) episode
        names as TMDB's people translated them into ``lang`` (empty where nobody has)."""
        tag = SOURCE_LANGUAGES[lang].tmdb
        # TMDB keeps translations by language and country ("pt" + "BR"): the language's,
        # the country's first (pt-BR: Brazil's, else Portugal's)
        base, _, region = tag.partition("-")
        path = f"/movie/{tmdb_id}" if kind == "movie" else f"/tv/{tmdb_id}"
        d = await self._get(path, append_to_response="translations,images",
                            include_image_language=base)  # fmt: skip
        mine = [t for t in (d.get("translations") or {}).get("translations") or []
                if t.get("iso_639_1") == base]  # fmt: skip
        mine.sort(key=lambda t: t.get("iso_3166_1") != region)  # its home country's first
        data: dict[str, Any] = (mine[0].get("data") or {}) if mine else {}
        genres = await self._genre_names("movie" if kind == "movie" else "tv", tag)
        out = LocalText(
            name=(data.get("title") or data.get("name") or "").strip() or None,
            overview=(data.get("overview") or "").strip() or None,
            tagline=(data.get("tagline") or "").strip() or None,
            genres=[genres[g["id"]] for g in d.get("genres") or [] if g.get("id") in genres],
        )
        posters = [p for p in (d.get("images") or {}).get("posters") or []
                   if p.get("iso_639_1") == base and p.get("file_path")]  # fmt: skip
        if posters:
            best = max(
                posters, key=lambda p: (p.get("vote_average") or 0, p.get("vote_count") or 0)
            )
            out.poster_url = f"{IMAGE_URL}{best['file_path']}"
        if kind == "series" and episodes:
            for s in d.get("seasons") or []:
                n = s.get("season_number")
                if not isinstance(n, int):
                    continue
                season = await self._get(f"/tv/{tmdb_id}/season/{n}", language=tag)
                for e in season.get("episodes") or []:
                    if isinstance(e.get("episode_number"), int) and (
                        name := episode_name(e.get("name"))
                    ):
                        out.episodes[f"{n}:{e['episode_number']}"] = name
        return out

    @staticmethod
    def written_in(lang: str, text: str | None) -> bool:
        """``text`` is written in ``lang``'s script (never, for one in Latin letters)."""
        return lang in SOURCE_LANGUAGES and SOURCE_LANGUAGES[lang].written_in(text)

    async def person_name(self, person_id: int, lang: str) -> str | None:
        """A person's name as written in ``lang`` (from the names TMDB knows them by, one
        in that language's own letters first), or None; none for a language in Latin
        letters (their names there can't be told from the English)."""
        key = (person_id, lang)
        if key not in self._people:
            name = None
            how = SOURCE_LANGUAGES.get(lang)
            if how is not None and how.script is not None:
                try:
                    d = await self._get(f"/person/{person_id}", language=how.tmdb)
                except MetadataError:
                    d = {}
                known = [n for n in d.get("also_known_as") or [] if isinstance(n, str)]
                own = how.own_letters or how.script
                name = next((n for n in known if own.search(n)), None) or next(
                    (n for n in known if how.script.search(n)), None)  # fmt: skip
            self._people[key] = name
        return self._people[key]

    async def _genre_names(self, kind: str, tag: str) -> dict[int, str]:
        key = (kind, tag)
        if key not in self._genres:
            d = await self._get(f"/genre/{kind}/list", language=tag)
            fixes = next((r.genre_fixes for r in SOURCE_LANGUAGES.values() if r.tmdb == tag), {})
            self._genres[key] = {g["id"]: fixes.get(g["name"], g["name"])
                                 for g in d.get("genres") or []
                                 if isinstance(g.get("id"), int) and g.get("name")}  # fmt: skip
        return self._genres[key]


registry.register(TmdbProvider)
