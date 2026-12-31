from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal, get_args

import structlog
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, computed_field

from fetchbox.core.concurrency import etag
from fetchbox.core.db import utcnow
from fetchbox.core.errors import FieldError, ProblemError
from fetchbox.core.errors import problem_responses as pr
from fetchbox.core.pagination import Page, Sort, paginate
from fetchbox.modules.auth.deps import CurrentPrincipal, authenticated, require
from fetchbox.modules.library.naming import safe_component
from fetchbox.modules.media.adding import BACKGROUND, NAME, QUEUED_RESPONSE, queued
from fetchbox.modules.media.covers import image_type, picture_key
from fetchbox.modules.media.keeping import TitleKeepIn
from fetchbox.modules.media.models import (
    HELD_UNTIL,
    HISTORY_TYPES,
    HistoryEvent,
    Title,
    WantedItem,
)
from fetchbox.modules.media.series import SeriesMode
from fetchbox.modules.media.service import (
    BACKGROUND_CHOICE,
    CALENDAR_MAX_DAYS,
    POSTER_CHOICE,
    MediaService,
    WantedFilter,
    _invalid,
    available_from,
    calendar,
    gone_since,
    only_list,
    poster_of,
    release_unknown,
)
from fetchbox.modules.media.state import TitleState, item_state, stage
from fetchbox.modules.releases.rules import default_profile_id
from fetchbox.providers.metadata.musicbrainz import cover_url

Availability = Literal["announced", "in_cinemas", "released"]
router = APIRouter(tags=["media"])
log = structlog.get_logger(__name__)
_read = [Depends(require("media:read"))]
_write = [Depends(require("media:write"))]
IfMatch = Annotated[str | None, Header(description="ETag from a previous read; 412 if stale")]


def _svc(request: Request) -> MediaService:
    svc: MediaService = request.app.state.media
    return svc


class _Versioned(BaseModel):
    version: int = Field(exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def etag(self) -> str:
        return etag(self.version)


class WantedOut(_Versioned):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title_id: str
    episode_id: str | None
    album_id: str | None = None
    version_id: str | None = Field(
        default=None, description="An extra version's item (none: the main version's)"
    )
    state: str
    monitored: bool
    lock: str | None
    cutoff_met: bool
    last_search_at: datetime | None
    next_search_at: datetime | None
    asked_only: bool = Field(
        default=False,
        description="Automatic search leaves it alone (locked, or added while a media server "
        "had it): searched for only when asked",
    )
    held: bool = Field(
        default=False,
        description="Added while a media server (or the library folder) had it: shown as on "
        "the media server while it still has it",
    )


class SeriesStats(BaseModel):
    episodes: int = Field(description="Excluding unmonitored specials")
    monitored: int
    acquired: int
    missing: int = Field(description="Monitored, aired, no file yet")
    asked_only: int = Field(
        default=0, description="Of the missing: searched for only when asked (locked or held)"
    )
    held: int = Field(
        default=0,
        description="Of the missing: held (added while a media server or the library folder "
        "had it)",
    )


class ItemStats(BaseModel):
    items: int
    monitored: int
    acquired: int
    missing: int = Field(description="Wanted, released, no file yet")
    asked_only: int = Field(
        default=0, description="Of the missing: searched for only when asked (locked or held)"
    )
    held: int = Field(
        default=0,
        description="Of the missing: held (added while a media server or the library folder "
        "had it)",
    )


class AlbumStats(BaseModel):
    albums: int
    monitored: int
    acquired: int
    missing: int = Field(description="Monitored, released, no files yet")
    asked_only: int = Field(
        default=0, description="Of the missing: searched for only when asked (locked or held)"
    )
    held: int = Field(
        default=0,
        description="Of the missing: held (added while a media server or the library folder "
        "had it)",
    )


class AboutText(BaseModel):
    text: str
    url: str = Field(description="The Wikipedia article it's from (its text is CC BY-SA)")


def about_out(raw: Any) -> dict[str, AboutText]:
    """Kept summaries (language -> text and article) as the API gives them."""
    out: dict[str, AboutText] = {}
    for lang, v in (raw or {}).items() if isinstance(raw, dict) else []:
        if isinstance(v, dict) and v.get("text") and v.get("url"):
            out[lang] = AboutText(text=v["text"], url=v["url"])
    return out


class TitleOut(_Versioned):
    id: str
    kind: str
    mbid: str | None = Field(default=None, description="Music: the MusicBrainz artist id")
    tmdb_id: int | None
    imdb_id: str | None
    tvdb_id: int | None
    name: str
    sort_name: str
    year: int | None
    status: str | None
    state: TitleState | None = Field(
        default=None,
        description="What of it is here, in the words used everywhere: Have it, Downloading, "
        "Looking for it (or episodes), Still to get, Not out yet, Not monitored",
    )
    profile_id: str
    destination_id: str | None
    monitor_mode: str
    original_name: str | None = None
    original_language: str | None = None
    runtime: int | None = None
    overview: str = ""
    poster_url: str | None = None
    picture_copy: str | None = Field(
        default=None,
        description="The picture chosen for it (Change picture), from Fetchbox's copy (comes "
        "at once): a path on this server; poster_url is the picture's own address",
    )
    background_url: str | None = Field(
        default=None, description="The wide picture chosen for it (Change background): its address"
    )
    background_copy: str | None = Field(
        default=None, description="The same from Fetchbox's copy: a path on this server"
    )
    genres: list[str] = []
    rating: float | None = Field(
        None, description="0-10, its viewers' (none with too few votes; kept on refresh)"
    )
    alt_titles: list[str] = []
    added_at: datetime
    refreshed_at: datetime | None
    wanted: list[WantedOut] = Field(default=[], description="For a movie, its one wanted item")
    minimum_availability: str
    available_from: date | None = Field(
        default=None,
        description="Movies: when automatic search starts (null: now)",
    )
    theatrical_date: date | None = Field(
        default=None, description="In cinemas (else TMDB's release date, when that's all it has)"
    )
    no_release_date: bool = Field(
        default=False,
        description="Movies: no release date of any kind yet (not out; not searched for by itself)",
    )
    gone: str | None = Field(
        default=None,
        description="The day its source (TMDB, MusicBrainz) said it no longer has this title "
        "(removed or merged): only searched for when asked; null normally",
    )
    digital_date: date | None = None
    physical_date: date | None = None
    episodes: SeriesStats | None = Field(
        default=None, description="For a series: counts (see /titles/{id}/episodes for the list)"
    )
    albums: AlbumStats | None = Field(
        default=None, description="For an artist: counts (see /titles/{id}/albums for the list)"
    )
    items: ItemStats | None = Field(
        default=None,
        description="A plugin media kind's title: counts (see /plugins/titles/{id}/items)",
    )
    size_allowance: float | None = Field(
        default=None,
        description="This title's file sizes: this many times the quality's (null: its "
        "type's File sizes in Download rules)",
    )
    any_size: bool = Field(default=False, description="This title takes a file of any size")
    about: dict[str, AboutText] = Field(
        default={},
        description="Music: what Wikipedia says about the artist, by language (en, ja, ...); "
        "empty where it has no article",
    )
    byline: str = Field(default="", description="Who made it: a book's author, a series' "
                        "creators (plugin kinds, API 1.5)")  # fmt: skip
    facts: list[str] = Field(default=[], description='Short facts about it: "Image", "72 issues"')
    refused: dict[str, Any] | None = Field(
        default=None,
        description="Found but not taken: the last search for something missing found "
        "well-seeded releases and took none, for a reason a setting can change (what, "
        "found, reasons by code, best, allowance_needed); null otherwise",
    )


def title_out(
    t: Title,
    wanted: list[WantedItem] | None = None,
    stats: dict[str, int] | None = None,
    album_stats: dict[str, int] | None = None,
    item_stats: dict[str, int] | None = None,
) -> TitleOut:
    meta = t.meta or {}
    return TitleOut(
        id=t.id,
        version=t.version,
        kind=t.kind,
        mbid=t.mbid,
        tmdb_id=t.tmdb_id,
        imdb_id=t.imdb_id,
        tvdb_id=t.tvdb_id,
        name=t.name,
        sort_name=t.sort_name,
        year=t.year,
        status=t.status,
        profile_id=t.profile_id,
        destination_id=t.destination_id,
        monitor_mode=t.monitor_mode,
        minimum_availability=t.minimum_availability,
        available_from=_future(available_from(t)),
        theatrical_date=meta.get("theatrical_date") or meta.get("release_date"),
        no_release_date=release_unknown(t),
        gone=gone_since(t),
        digital_date=meta.get("digital_date"),
        physical_date=meta.get("physical_date"),
        original_name=meta.get("original_name"),
        original_language=meta.get("original_language"),
        runtime=meta.get("runtime"),
        overview=meta.get("overview") or "",
        poster_url=poster_of(meta),
        picture_copy=_copy_of(t.id, meta),
        background_url=meta.get(BACKGROUND_CHOICE) or None,
        background_copy=_copy_of(t.id, meta, background=True),
        genres=meta.get("genres") or [],
        rating=meta.get("rating") if isinstance(meta.get("rating"), int | float) else None,
        alt_titles=meta.get("alt_titles") or [],
        added_at=t.added_at,
        refreshed_at=t.refreshed_at,
        wanted=[WantedOut.model_validate(w) for w in wanted or []] if t.kind == "movie" else [],
        episodes=SeriesStats(**stats) if stats is not None else None,
        albums=AlbumStats(**album_stats) if album_stats is not None else None,
        items=ItemStats(**item_stats) if item_stats is not None else None,
        size_allowance=t.size_allowance,
        any_size=bool(t.any_size),
        refused=t.refused,
        about=about_out(meta.get("about")),
        byline=str(meta.get("byline") or ""),
        facts=[str(f) for f in meta.get("facts") or []],
    )


async def _many(svc: MediaService, titles: list[Title]) -> list[TitleOut]:
    movies = [t.id for t in titles if t.kind == "movie"]
    wanted = await svc.wanted_for(movies)
    stats = await svc.series_stats([t.id for t in titles if t.kind == "series"])
    albums = await svc.album_stats([t.id for t in titles if t.kind == "music"])
    core = ("movie", "series", "music")
    items = await svc.plugin_item_stats([t.id for t in titles if t.kind not in core])
    outs = [
        title_out(t, wanted.get(t.id, []), stats.get(t.id), albums.get(t.id), items.get(t.id))
        for t in titles
    ]
    auto = svc.automatic()
    for o in outs:
        o.state = stage(o, auto)
    return outs


def _future(d: date | None) -> date | None:
    return d if d is not None and d > utcnow().date() else None


async def _one(svc: MediaService, t: Title, response: Response | None = None) -> TitleOut:
    [out] = await _many(svc, [t])
    if response is not None:
        response.headers["ETag"] = out.etag
    return out


# ---- titles -------------------------------------------------------------------------------


class TitlePage(Page[TitleOut]):
    pass


TITLE_SORT = Sort(
    {"sort_name": Title.sort_name, "added_at": Title.added_at, "year": Title.year, "id": Title.id},
    id_col=Title.id,
    default="sort_name",
)


class EpisodeRef(BaseModel):
    season: int = Field(ge=0)
    episode: int = Field(ge=0)


class TitleIn(BaseModel):
    kind: Literal["movie", "series"] = "movie"
    tmdb_id: int = Field(gt=0)
    profile_id: str | None = Field(
        default=None, description="Empty: the default quality in Settings > Download rules"
    )
    monitored: bool = Field(default=True, description="Movies: monitored or not")
    monitor_mode: SeriesMode | None = Field(
        default=None,
        description="Series: all, future, missing, first_season, latest_season or none; "
        "empty: the Download rules' default",
    )
    monitor_episode: EpisodeRef | None = Field(
        default=None,
        description="Series: just this episode is monitored (the show's mode is then none: "
        "nothing added later); e.g. from a Most downloaded card that names one",
    )
    monitor_episodes: list[EpisodeRef] | None = Field(
        default=None,
        max_length=5000,
        description="Series: just these episodes are monitored (chosen in Add's dialog; the "
        "show's mode is then none: nothing added later). With monitor_episode: both",
    )

    def only(self) -> frozenset[tuple[int, int]] | None:
        """The episodes chosen (monitor_episode and monitor_episodes), or None."""
        refs = [*(self.monitor_episodes or []), *([self.monitor_episode] if self.monitor_episode
                                                   else [])]  # fmt: skip
        return frozenset((r.season, r.episode) for r in refs) or None

    minimum_availability: Availability | None = Field(
        default=None,
        description="Movies: start searching once it is announced, in cinemas, or released "
        "(digital or physical); empty: the Download rules' default",
    )
    search: bool | None = Field(
        default=None,
        description="Search for it now; otherwise at the regular missing-search interval. "
        "Empty: the Download rules' default",
    )
    hold: bool = Field(
        default=False,
        description="With search false: never search for it automatically, only when asked "
        "(Add does this for what a media server already has)",
    )
    folder: str | None = Field(
        default=None,
        max_length=4000,
        description="Its own library folder. Empty, or the default folder for its kind: "
        "the one set in Settings (and it follows that). An existing folder is reused; "
        "another path becomes a new library folder",
    )
    title_folder: str | None = Field(
        default=None,
        max_length=255,
        description="Its own folder inside the library folder (an existing one: new files "
        "join it). Empty: the naming decides, when the first file is filed",
    )
    keep: TitleKeepIn | None = Field(
        default=None, description="How long it's kept: for good (empty), until it's watched "
        "(movies and shows), or for some days"
    )  # fmt: skip


class TitlePatch(BaseModel):
    profile_id: str | None = None
    size_allowance: float | None = Field(
        default=None, ge=0.1, le=10,
        description="This title's file sizes: this many times the quality's; null: its "
        "type's (Download rules)",
    )  # fmt: skip
    any_size: bool | None = Field(default=None, description="Take a file of any size")
    monitor_mode: str | None = Field(default=None, min_length=1, max_length=20)
    minimum_availability: Availability | None = None


@router.get("/titles", response_model=TitlePage, dependencies=_read, responses=pr(422))
async def list_titles(
    request: Request,
    kind: Literal["movie", "series", "music"] | None = Query(None, alias="filter[kind]"),
    sort: str | None = Query(None, description=f"One of {', '.join(TITLE_SORT.options)}"),
    limit: int = Query(50, ge=1, le=500),
    cursor: str | None = None,
    q: str | None = Query(
        None,
        max_length=200,
        description="Only titles whose name (or original or other name) has these words, "
        "any case: up to `limit` of them, in one page",
    ),
) -> TitlePage:
    svc = _svc(request)
    async with svc.db.sessionmaker() as s:
        if q and q.strip():
            words = q.casefold().split()
            found: list[Title] = []
            page: str | None = None
            for _ in range(1000):  # (500 at a time, as far as the library goes)
                rows, page = await paginate(s, svc.list_query(kind), TITLE_SORT,
                                            sort_param=sort, limit=500, cursor=page)  # fmt: skip
                found += [t for t in rows if all(w in _names(t) for w in words)]
                if not page or len(found) >= limit:
                    break
            found = found[:limit]
            return TitlePage(items=await _many(svc, found), next_cursor=None)
        rows, nxt = await paginate(
            s, svc.list_query(kind), TITLE_SORT, sort_param=sort, limit=limit, cursor=cursor
        )
    return TitlePage(items=await _many(svc, list(rows)), next_cursor=nxt)


def _names(t: Title) -> str:
    """Every name a title goes by, to search in."""
    meta = t.meta or {}
    others = [meta.get("original_name"), *(meta.get("alt_titles") or [])]
    return " ".join(str(x) for x in (t.name, t.sort_name, *others) if x).casefold()


def own_folder(name: str | None, field: str = "body.title_folder") -> str | None:
    """A title's own folder: one name inside its library folder, or None."""
    name = (name or "").strip()
    if not name:
        return None
    if "/" in name or "\\" in name or name in (".", "..") or safe_component(name) != name:
        raise _invalid(field, "one folder name inside the library folder, like The Bear")
    return name


def _user(p: Any) -> str | None:
    """Whose bell says how a background add went (none for an API key)."""
    return str(p.id) if getattr(p, "type", None) == "user" else None


def _folder(
    request: Request, kind: str, path: str | None, p: Any
) -> Callable[[], Awaitable[str | None]] | None:
    """Resolves the folder asked for, once the add has passed its own checks."""
    if not path or not path.strip():
        return None
    storage = request.app.state.storage

    async def resolve() -> str | None:
        dest: str | None = await storage.folder_for(
            kind, path, field="body.folder", actor=p.actor()
        )
        return dest

    return resolve


@router.post(
    "/titles",
    response_model=TitleOut,
    status_code=201,
    dependencies=_write,
    responses={**pr(404, 409, 422, 502, 503), **QUEUED_RESPONSE},
)
async def add_title(
    body: TitleIn, request: Request, response: Response, p: CurrentPrincipal,
    background: bool = BACKGROUND, name: str | None = NAME,
) -> Any:  # fmt: skip
    """Add a movie or series by TMDB id with a quality profile. A movie gets one wanted
    item; a series one per episode, monitored per `monitor_mode` (specials never)."""
    svc = _svc(request)
    cfg = request.app.state.config.current
    rules = cfg.rules.of(body.kind)  # Settings > Download rules fills in what wasn't given
    profile_id = body.profile_id or await default_profile_id(
        request.app.state.profiles, cfg.rules, body.kind
    )
    if profile_id is None:
        raise ProblemError(422, "Validation Failed", "no quality profile for movies and shows")
    search = rules.search_on_add if body.search is None else body.search
    later = None if search else utcnow() + timedelta(hours=cfg.search.missing_every_hours)
    if body.hold and not search:
        later = HELD_UNTIL  # a media server has it: searched for only when asked
    folder = _folder(request, body.kind, body.folder, p)
    if body.keep is not None:  # (until watched: refused before anything's added)
        await request.app.state.keeping.can_watch(body.keep.mode)
    if background:
        args: dict[str, Any] = {
            "tmdb_id": body.tmdb_id, "profile_id": profile_id,
            "search_after": later.isoformat() if later else None,
            "destination_id": None, "title_folder": own_folder(body.title_folder),
        }  # fmt: skip
        if body.kind == "series":
            args |= {"monitor_mode": body.monitor_mode or rules.series_mode,
                     "only": only_list(body.only())}  # fmt: skip
        else:
            args |= {"monitored": body.monitored,
                     "minimum_availability": body.minimum_availability
                     or rules.minimum_availability}  # fmt: skip
        if body.keep is not None:
            args["keep"] = body.keep.model_dump()
        adds = request.app.state.adds
        await adds.check(body.kind, args)
        args["destination_id"] = await folder() if folder else None
        return queued(await adds.queue(body.kind, args, name=name or f"TMDB {body.tmdb_id}",
                                       actor=p.actor(), user=_user(p)))  # fmt: skip
    if body.kind == "series":
        t = await svc.add_series(
            body.tmdb_id,
            profile_id=profile_id,
            monitor_mode=body.monitor_mode or rules.series_mode,
            only=body.only(),
            actor=p.actor(),
            search_after=later,
            folder=folder,
            title_folder=own_folder(body.title_folder),
        )
    else:
        t = await svc.add_movie(
            body.tmdb_id,
            profile_id=profile_id,
            monitored=body.monitored,
            actor=p.actor(),
            search_after=later,
            minimum_availability=body.minimum_availability or rules.minimum_availability,
            folder=folder,
            title_folder=own_folder(body.title_folder),
        )
    if body.keep is not None and body.keep.mode != "forever":
        await request.app.state.keeping.choose(t.id, body.keep.mode, body.keep.days,
                                               user_id=_user(p), actor=p.actor())  # fmt: skip
    response.headers["Location"] = f"{request.url.path}/{t.id}"
    return await _one(svc, t, response)


class TitleTextOut(BaseModel):
    """A title's words in another language, where its sources have them (each null or
    empty where none: show the title's own)."""

    name: str | None = None
    overview: str | None = None
    tagline: str | None = None
    genres: list[str] = []
    episodes: dict[str, str] = Field(default={}, description='"season:episode" -> its name')
    poster_url: str | None = Field(default=None, description="A poster in that language")


class TitleLocalOut(BaseModel):
    name: str | None = None
    poster_url: str | None = None


_LANG = Query(pattern=r"^[a-z]{2}(-[A-Z]{2})?$", description="A language people read "
              "Fetchbox in other than English (ja)")  # fmt: skip


@router.get("/titles/local", response_model=dict[str, TitleLocalOut], dependencies=_read)
async def titles_local(request: Request, language: str = _LANG) -> dict[str, TitleLocalOut]:
    """The library's titles' names and posters in ``language``, where they have them
    (title id -> both); fetched in the background once someone reads Fetchbox in it."""
    found = await request.app.state.localizer.names(language)
    chosen = await _svc(request).chosen_pictures()  # (a chosen picture is shown in every language)
    return {tid: TitleLocalOut(name=n, poster_url=None if tid in chosen else p)
            for tid, (n, p) in found.items()}  # fmt: skip


@router.get("/titles/{title_id}/text", response_model=TitleTextOut, dependencies=_read)
async def title_text(title_id: str, request: Request, language: str = _LANG) -> TitleTextOut:
    """The title's name, overview, tagline, genres and episode names in ``language``
    (all empty until fetched, or where its sources have none)."""
    row = await request.app.state.localizer.text(title_id, language)
    if row is None:
        return TitleTextOut()
    chosen = bool(((await _svc(request).get_title(title_id)).meta or {}).get(POSTER_CHOICE))
    return TitleTextOut(name=row.name, overview=row.overview, tagline=row.tagline,
                        genres=row.genres or [], episodes=row.episodes or {},
                        poster_url=None if chosen else row.poster_url)  # fmt: skip


class LibraryWork(BaseModel):
    tmdb_id: int
    kind: str
    name: str
    year: int | None = None
    part: str | None = Field(default=None, description="Their character, or their job")


class LibraryPerson(BaseModel):
    name: str
    person_id: int | None = Field(description="Their TMDB id (null without a TMDB key)")
    count: int = Field(description="How many of the library's titles they're in")
    titles: list[str] = Field(description="Those titles (Name (year)), the newest added first")
    missing: list[LibraryWork] | None = Field(
        default=None, description="What of their work the library hasn't (when asked for)"
    )


class LibraryPeopleOut(BaseModel):
    read: int = Field(description="Titles whose credits were read")
    of: int = Field(description="Titles of that kind in the library")
    people: list[LibraryPerson]


CREDIT_JOBS: dict[str, tuple[str, ...]] = {
    "directing": ("director", "creator"),
    "writing": ("writer", "screenplay", "novel", "story", "creator"),
}


@router.get("/titles/people", response_model=LibraryPeopleOut, dependencies=_read)
async def library_people(
    request: Request,
    job: Literal["acting", "directing", "writing", "any"] = "acting",
    kind: Literal["movie", "series", "both"] = "movie",
    top: int = Query(15, ge=1, le=50),
    max_titles: int = Query(200, ge=10, le=500, description="Titles read, newest added first"),
    missing_for_top: int = Query(
        0, ge=0, le=5, description="For the first this many: their work not in the library"
    ),
) -> LibraryPeopleOut:
    """The people who turn up most in the library's movies or shows (their casts and crews,
    as TMDB has them), each with the titles they're in; for the first few, what of their
    work the library hasn't. Credits are kept, so asking again is quick."""
    svc = _svc(request)
    discovery = request.app.state.discovery
    kinds: list[str] = ["movie", "series"] if kind == "both" else [kind]
    rows = await svc.newest_with_tmdb(kinds)
    titles = rows[:max_titles]
    gate = asyncio.Semaphore(6)

    async def credits(t: Title) -> tuple[Title, list[Any]]:
        async with gate:
            try:
                d = await (discovery.movie if t.kind == "movie" else discovery.series)(t.tmdb_id)
                return t, list(d.cast or [])
            except Exception:  # (one that can't be read: left out, the rest still count)
                return t, []

    def fits(c: Any) -> bool:
        j = (c.job or "").lower()
        if job == "acting":
            return not j
        return job == "any" or j in CREDIT_JOBS[job]

    found: dict[Any, LibraryPerson] = {}
    for t, cast in await asyncio.gather(*(credits(t) for t in titles)):
        name = f"{t.name} ({t.year})" if t.year else t.name
        for c in cast:
            if not fits(c):
                continue
            key = c.tmdb_id or c.name.casefold()
            p = found.setdefault(key, LibraryPerson(name=c.name, person_id=c.tmdb_id, count=0,
                                                    titles=[]))  # fmt: skip
            if name not in p.titles:
                p.titles.append(name)
                p.count += 1
    people = sorted(found.values(), key=lambda p: (-p.count, p.name))[:top]
    explore = getattr(request.app.state, "explore", None)
    for p in people[:missing_for_top]:
        if not p.person_id or explore is None:
            continue
        try:
            page = await explore.person(p.person_id)
        except Exception:  # (TMDB not answering: their work not listed, the rest still is)
            continue
        seen: set[int] = set()
        missing: list[LibraryWork] = []
        for r in page.rows:
            if str(r.key).endswith("library"):
                continue
            for i in r.items:
                if i.title_id or i.tmdb_id in seen:
                    continue
                seen.add(i.tmdb_id)
                missing.append(LibraryWork(tmdb_id=i.tmdb_id, kind=i.kind, name=i.name,
                                           year=i.year, part=i.part))  # fmt: skip
        p.missing = missing[:30]
    for p in people:
        p.titles = p.titles[:12]
    return LibraryPeopleOut(read=len(titles), of=len(rows), people=people)


@router.get("/titles/{title_id}", response_model=TitleOut, dependencies=_read, responses=pr(404))
async def get_title(title_id: str, request: Request, response: Response) -> TitleOut:
    svc = _svc(request)
    return await _one(svc, await svc.get_title(title_id), response)


@router.patch(
    "/titles/{title_id}",
    response_model=TitleOut,
    dependencies=_write,
    responses=pr(404, 412, 422),
)
async def update_title(
    title_id: str,
    body: TitlePatch,
    request: Request,
    response: Response,
    p: CurrentPrincipal,
    if_match: IfMatch = None,
) -> TitleOut:
    """Change the quality profile, monitor mode (movies: `all` or `none`) or file sizes."""
    svc = _svc(request)
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, exclude_none=True)
    if "size_allowance" in body.model_fields_set:  # null clears it: its type's again
        changes["size_allowance"] = body.size_allowance
    t = await svc.update_title(title_id, changes, if_match=if_match, actor=p.actor())
    return await _one(svc, t, response)


class PictureOption(BaseModel):
    url: str
    label: str = Field(description="Where it's from: TMDB, Deezer, Wikimedia Commons, or "
                       "the name of the artist's album it's the cover of")  # fmt: skip


class PicturesOut(BaseModel):
    current: str | None = Field(description="The picture shown now")
    automatic: str | None = Field(description="Its sources' picture: shown when none is chosen")
    chosen: bool = Field(description="A picture was chosen for it (Change picture)")
    options: list[PictureOption] = Field(description="Pictures to choose from, best first")


class PictureIn(BaseModel):
    url: str | None = Field(
        default=None, max_length=2000, pattern=r"^https?://\S+$",
        description="An image's address (http or https); null: its sources' picture again",
    )  # fmt: skip


MAX_COVERS = 30  # an artist's album covers offered


async def _picture_options(request: Request, t: Title) -> list[PictureOption]:
    meta = t.meta or {}
    out: list[PictureOption] = []
    if t.kind in ("movie", "series") and t.tmdb_id:
        discovery = request.app.state.discovery
        try:
            d = await (discovery.movie(t.tmdb_id) if t.kind == "movie"
                       else discovery.series(t.tmdb_id))  # fmt: skip
            out += [PictureOption(url=u, label="TMDB") for u in getattr(d, "poster_urls", [])]
        except Exception as exc:  # (no TMDB key, or it's down: what's known still shows)
            log.info("pictures.unavailable", title=t.id, error=str(exc))
    if t.kind == "music":
        photos = meta.get("photos") or {}
        for source, label in (("deezer", "Deezer"), ("commons", "Wikimedia Commons")):
            if photos.get(source):
                out.append(PictureOption(url=photos[source], label=label))
        music = request.app.state.music
        # fanart.tv's photos of them, by their MusicBrainz id (only with the user's own
        # fanart.tv key; its wide pictures left out: the picture is square)
        art = await music.art(t.mbid) if t.mbid else None
        out += [PictureOption(url=u, label="fanart.tv") for u in (art.photos if art else [])]
        albums = [a for a, _w, _t in await music.albums(t.id)]
        order = {"album": 0, "ep": 1, "single": 2}
        # studio albums, EPs, singles, the rest; dated ones (newest first) before undated
        albums.sort(key=lambda a: (order.get(a.kind, 3), a.release_date is None))
        for a in albums[:MAX_COVERS]:
            out.append(PictureOption(url=cover_url(a.mbid, 500), label=a.name))
    for p in meta.get("pictures") or []:  # a plugin kind's (its other covers, its items')
        if isinstance(p, dict) and p.get("url"):
            out.append(PictureOption(url=str(p["url"]), label=str(p.get("label") or "")))
    seen: set[str] = set()
    return [o for o in out if not (o.url in seen or seen.add(o.url))]  # type: ignore[func-returns-value]


@router.get(
    "/titles/{title_id}/pictures", response_model=PicturesOut, dependencies=_read,
    responses=pr(404),
)  # fmt: skip
async def title_pictures(title_id: str, request: Request) -> PicturesOut:
    """The title's picture, and others to choose from instead (its sources' posters; an
    artist's photos and album covers)."""
    t = await _svc(request).get_title(title_id)
    meta = t.meta or {}
    return PicturesOut(current=poster_of(meta), automatic=meta.get("poster_url"),
                       chosen=bool(meta.get(POSTER_CHOICE)),
                       options=await _picture_options(request, t))  # fmt: skip


def _copy_of(title_id: str, meta: dict[str, Any], *, background: bool = False) -> str | None:
    chosen = meta.get(BACKGROUND_CHOICE if background else POSTER_CHOICE)
    if not isinstance(chosen, str) or not chosen:
        return None
    which = "background" if background else "picture"
    return f"/api/v1/titles/{title_id}/{which}?v={picture_key(chosen)}"


async def _wide_options(request: Request, t: Title) -> list[PictureOption]:
    """A title's wide pictures: TMDB's scenes of a film or show, fanart.tv's backgrounds of
    an artist (with the user's own fanart.tv key)."""
    if t.kind in ("movie", "series") and t.tmdb_id:
        discovery = request.app.state.discovery
        try:
            d = await (discovery.movie(t.tmdb_id) if t.kind == "movie"
                       else discovery.series(t.tmdb_id))  # fmt: skip
        except Exception as exc:  # (no TMDB key, or it's down)
            log.info("pictures.unavailable", title=t.id, error=str(exc))
            return []
        return [PictureOption(url=u, label="TMDB") for u in getattr(d, "backdrop_urls", [])]
    if t.kind == "music" and t.mbid:
        art = await request.app.state.music.art(t.mbid)
        return [PictureOption(url=u, label="fanart.tv") for u in (art.backgrounds if art else [])]
    return []


@router.get(
    "/titles/{title_id}/backgrounds", response_model=PicturesOut, dependencies=_read,
    responses=pr(404),
)  # fmt: skip
async def title_backgrounds(title_id: str, request: Request) -> PicturesOut:
    """The wide picture behind the title's page, and others to choose from instead (its
    sources' wide pictures first, then its other pictures)."""
    t = await _svc(request).get_title(title_id)
    meta = t.meta or {}
    wide = await _wide_options(request, t)
    automatic = wide[0].url if wide else None
    chosen = meta.get(BACKGROUND_CHOICE) or None
    options: list[PictureOption] = []
    for o in [*wide, *await _picture_options(request, t)]:
        if all(o.url != x.url for x in options):
            options.append(o)
    return PicturesOut(current=chosen or automatic, automatic=automatic, chosen=bool(chosen),
                       options=options)  # fmt: skip


@router.get(
    "/titles/{title_id}/background",
    dependencies=[Depends(authenticated())],
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}, **pr(404)},
)
async def title_background(title_id: str, request: Request) -> Response:
    """The wide picture chosen for the title (Change background), from Fetchbox's copy.
    404: none chosen, or it can't be fetched."""
    chosen = ((await _svc(request).get_title(title_id)).meta or {}).get(BACKGROUND_CHOICE)
    path = await request.app.state.pictures.get(chosen) if isinstance(chosen, str) else None
    if path is None:
        raise ProblemError(404, "Not Found", "No copy of a chosen picture", slug="not-found")
    body = await asyncio.to_thread(path.read_bytes)
    return Response(body, media_type=image_type(body[:16]) or "image/jpeg",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})  # fmt: skip


@router.put(
    "/titles/{title_id}/background", response_model=TitleOut, dependencies=_write,
    responses=pr(404, 422),
)  # fmt: skip
async def set_title_background(
    title_id: str, body: PictureIn, request: Request, response: Response, p: CurrentPrincipal
) -> TitleOut:
    """Show this wide picture behind the title's page, kept when its details are refreshed;
    ``url`` null: its sources' again."""
    svc = _svc(request)
    t = await svc.set_picture(title_id, body.url, actor=p.actor(), background=True)
    if body.url:
        request.app.state.pictures.warm(body.url)
    return await _one(svc, t, response)


@router.get(
    "/titles/{title_id}/picture",
    dependencies=[Depends(authenticated())],  # (anyone signed in: their posters show too)
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}, **pr(404)},
)
async def title_picture(title_id: str, request: Request) -> Response:
    """The picture chosen for the title (Change picture), from Fetchbox's copy: fetched
    once from its address, then at once (the browser keeps it too: a new choice is a new
    address). 404: none chosen, or it can't be fetched (its own address still may be)."""
    chosen = ((await _svc(request).get_title(title_id)).meta or {}).get(POSTER_CHOICE)
    path = await request.app.state.pictures.get(chosen) if isinstance(chosen, str) else None
    if path is None:
        raise ProblemError(404, "Not Found", "No copy of a chosen picture", slug="not-found")
    body = await asyncio.to_thread(path.read_bytes)
    return Response(body, media_type=image_type(body[:16]) or "image/jpeg",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})  # fmt: skip


@router.put(
    "/titles/{title_id}/picture", response_model=TitleOut, dependencies=_write,
    responses=pr(404, 422),
)  # fmt: skip
async def set_title_picture(
    title_id: str, body: PictureIn, request: Request, response: Response, p: CurrentPrincipal
) -> TitleOut:
    """Show this picture for the title, kept when its details are refreshed; ``url`` null:
    its sources' picture again."""
    svc = _svc(request)
    t = await svc.set_picture(title_id, body.url, actor=p.actor())
    if body.url:
        request.app.state.pictures.warm(body.url)  # (its copy fetched meanwhile)
    return await _one(svc, t, response)


@router.post(
    "/titles/{title_id}/refresh",
    response_model=TitleOut,
    dependencies=_write,
    responses={**pr(404, 409, 502, 503), **QUEUED_RESPONSE},
)
async def refresh_title(
    title_id: str, request: Request, response: Response, p: CurrentPrincipal,
    background: bool = BACKGROUND,
) -> Any:  # fmt: skip
    """Re-read metadata from TMDB now (``background``: as a job, 202)."""
    svc = _svc(request)
    if background:
        t = await svc.get_title(title_id)  # (404 now)
        adds = request.app.state.adds
        job = await adds.queue("refresh", {"title_id": title_id}, name=t.name, actor=p.actor(),
                               user=_user(p))  # fmt: skip
        return queued(job)
    return await _one(svc, await svc.refresh_title(title_id, actor=p.actor()), response)


class EpisodeOut(BaseModel):
    id: str
    state: TitleState | None = Field(
        default=None, description="Have it, Downloading, Looking for it, Not out yet, ..."
    )
    number: int
    absolute_number: int | None
    name: str | None
    air_date: date | None
    wanted: WantedOut
    overview: str | None = Field(default=None, description="What happens in it")
    still_url: str | None = Field(default=None, description="A frame from it")
    runtime: int | None = Field(default=None, description="Minutes, by TMDB (or TVmaze)")


class SeasonOut(BaseModel):
    number: int
    monitored: bool
    episodes: list[EpisodeOut]


class SeasonPatch(BaseModel):
    monitored: bool


@router.get(
    "/titles/{title_id}/episodes",
    response_model=list[SeasonOut],
    dependencies=_read,
    responses=pr(404, 409),
)
async def list_episodes(title_id: str, request: Request) -> list[SeasonOut]:
    """A series' seasons and episodes, each with its wanted item (state, monitored...)."""
    auto = _svc(request).automatic()
    return [
        SeasonOut(
            number=season.number,
            monitored=season.monitored,
            episodes=[
                EpisodeOut(
                    id=ep.id,
                    number=ep.number,
                    absolute_number=ep.absolute_number,
                    name=ep.name,
                    air_date=ep.air_date,
                    wanted=WantedOut.model_validate(w),
                    overview=ep.overview,
                    still_url=ep.still_url,
                    runtime=ep.runtime,
                    state=item_state(w, ep.air_date, auto),
                )
                for ep, w in rows
            ],
        )
        for season, rows in await _svc(request).episodes(title_id)
    ]


@router.patch(
    "/titles/{title_id}/seasons/{number}",
    response_model=TitleOut,
    dependencies=_write,
    responses=pr(404),
)
async def update_season(
    title_id: str, number: int, body: SeasonPatch, request: Request, p: CurrentPrincipal
) -> TitleOut:
    """Monitor or unmonitor a whole season (specials included: season 0)."""
    svc = _svc(request)
    await svc.set_season_monitored(title_id, number, body.monitored, actor=p.actor())
    return await _one(svc, await svc.get_title(title_id))


class UnwantIn(BaseModel):
    wanted_ids: list[str] = Field(min_length=1, max_length=5000,
                                  description="Episodes' wanted items")  # fmt: skip
    delete_files: bool = Field(
        default=False,
        description="Their files too (each to its library folder's recycle folder; at once "
        "where it has none): their downloads under way stopped, no longer counted as here. "
        "A file another episode shares stays",
    )


@router.post(
    "/titles/{title_id}/unwant", status_code=204, dependencies=_write, responses=pr(404, 409)
)
async def unwant_episodes(
    title_id: str, body: UnwantIn, request: Request, p: CurrentPrincipal
) -> Response:
    """Episodes unticked on a show's page: no longer monitored (their other versions with
    them), their files kept, or deleted with ``delete_files``."""
    svc = _svc(request)
    items = await svc.unwant_items(title_id, body.wanted_ids, actor=p.actor())
    if body.delete_files:
        await request.app.state.downloads.stop_for_items(items, actor=p.actor())
        library = request.app.state.library
        mine, forgotten = set(items), set()
        for f, its in await library.files(title_id):
            if its and set(its) <= mine:
                await library.delete_file(f.id, delete_from_disk=True, actor=p.actor())
                forgotten.update(its)
        await svc.forget_items(sorted(forgotten))
    return Response(status_code=204)


@router.delete(
    "/titles/{title_id}", status_code=204, dependencies=_write, responses=pr(404, 409, 412)
)
async def delete_title(
    title_id: str,
    request: Request,
    p: CurrentPrincipal,
    if_match: IfMatch = None,
    delete_files: bool = Query(
        False,
        description="Its files too: each to its library folder's recycle folder (deleted for "
        "good after the days set there; at once where it has none), media servers told. A "
        "file another title's items share stays. Not given: files on disk are kept",
    ),
) -> Response:
    """Remove the title and its wanted items. Files on disk are kept, unless
    ``delete_files``. A file that can't be deleted: 409, and the title stays."""
    await request.app.state.removes.remove(
        title_id, delete_files=delete_files, actor=p.actor(), if_match=if_match
    )
    return Response(status_code=204)


class RemoveIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000, description="The titles' ids")
    delete_files: bool = Field(
        False,
        description="Their files too (each to its library folder's recycle folder); "
        "a file another title shares stays",
    )


class RemoveQueuedOut(BaseModel):
    job_id: str = Field(description="The job removing them (GET /jobs/{id}: progress, and "
                        "its result: removed, and those that couldn't be, with why)")  # fmt: skip


@router.post(
    "/titles/remove", status_code=202, response_model=RemoveQueuedOut, dependencies=_write,
    responses=pr(404, 422),
)  # fmt: skip
async def remove_titles(body: RemoveIn, request: Request, p: CurrentPrincipal) -> RemoveQueuedOut:
    """Remove several titles at once (the Library's Select), in the background. Every id
    must be a title (404 otherwise, nothing queued)."""
    svc = _svc(request)
    ids = list(dict.fromkeys(body.ids))
    for title_id in ids:
        await svc.get_title(title_id)  # (404 now, not halfway)
    job_id = await request.app.state.removes.queue(
        ids, delete_files=body.delete_files, actor=p.actor()
    )
    return RemoveQueuedOut(job_id=job_id)


# ---- wanted -------------------------------------------------------------------------------


class WantedRow(WantedOut):
    title_name: str
    title_year: int | None
    title_kind: str
    season_number: int | None = None
    episode_number: int | None = None
    episode_name: str | None = None
    air_date: date | None = None


class WantedPage(Page[WantedRow]):
    pass


WANTED_SORT = Sort(
    {"id": WantedItem.id, "created_at": WantedItem.created_at},
    id_col=WantedItem.id,
    default="-id",
)


_STATE_HELP = "`missing`: not yet acquired; `cutoff_unmet`: acquired below the cutoff"


class WantedPatch(BaseModel):
    monitored: bool


@router.get("/wanted", response_model=WantedPage, dependencies=_read, responses=pr(422))
async def list_wanted(
    request: Request,
    state: Annotated[WantedFilter | None, Query(description=_STATE_HELP)] = None,
    monitored: bool | None = None,
    sort: str | None = Query(None, description=f"One of {', '.join(WANTED_SORT.options)}"),
    limit: int = Query(50, ge=1, le=500),
    cursor: str | None = None,
) -> WantedPage:
    svc = _svc(request)
    async with svc.db.sessionmaker() as s:
        rows, nxt = await paginate(
            s,
            svc.wanted_query(state, monitored),
            WANTED_SORT,
            sort_param=sort,
            limit=limit,
            cursor=cursor,
        )
    titles = await svc.titles_by_id({w.title_id for w in rows})
    eps = await svc.episode_info({w.episode_id for w in rows if w.episode_id})
    items = []
    for w in rows:
        season, ep = eps.get(w.episode_id or "", (None, None))
        items.append(
            WantedRow(
                **WantedOut.model_validate(w).model_dump(),
                version=w.version,
                title_name=titles[w.title_id].name,
                title_year=titles[w.title_id].year,
                title_kind=titles[w.title_id].kind,
                season_number=season,
                episode_number=ep.number if ep else None,
                episode_name=ep.name if ep else None,
                air_date=ep.air_date if ep else None,
            )
        )
    return WantedPage(items=items, next_cursor=nxt)


@router.patch(
    "/wanted/{wanted_id}",
    response_model=WantedOut,
    dependencies=_write,
    responses=pr(404, 412, 422),
)
async def update_wanted(
    wanted_id: str,
    body: WantedPatch,
    request: Request,
    response: Response,
    p: CurrentPrincipal,
    if_match: IfMatch = None,
) -> WantedOut:
    """Monitor or unmonitor one wanted item."""
    row = await _svc(request).update_wanted(
        wanted_id, monitored=body.monitored, if_match=if_match, actor=p.actor()
    )
    out = WantedOut.model_validate(row)
    response.headers["ETag"] = out.etag
    return out


# ---- history ------------------------------------------------------------------------------


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: str
    title_id: str | None
    wanted_item_id: str | None
    data: dict[str, Any]
    created_at: datetime


class HistoryPage(Page[HistoryOut]):
    pass


HISTORY_SORT = Sort({"id": HistoryEvent.id}, id_col=HistoryEvent.id, default="-id")
HistoryType = Literal["grabbed", "imported", "failed", "deleted", "upgraded", "unlocked"]
assert set(get_args(HistoryType)) == set(HISTORY_TYPES)


async def _history_page(
    svc: MediaService,
    *,
    title_id: str | None,
    wanted_item_id: str | None,
    type_: str | None,
    limit: int,
    cursor: str | None,
) -> HistoryPage:
    q = svc.history_query(title_id=title_id, wanted_item_id=wanted_item_id, type_=type_)
    async with svc.db.sessionmaker() as s:
        rows, nxt = await paginate(s, q, HISTORY_SORT, sort_param=None, limit=limit, cursor=cursor)
    return HistoryPage(items=[HistoryOut.model_validate(r) for r in rows], next_cursor=nxt)


@router.get("/history", response_model=HistoryPage, dependencies=_read, responses=pr(422))
async def list_history(
    request: Request,
    type: HistoryType | None = None,
    title_id: str | None = None,
    wanted_item_id: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    cursor: str | None = None,
) -> HistoryPage:
    """Newest first. History outlives the titles it describes."""
    return await _history_page(_svc(request), title_id=title_id, wanted_item_id=wanted_item_id,
                               type_=type, limit=limit, cursor=cursor)  # fmt: skip


@router.get(
    "/titles/{title_id}/history",
    response_model=HistoryPage,
    dependencies=_read,
    responses=pr(404, 422),
)
async def title_history(
    title_id: str,
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    cursor: str | None = None,
) -> HistoryPage:
    svc = _svc(request)
    await svc.get_title(title_id)  # 404 for an unknown title
    return await _history_page(svc, title_id=title_id, wanted_item_id=None, type_=None,
                               limit=limit, cursor=cursor)  # fmt: skip


Day = date  # (inside CalendarEntry, "date" is a field)


class CalendarEntry(BaseModel):
    date: date
    kind: Literal["episode", "movie", "album", "item"]  # item: a plugin media kind's
    title_id: str
    name: str
    poster_url: str | None
    season: int | None
    episode: int | None
    episode_name: str | None
    release: Literal["cinema", "digital", "disc"] | None = Field(
        description="Movies: which release this date is"
    )
    state: str
    monitored: bool
    asked_only: bool = Field(
        default=False, description="Searched for only when asked (locked, or held)"
    )
    held: bool = Field(default=False, description="Added while a media server had it")
    gone: bool = Field(default=False, description="Its source no longer has its title")
    tmdb_id: int | None = Field(default=None, description="Its title's TMDB id")
    album: str | None = Field(default=None, description="Music: the album (name is the artist)")
    media_kind: str | None = Field(
        default=None, description="An item's media kind (a plugin's, such as comics)"
    )
    available_from: Day | None = Field(
        default=None,
        description="Movies: when it counts as out (by its minimum availability); null: now",
    )


@router.get("/calendar", response_model=list[CalendarEntry], dependencies=_read, responses=pr(422))
async def get_calendar(
    request: Request,
    start: Annotated[date, Query(description="First day (inclusive)")],
    end: Annotated[date, Query(description="Last day (inclusive)")],
) -> list[CalendarEntry]:
    """Episodes airing, movie release dates and wanted albums' release dates between two
    days (at most 100 days)."""
    if end < start or (end - start).days > CALENDAR_MAX_DAYS:
        raise ProblemError(
            422,
            "Validation Failed",
            slug="validation",
            errors=[FieldError(field="query.end", message="end must be 0-100 days after start")],
        )
    return [CalendarEntry(**e) for e in await calendar(_svc(request).db, start, end)]
