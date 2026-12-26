"""Metadata providers: look up movies and series (TMDB by default)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, model_validator

from fetchbox.core.providers import Provider, ProviderCategory
from fetchbox.core.reading import READING

MediaKind = Literal["movie", "series"]
ExternalSource = Literal["imdb", "tvdb"]


class MetadataError(Exception):
    """A lookup failed. ``kind`` tells callers how to report it."""

    def __init__(
        self, kind: Literal["auth", "not_found", "rate_limited", "unavailable"], message: str
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


MIN_VOTES = 50  # fewer votes than this: no rating shown (a "10.0" from three people says little)


def score(average: Any, votes: Any = None) -> float | None:
    """A 0-10 rating to show, to one decimal: None when there's none, or too few votes."""
    if not isinstance(average, int | float) or not average:
        return None
    if isinstance(votes, int) and votes < MIN_VOTES:
        return None
    return round(float(average), 1)


class TitleSummary(BaseModel):
    kind: MediaKind
    tmdb_id: int
    name: str
    original_name: str | None = None
    original_language: str | None = None  # ISO 639-1
    year: int | None = None
    # its full release (a movie's) or first-episode (a show's) date, where the source knows
    # the day: shown in Add's lists
    released: date | None = None
    overview: str = ""
    poster_url: str | None = None
    rating: float | None = None  # 0-10 (TMDB's users; TVmaze, Trakt): none under MIN_VOTES
    votes: int | None = None  # how many rated it, when the source says
    animation: bool | None = None  # TMDB's genre says so (None: not known)


def summary_of(detail: BaseModel) -> TitleSummary:
    """A movie's or show's details as a search result would give it (its genres say
    whether it's animation)."""
    out = TitleSummary.model_validate(detail.model_dump(include=set(TitleSummary.model_fields)))
    genres = getattr(detail, "genres", None)
    if isinstance(genres, list) and out.animation is None:
        out.animation = "Animation" in genres
    return out


class CastMember(BaseModel):
    name: str
    character: str | None = None
    photo_url: str | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None  # nm…: their IMDb page
    # crew, after the cast: "director", "creator" (a show's), "writer", "composer",
    # "cinematography", "editor"; one who also acts keeps their place in the cast
    job: str | None = None


class PersonHit(BaseModel):
    """Someone found by name (Add's search: actors, directors, writers): who, and the
    titles they're best known for."""

    tmdb_id: int
    name: str
    photo_url: str | None = None
    known_for: str | None = None  # TMDB's department: Acting, Directing, Writing…
    known_titles: list[str] = []
    popularity: float = 0.0  # TMDB's: well known about 1 and up


class PersonCredit(BaseModel):
    """A title someone worked on, and what they did: acted ("character": their part),
    directed, created it (a show), wrote it, scored it, filmed it or edited it."""

    summary: TitleSummary
    backdrop_url: str | None = None
    genre_ids: list[int] = []
    role: Literal["acting", "directing", "creator", "writing", "music", "cinematography", "editing"]
    character: str | None = None
    popularity: float = 0.0
    episodes: int | None = None  # a show's: in how many of its episodes


class PersonDetail(BaseModel):
    """Someone from a title's cast or crew: who they are, and what they've worked on."""

    tmdb_id: int
    name: str
    photo_url: str | None = None
    biography: str = ""
    birthday: date | None = None
    deathday: date | None = None
    place_of_birth: str | None = None
    known_for: str | None = None  # TMDB's department: Acting, Directing, Writing…
    imdb_id: str | None = None
    wikidata_id: str | None = None  # their Wikidata item ("Q76364"): the same person in Music
    credits: list[PersonCredit] = []


class Credit(BaseModel):
    """Where a title's information came from (as the source's licence asks)."""

    name: str  # "TVmaze", "Wikipedia"
    url: str
    what: str = ""  # "summary, CC BY-SA"


class Video(BaseModel):
    """A trailer, teaser or other video (YouTube), as its title page plays it."""

    url: str
    name: str | None = None  # "Official Trailer 2" (its caption)
    type: str = "Trailer"  # TMDB's kind: Trailer, Teaser, Featurette, Behind the Scenes…
    official: bool = True


class Extras(BaseModel):
    """What a title page shows beyond the basics (all optional)."""

    tagline: str | None = None
    rating: float | None = None  # 0-10, TMDB's users
    certification: str | None = None  # e.g. PG-13, TV-MA (US)
    cast: list[CastMember] = []
    trailer_url: str | None = None  # YouTube: the first of ``trailers``
    # every trailer, then the teasers, in the language read (else English); a show's: its
    # own (none a season has), else its newest season's
    trailers: list[Video] = []
    credits: list[Credit] = []  # key-free sources; TMDB's own credit is the TMDB link

    @model_validator(mode="after")
    def _one_trailer_is_a_list(self) -> Extras:
        """A source with one trailer and no list (Wikidata's): that one is the list."""
        if self.trailer_url and not self.trailers:
            self.trailers = [Video(url=self.trailer_url)]
        return self


class MovieDetail(TitleSummary, Extras):
    kind: MediaKind = "movie"
    imdb_id: str | None = None
    runtime: int | None = None  # minutes
    status: str | None = None  # Rumored, Planned, In Production, Post Production, Released
    release_date: date | None = None
    # Earliest per kind across countries (TMDB release types 3, 4 and 5).
    theatrical_date: date | None = None
    digital_date: date | None = None
    physical_date: date | None = None
    genres: list[str] = []
    alt_titles: list[str] = []
    # its title in other languages (TMDB's translations): what a release there is called
    translated_titles: list[str] = []
    # Wide scene images (TMDB backdrops), best first; empty when there are none
    backdrop_urls: list[str] = []
    # Other posters to choose from (TMDB's), best first; empty when there are none
    poster_urls: list[str] = []


class EpisodeDetail(BaseModel):
    season: int
    number: int
    name: str | None = None
    air_date: date | None = None
    runtime: int | None = None
    still_url: str | None = None  # a frame from the episode
    overview: str = ""  # what happens in it


class SeasonDetail(BaseModel):
    number: int
    name: str | None = None
    air_date: date | None = None
    episode_count: int = 0
    episodes: list[EpisodeDetail] = []
    trailers: list[Video] = []  # the season's own (its row's play button)
    poster_url: str | None = None


class SeriesDetail(TitleSummary, Extras):
    kind: MediaKind = "series"
    imdb_id: str | None = None
    tvdb_id: int | None = None
    status: str | None = None  # Returning Series, Ended, Canceled, In Production, Planned
    ended: bool = False
    runtime: int | None = None  # typical episode runtime, minutes
    genres: list[str] = []
    alt_titles: list[str] = []
    # its title in other languages (TMDB's translations): what a release there is called
    translated_titles: list[str] = []
    backdrop_urls: list[str] = []
    poster_urls: list[str] = []
    seasons: list[SeasonDetail] = []


# the languages people read Fetchbox in (other than English), and how sources name them
SOURCE_LANGUAGES = READING
# an episode name that's only its number ("Episode 3", "第3話"): no name
_NUMBERED = re.compile(r"^\s*(episode|エピソード|第)?\s*\d+\s*(話)?\s*$", re.I)


def episode_name(name: str | None) -> str | None:
    """An episode's name, None when it's just its number."""
    name = (name or "").strip()
    return None if not name or _NUMBERED.match(name) else name


class LocalText(BaseModel):
    """A title's words in another language, for showing (never for searching or naming):
    what a source has, each empty where it has none (the title's own shows instead)."""

    name: str | None = None
    overview: str | None = None
    tagline: str | None = None
    genres: list[str] = []
    episodes: dict[str, str] = {}  # "season:episode" -> its name
    poster_url: str | None = None  # a poster in that language (its words on it)

    def fill(self, other: LocalText) -> LocalText:
        """This, with what's missing taken from ``other``."""
        return LocalText(
            name=self.name or other.name,
            overview=self.overview or other.overview,
            tagline=self.tagline or other.tagline,
            genres=self.genres or other.genres,
            episodes={**other.episodes, **self.episodes},
            poster_url=self.poster_url or other.poster_url,
        )


class MetadataProvider(Provider):
    category: ClassVar[ProviderCategory] = "metadata"

    async def search(
        self, query: str, kind: MediaKind, year: int | None = None
    ) -> list[TitleSummary]:
        raise NotImplementedError

    async def get_movie(self, ext_id: str) -> MovieDetail:
        raise NotImplementedError

    async def get_series(self, ext_id: str) -> SeriesDetail:
        raise NotImplementedError

    async def get_changes(self, kind: MediaKind, since: datetime) -> list[str]:
        raise NotImplementedError

    async def find_by_external_id(self, source: ExternalSource, value: str) -> TitleSummary | None:
        raise NotImplementedError

    async def aclose(self) -> None:
        """Release connections. Safe to call more than once."""
