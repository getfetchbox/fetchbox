"""Titles and wanted items. Phase 1 adds movies; series arrive with the TV pipeline."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import Select, delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from fetchbox.core.concurrency import PreconditionFailed, check_if_match
from fetchbox.core.db import Database, utcnow
from fetchbox.core.errors import ConflictError, FieldError, NotFoundError, ProblemError
from fetchbox.core.events import Actor, EventBus, Subject
from fetchbox.core.jobs import JobContext, JobRunner
from fetchbox.core.schedules import ScheduleDef, Scheduler
from fetchbox.modules.discovery.service import DiscoveryService
from fetchbox.modules.media.availability import AVAILABILITY, out_on
from fetchbox.modules.media.models import (
    Episode,
    HistoryEvent,
    Season,
    Title,
    TitleVersion,
    WantedItem,
    is_held,
    main_version,
)
from fetchbox.modules.media.series import (
    SERIES_MODES,
    Ep,
    SeriesMode,
    latest_season,
    seasons_monitored,
)
from fetchbox.modules.media.series import for_new as monitor_new
from fetchbox.modules.media.series import initial as monitor_initial
from fetchbox.modules.profiles.service import ProfilesService
from fetchbox.providers.metadata import MovieDetail, SeriesDetail

MOVIE_MONITOR_MODES = ("all", "none")
REFRESH_JOB = "media.refresh_metadata"
STALE_AFTER = timedelta(days=7)
REFRESH_BATCH = 200
SYSTEM = Actor(type="system", id="metadata-refresh", name="metadata refresh")
WantedFilter = Literal["missing", "cutoff_unmet"]
EpisodeRow = tuple[Episode, WantedItem]
_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.I)


def sort_name(name: str) -> str:
    """ "The Matrix" sorts as "matrix"."""
    return _ARTICLE.sub("", name.strip()).casefold()


def _movie_meta(m: MovieDetail) -> dict[str, Any]:
    return {
        "original_name": m.original_name,
        "original_language": m.original_language,
        "runtime": m.runtime,
        "overview": m.overview,
        "poster_url": m.poster_url,
        "genres": m.genres,
        "rating": m.rating,  # 0-10, none with too few votes (Library cards show it)
        "alt_titles": m.alt_titles,
        "release_date": m.release_date.isoformat() if m.release_date else None,
        "theatrical_date": m.theatrical_date.isoformat() if m.theatrical_date else None,
        "digital_date": m.digital_date.isoformat() if m.digital_date else None,
        "physical_date": m.physical_date.isoformat() if m.physical_date else None,
    }


RELEASE_FALLBACK = timedelta(days=90)  # no digital/physical date: cinema date + 90 days


def available_from(title: Title) -> date | None:
    """The first day a movie is worth searching for, by its minimum availability; None
    when it can be searched already (or nothing is known about its dates)."""
    if title.kind != "movie":
        return None
    meta = title.meta or {}

    def day(key: str) -> date | None:
        v = meta.get(key)
        return date.fromisoformat(v) if v else None

    cinema = day("theatrical_date") or day("release_date")
    mode = title.minimum_availability
    home = [d for d in (day("digital_date"), day("physical_date")) if d]
    known = out_on(mode, cinema=cinema, digital=day("digital_date"), physical=day("physical_date"))
    if known is not None:
        return None if known == date.min else known
    if mode == "in_cinemas":
        # no cinema date: out once it's on digital or disc, if either is known (no date at
        # all: release_unknown, never searched by itself)
        return _future_day(min(home)) if home else None
    # (no digital or disc date: searched for from 90 days after cinemas. Only automatic
    # search goes by this; what's shown says no digital or disc is out yet)
    return cinema + RELEASE_FALLBACK if cinema else None


def _future_day(d: date) -> date | None:
    return d if d > utcnow().date() else None


def release_unknown(title: Title) -> bool:
    """A movie with no release date of any kind (cinema, digital, disc) that isn't marked
    released: not out, whatever its start-searching setting (but "as soon as announced").
    Never searched for by itself; TMDB's date is picked up at the next refresh."""
    if title.kind != "movie" or title.minimum_availability == "announced":
        return False
    meta = title.meta or {}
    dated = any(meta.get(k) for k in ("theatrical_date", "release_date", "digital_date",
                                      "physical_date"))  # fmt: skip
    return not dated and title.status != "Released"


GONE = "gone"  # meta: the day its source (TMDB, MusicBrainz) said it no longer has it


def gone_since(title: Title) -> str | None:
    """The day TMDB (or MusicBrainz) said it no longer has this title, or None."""
    v = (title.meta or {}).get(GONE)
    return str(v) if v else None


def _series_meta(d: SeriesDetail) -> dict[str, Any]:
    return {
        "original_name": d.original_name,
        "original_language": d.original_language,
        "runtime": d.runtime,
        "overview": d.overview,
        "poster_url": d.poster_url,
        "genres": d.genres,
        "rating": d.rating,  # 0-10, none with too few votes (Library cards show it)
        "alt_titles": d.alt_titles,
        "ended": d.ended,
    }


def _apply_series(t: Title, d: SeriesDetail) -> None:
    t.name = d.name
    t.sort_name = sort_name(d.name)
    t.year = d.year
    t.status = d.status
    t.imdb_id = d.imdb_id
    t.tvdb_id = d.tvdb_id
    t.meta = _keep_poster(t.meta, _series_meta(d))


def _apply_movie(t: Title, m: MovieDetail) -> None:
    t.name = m.name
    t.sort_name = sort_name(m.name)
    t.year = m.year
    t.status = m.status
    t.imdb_id = m.imdb_id
    t.meta = _keep_poster(t.meta, _movie_meta(m))


# "Just these episodes" of a show: (season, episode) pairs
Only = frozenset[tuple[int, int]]


def only_of(v: Any) -> Only | None:
    """Episodes chosen, as given or kept in a job: (s, e) pairs, or one pair alone (how an
    add queued before choosing several said its one); none or empty: None."""
    if not v:
        return None
    if isinstance(v, list | tuple) and len(v) == 2 and all(isinstance(x, int) for x in v):
        return frozenset({(int(v[0]), int(v[1]))})
    return frozenset((int(a), int(b)) for a, b in v) or None


def only_list(only: Only | None) -> list[list[int]] | None:
    """As a job keeps it (JSON), in order."""
    return [[a, b] for a, b in sorted(only)] if only else None


def _check_only(detail: SeriesDetail, only: Only | None) -> None:
    """ "Just these episodes": refused when the show has no such episode."""
    if not only:
        return
    have = {(e.season, e.number) for x in detail.seasons for e in x.episodes}
    if missing := sorted(only - have):
        s, e = missing[0]
        raise _invalid("body.monitor_episodes", f"{detail.name} has no S{s:02d}E{e:02d}")


EPISODES_JOB = "series.episodes"  # a show's episodes, after its page has opened
EPISODES_ATTEMPTS = 12  # (TMDB busy: asked again, longer between, for hours)


def _keep_poster(old: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    """A source with no poster (Wikidata often has none) never takes one away: the one
    from before (TMDB's, say) stays. The picture chosen for it stays too."""
    if not new.get("poster_url") and (old or {}).get("poster_url"):
        new["poster_url"] = (old or {})["poster_url"]
    for chosen in (POSTER_CHOICE, BACKGROUND_CHOICE):
        if (old or {}).get(chosen):
            new[chosen] = (old or {})[chosen]
    return new


# the picture chosen for a title (Change picture), shown instead of its sources' poster
POSTER_CHOICE = "poster_choice"
# the wide picture chosen for it (Change background), behind its page's header
BACKGROUND_CHOICE = "background_choice"


def poster_of(meta: dict[str, Any] | None) -> str | None:
    """The title's picture: the one chosen for it, else its sources' (or none)."""
    m = meta or {}
    return m.get(POSTER_CHOICE) or m.get("poster_url")


def _invalid(field: str, message: str) -> ProblemError:
    return ProblemError(
        422,
        "Validation Failed",
        slug="validation",
        errors=[FieldError(field=field, message=message)],
    )


def _asked_only(lock: str | None, next_search_at: datetime | None) -> int:
    """1 when automatic search leaves it alone (locked, or held), else 0."""
    return int(lock is not None or is_held(next_search_at))


class MediaService:
    def __init__(
        self,
        db: Database,
        bus: EventBus,
        discovery: DiscoveryService,
        profiles: ProfilesService,
    ) -> None:
        self.db = db
        self.bus = bus
        self.discovery = discovery
        self.profiles = profiles
        # Search automatically is on (what's missing is looked for): set by the app, for the
        # states titles, episodes and albums are said in
        self.automatic: Callable[[], bool] = lambda: True

    def register_jobs(self, jobs: JobRunner, scheduler: Scheduler) -> None:
        self._jobs = jobs

        @jobs.handler(EPISODES_JOB, queue="net", max_attempts=EPISODES_ATTEMPTS)
        async def episodes(ctx: JobContext) -> dict[str, Any]:
            p = ctx.payload
            later = p.get("search_after")
            n = await self.fill_episodes(
                p["title_id"], p["monitor_mode"], only_of(p.get("only")),
                datetime.fromisoformat(later) if later else None,
            )  # fmt: skip
            return {"episodes": n}

        @jobs.handler(REFRESH_JOB, queue="net", max_attempts=1)
        async def run(ctx: JobContext) -> dict[str, Any]:
            payload = ctx.payload or {}
            if payload.get("all"):  # the source changed: the titles there were, now
                return await self.refresh_everything(payload.get("ids"))
            return await self.refresh_stale()

        # A TMDB key added or removed: every title read again from its new source (its
        # poster, dates, …), not only at its next refresh in up to 7 days
        self._had_key = self.discovery.tmdb_key

        async def changed(_cfg: Any) -> None:
            has = self.discovery.tmdb_key
            if has != self._had_key:
                self._had_key = has
                # the titles there are now (one added later is read with the new source
                # anyway); none: nothing to do
                ids = await self._refreshable_ids()
                if ids:
                    await jobs.enqueue(REFRESH_JOB, {"all": True, "ids": ids},
                                       dedupe_key="refresh-all")  # fmt: skip

        self.discovery.config.on_change(changed)

        scheduler.define(
            ScheduleDef(
                "refresh_metadata",
                REFRESH_JOB,
                timedelta(hours=12),
                description="Re-read metadata from TMDB for titles not refreshed in 7 days",
            )
        )

    # ---- titles -----------------------------------------------------------------------------

    async def _check_profile(self, profile_id: str, kind: str = "movie") -> str:
        """The profile id a title of ``kind`` gets for ``profile_id``: its type's own (a
        movie profile given for a show: the show's copy of the same name)."""
        try:
            p = await self.profiles.for_kind(profile_id, kind)
        except NotFoundError:
            raise _invalid("body.profile_id", f"no quality profile {profile_id!r}") from None
        except ValueError as exc:
            raise _invalid("body.profile_id", str(exc)) from None
        return p.id

    async def newest_with_tmdb(self, kinds: list[str]) -> list[Title]:
        """The library's titles of these kinds that TMDB knows (a TMDB id), newest added
        first."""
        async with self.db.sessionmaker() as s:
            q = (select(Title).where(Title.kind.in_(kinds), Title.tmdb_id.is_not(None))
                 .order_by(Title.added_at.desc()))  # fmt: skip
            return list((await s.execute(q)).scalars())

    async def ids_by_tmdb(self, kind: str, tmdb_ids: list[int]) -> dict[int, str]:
        """The library's titles of these TMDB ids (and kind): TMDB id -> title id."""
        if not tmdb_ids:
            return {}
        async with self.db.sessionmaker() as s:
            rows = await s.execute(
                select(Title.tmdb_id, Title.id).where(
                    Title.kind == kind, Title.tmdb_id.in_(set(tmdb_ids))
                )
            )
            return {int(t): str(i) for t, i in rows if t is not None}

    async def _existing(self, s: AsyncSession, kind: str, tmdb_id: int) -> Title | None:
        q = select(Title).where(Title.kind == kind, Title.tmdb_id == tmdb_id)
        return (await s.execute(q)).scalar_one_or_none()

    async def add_movie(
        self,
        tmdb_id: int,
        *,
        profile_id: str,
        monitored: bool,
        actor: Actor,
        search_after: datetime | None = None,
        minimum_availability: str = "released",
        folder: Callable[[], Awaitable[str | None]] | None = None,
        title_folder: str | None = None,
    ) -> Title:
        """``search_after`` None means search now (automatic search picks it up), once
        the movie is available per ``minimum_availability``."""
        if minimum_availability not in AVAILABILITY:
            raise _invalid("body.minimum_availability", f"one of {', '.join(AVAILABILITY)}")
        profile_id = await self._check_profile(profile_id, "movie")
        async with self.db.sessionmaker() as s:
            if (dup := await self._existing(s, "movie", tmdb_id)) is not None:
                raise ConflictError(f"{dup.name} ({dup.year}) is already in the library: {dup.id}")
        detail = await self.discovery.movie(tmdb_id)
        destination_id = await folder() if folder else None  # its own library folder
        title = Title(
            kind="movie",
            tmdb_id=tmdb_id,
            profile_id=profile_id,
            destination_id=destination_id,
            folder=title_folder,
            monitor_mode="all" if monitored else "none",
            minimum_availability=minimum_availability,
            refreshed_at=utcnow(),
        )
        _apply_movie(title, detail)
        async with self.db.sessionmaker() as s:
            s.add(title)
            await s.flush()
            s.add(WantedItem(title_id=title.id, monitored=monitored, next_search_at=search_after))
            try:
                await s.commit()
            except IntegrityError:  # lost a race with a concurrent add
                await s.rollback()
                raise ConflictError(f"{detail.name} is already in the library") from None
        await self._emit("title.added", title, actor)
        return title

    async def add_series(
        self,
        tmdb_id: int,
        *,
        profile_id: str,
        monitor_mode: SeriesMode,
        actor: Actor,
        search_after: datetime | None = None,
        folder: Callable[[], Awaitable[str | None]] | None = None,
        title_folder: str | None = None,
        only: Only | None = None,
        episodes_later: bool = False,
    ) -> Title:
        """A series with every season and episode TMDB lists; one wanted item per episode,
        monitored per ``monitor_mode``. ``only`` ((season, episode) pairs): just those are
        monitored, and the show's mode is none (nothing added later). ``episodes_later``:
        the show now (one request: its page opens), its seasons and episodes by a job."""
        if monitor_mode not in SERIES_MODES:
            raise _invalid("body.monitor_mode", f"one of {', '.join(SERIES_MODES)}")
        profile_id = await self._check_profile(profile_id, "series")
        async with self.db.sessionmaker() as s:
            if (dup := await self._existing(s, "series", tmdb_id)) is not None:
                raise ConflictError(f"{dup.name} ({dup.year}) is already in the library: {dup.id}")
        if episodes_later:
            detail = await self.discovery.series_quick(tmdb_id)
        else:
            detail = await self.discovery.series(tmdb_id)
            _check_only(detail, only)
        destination_id = await folder() if folder else None  # its own library folder
        title = Title(
            kind="series",
            tmdb_id=tmdb_id,
            profile_id=profile_id,
            destination_id=destination_id,
            folder=title_folder,
            monitor_mode="none" if only else monitor_mode,
            refreshed_at=utcnow(),
        )
        _apply_series(title, detail)
        async with self.db.sessionmaker() as s:
            s.add(title)
            await s.flush()
            if not episodes_later:
                await self._episodes(s, title, detail, monitor_mode, only, search_after)
            try:
                await s.commit()
            except IntegrityError:
                await s.rollback()
                raise ConflictError(f"{detail.name} is already in the library") from None
        if episodes_later:
            await self._jobs.enqueue(EPISODES_JOB, {
                "title_id": title.id, "monitor_mode": monitor_mode,
                "only": only_list(only),
                "search_after": search_after.isoformat() if search_after else None,
            }, dedupe_key=f"{EPISODES_JOB}:{title.id}")  # fmt: skip
        n = sum(len(x.episodes) for x in detail.seasons)
        await self._emit("title.added", title, actor, episodes=n)
        return title

    async def fill_episodes(
        self, title_id: str, monitor_mode: SeriesMode, only: Only | None,
        search_after: datetime | None,
    ) -> int:  # fmt: skip
        """A series added with ``episodes_later``: its seasons and episodes, monitored as
        adding it whole would have."""
        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None or title.tmdb_id is None:
                return 0
            tmdb_id = title.tmdb_id
            if (await s.execute(select(Season.id).where(Season.title_id == title_id))).first():
                return 0  # (already there: a refresh got to it first)
        detail = await self.discovery.series(tmdb_id, fresh=True)
        try:
            _check_only(detail, only)
        except ProblemError:
            # (one of them isn't TMDB's any more: those that still are)
            have = {(e.season, e.number) for x in detail.seasons for e in x.episodes}
            only = frozenset(only & have) if only else None
            monitor_mode = "none"
        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None:
                return 0
            await self._episodes(s, title, detail, monitor_mode, only, search_after)
            await s.commit()
        return sum(len(x.episodes) for x in detail.seasons)

    async def _episodes(
        self, s: AsyncSession, title: Title, detail: SeriesDetail, monitor_mode: SeriesMode,
        only: Only | None, search_after: datetime | None,
    ) -> None:  # fmt: skip
        """Its seasons and episodes, each episode a wanted item monitored per the mode (or
        just ``only``'s)."""
        eps = [Ep(e.season, e.number, e.air_date) for x in detail.seasons for e in x.episodes]
        if only:
            monitor_mode = "none"
        # Absolute numbers (anime) from TVDB when a key is set; TMDB has none.
        absolute = await self.discovery.absolute_numbers(detail.tvdb_id)
        flags = monitor_initial(monitor_mode, eps, utcnow().date())
        if only:
            flags = {k: k in only for k in flags}
        season_flags = seasons_monitored(monitor_mode, flags)
        for sd in detail.seasons:
            season = Season(
                title_id=title.id,
                number=sd.number,
                monitored=season_flags.get(sd.number, False),
            )
            s.add(season)
            await s.flush()
            for ed in sd.episodes:
                ep = Episode(
                    season_id=season.id,
                    number=ed.number,
                    air_date=ed.air_date,
                    name=ed.name,
                    absolute_number=absolute.get((sd.number, ed.number)),
                    overview=ed.overview or None,
                    still_url=ed.still_url,
                    runtime=ed.runtime,
                )
                s.add(ep)
                await s.flush()
                s.add(
                    WantedItem(
                        title_id=title.id,
                        episode_id=ep.id,
                        monitored=flags[(sd.number, ed.number)],
                        next_search_at=search_after,
                    )
                )

    async def _sync_episodes(
        self,
        s: AsyncSession,
        title: Title,
        detail: SeriesDetail,
        absolute: dict[tuple[int, int], int] | None = None,
    ) -> int:
        """Bring seasons and episodes up to date with TMDB; new episodes get wanted items
        monitored per the series' mode. Returns how many episodes were added."""
        mode: SeriesMode = title.monitor_mode  # type: ignore[assignment]
        seasons = {
            x.number: x
            for x in (await s.execute(select(Season).where(Season.title_id == title.id))).scalars()
        }
        latest = latest_season([*seasons, *(sd.number for sd in detail.seasons)])
        versions = list(
            (
                await s.execute(select(TitleVersion).where(TitleVersion.title_id == title.id))
            ).scalars()
        )
        added = 0
        for sd in detail.seasons:
            season = seasons.get(sd.number)
            known = season.monitored if season is not None else None
            if season is None:
                season = Season(
                    title_id=title.id,
                    number=sd.number,
                    monitored=monitor_new(mode, sd.number, None, latest),
                )
                s.add(season)
                await s.flush()
            eps = {
                e.number: e
                for e in (
                    await s.execute(select(Episode).where(Episode.season_id == season.id))
                ).scalars()
            }
            for ed in sd.episodes:
                ep = eps.get(ed.number)
                if ep is not None:
                    ep.name, ep.air_date = ed.name, ed.air_date
                    ep.overview, ep.still_url = ed.overview or None, ed.still_url
                    ep.runtime = ed.runtime
                    continue
                ep = Episode(
                    season_id=season.id,
                    number=ed.number,
                    air_date=ed.air_date,
                    name=ed.name,
                    overview=ed.overview or None,
                    still_url=ed.still_url,
                    runtime=ed.runtime,
                )
                s.add(ep)
                await s.flush()
                mon = monitor_new(mode, sd.number, known, latest)
                s.add(WantedItem(title_id=title.id, episode_id=ep.id, monitored=mon))
                # and each extra version that covers its season (the whole show, or it),
                # monitored as the episode is
                for v in versions:
                    if v.scope == "title" or (
                        v.scope == "seasons" and sd.number in (v.seasons or [])
                    ):
                        s.add(
                            WantedItem(
                                title_id=title.id, episode_id=ep.id, version_id=v.id, monitored=mon
                            )
                        )
                added += 1
        if absolute:
            rows = (
                await s.execute(
                    select(Season.number, Episode)
                    .join(Episode, Episode.season_id == Season.id)
                    .where(Season.title_id == title.id)
                )
            ).all()
            for number, ep in rows:
                ep.absolute_number = absolute.get((number, ep.number), ep.absolute_number)
        return added

    async def episodes(
        self, title_id: str
    ) -> list[tuple[Season, list[tuple[Episode, WantedItem]]]]:
        async with self.db.sessionmaker() as s:
            title = await self._title(s, title_id)
            if title.kind != "series":
                raise ProblemError(409, "Conflict", "only series have episodes", slug="conflict")
            rows = (
                await s.execute(
                    select(Season, Episode, WantedItem)
                    .join(Episode, Episode.season_id == Season.id)
                    .join(WantedItem, WantedItem.episode_id == Episode.id)
                    .where(Season.title_id == title_id, main_version())
                    .order_by(Season.number, Episode.number)
                )
            ).all()
            seasons = list(
                (
                    await s.execute(
                        select(Season).where(Season.title_id == title_id).order_by(Season.number)
                    )
                ).scalars()
            )
        by_season: dict[str, list[EpisodeRow]] = {x.id: [] for x in seasons}
        for season, ep, w in rows:
            by_season[season.id].append((ep, w))
        return [(x, by_season[x.id]) for x in seasons]

    async def episode_items(
        self,
        title_id: str,
        *,
        season: int | None = None,
        item_ids: list[str] | None = None,
        version_id: str | None = None,
    ) -> list[tuple[int, Episode, WantedItem]]:
        """(season number, episode, wanted item) of a series, by season or by item: the
        main version's, or ``version_id``'s; given item ids, those items, whichever version."""
        q = (
            select(Season.number, Episode, WantedItem)
            .join(Episode, Episode.season_id == Season.id)
            .join(WantedItem, WantedItem.episode_id == Episode.id)
            .where(Season.title_id == title_id)
            .order_by(Season.number, Episode.number)
        )
        if season is not None:
            q = q.where(Season.number == season)
        if item_ids is not None:
            q = q.where(WantedItem.id.in_(item_ids))
        elif version_id is not None:
            q = q.where(WantedItem.version_id == version_id)
        else:
            q = q.where(main_version())
        async with self.db.sessionmaker() as s:
            return [(n, ep, w) for n, ep, w in (await s.execute(q)).all()]

    async def season_info(self, title_id: str) -> dict[int, tuple[int, bool]]:
        """season -> (episode count, finished airing: every episode has aired)."""
        today = utcnow().date()
        out: dict[int, tuple[int, bool]] = {}
        for n, ep, _ in await self.episode_items(title_id):
            count, done = out.get(n, (0, True))
            out[n] = (count + 1, done and ep.air_date is not None and ep.air_date <= today)
        return out

    async def set_season_monitored(
        self, title_id: str, number: int, monitored: bool, *, actor: Actor
    ) -> Season:
        """Monitor or unmonitor a season and every episode in it."""
        async with self.db.sessionmaker() as s:
            title = await self._title(s, title_id)
            season = await s.scalar(
                select(Season).where(Season.title_id == title_id, Season.number == number)
            )
            if season is None:
                raise NotFoundError("season", f"{title_id}/{number}")
            season.monitored = monitored
            ep_ids = select(Episode.id).where(Episode.season_id == season.id)
            await s.execute(
                update(WantedItem)
                .where(WantedItem.episode_id.in_(ep_ids))
                .values(monitored=monitored, version=WantedItem.version + 1)
                .execution_options(synchronize_session=False)
            )
            await s.commit()
        await self._emit(
            "title.updated", title, actor, fields=[f"season {number} monitored"], season=number
        )
        return season

    async def _remonitor_albums(self, s: AsyncSession, title: Title, mode: str) -> None:
        """An artist's new monitor mode, applied to their albums of the chosen kinds."""
        from fetchbox.modules.media.models import Album
        from fetchbox.modules.media.music import DEFAULT_KINDS, monitor_flags

        rows = (
            await s.execute(
                select(Album, WantedItem)
                .join(WantedItem, WantedItem.album_id == Album.id)
                .where(Album.title_id == title.id)
            )
        ).all()
        kinds = (title.meta or {}).get("album_kinds") or DEFAULT_KINDS
        flags = monitor_flags(
            mode, kinds, [(a.id, a.kind, a.release_date) for a, _ in rows], utcnow().date()
        )
        for a, w in rows:
            if w.monitored != flags[a.id]:
                w.monitored = flags[a.id]
                w.version += 1

    async def album_stats(self, title_ids: list[str]) -> dict[str, dict[str, int]]:
        """Per artist: albums, monitored, acquired, missing (monitored, released, no files)."""
        if not title_ids:
            return {}
        from fetchbox.modules.media.models import Album

        today = utcnow().date()
        out = {
            t: {
                "albums": 0,
                "monitored": 0,
                "acquired": 0,
                "missing": 0,
                "asked_only": 0,
                "held": 0,
            }
            for t in title_ids
        }
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(WantedItem.title_id, WantedItem.monitored, WantedItem.state,
                           Album.release_date, WantedItem.lock, WantedItem.next_search_at)
                    .join(Album, Album.id == WantedItem.album_id)
                    .where(WantedItem.title_id.in_(title_ids))
                )
            ).all()  # fmt: skip
        for tid, monitored, state, released, lock, next_at in rows:
            st = out[tid]
            st["albums"] += 1
            st["monitored"] += int(monitored)
            st["acquired"] += int(state == "acquired")
            if monitored and state != "acquired" and released is not None and released <= today:
                st["missing"] += 1
                st["asked_only"] += _asked_only(lock, next_at)
                st["held"] += int(is_held(next_at))
        return out

    async def plugin_item_stats(self, title_ids: list[str]) -> dict[str, dict[str, int]]:
        """Per title of a plugin's media kind: items, monitored, acquired, missing (wanted,
        released, no file)."""
        if not title_ids:
            return {}
        from fetchbox.modules.media.models import PluginItem

        today = utcnow().date()
        out = {
            t: {"items": 0, "monitored": 0, "acquired": 0, "missing": 0, "asked_only": 0, "held": 0}
            for t in title_ids
        }
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(WantedItem.title_id, WantedItem.monitored, WantedItem.state,
                           PluginItem.released, WantedItem.lock, WantedItem.next_search_at)
                    .join(PluginItem, PluginItem.id == WantedItem.plugin_item_id)
                    .where(WantedItem.title_id.in_(title_ids))
                )
            ).all()  # fmt: skip
        for tid, monitored, state, released, lock, next_at in rows:
            st = out[tid]
            st["items"] += 1
            st["monitored"] += int(monitored)
            st["acquired"] += int(state == "acquired")
            if monitored and state != "acquired" and (released is None or released <= today):
                st["missing"] += 1
                st["asked_only"] += _asked_only(lock, next_at)
                st["held"] += int(is_held(next_at))
        return out

    async def series_stats(self, title_ids: list[str]) -> dict[str, dict[str, int]]:
        """Per series: episodes, monitored, acquired, missing (monitored, aired, no file)."""
        if not title_ids:
            return {}
        today = utcnow().date()
        out: dict[str, dict[str, int]] = {
            t: {
                "episodes": 0,
                "monitored": 0,
                "acquired": 0,
                "missing": 0,
                "asked_only": 0,
                "held": 0,
            }
            for t in title_ids
        }
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(
                        WantedItem.title_id,
                        WantedItem.monitored,
                        WantedItem.state,
                        Episode.air_date,
                        Season.number,
                        Episode.id,
                        WantedItem.lock,
                        WantedItem.next_search_at,
                    )
                    .join(Episode, Episode.id == WantedItem.episode_id)
                    .join(Season, Season.id == Episode.season_id)
                    .where(WantedItem.title_id.in_(title_ids), main_version())
                )
            ).all()
            # an episode with any version there is in the library (watchable)
            other = set(
                (
                    await s.execute(
                        select(WantedItem.episode_id).where(
                            WantedItem.title_id.in_(title_ids),
                            WantedItem.version_id.is_not(None),
                            WantedItem.state == "acquired",
                        )
                    )
                ).scalars()
            )
        for tid, monitored, state, air, season, ep_id, lock, next_at in rows:
            st = out[tid]
            if season == 0 and not monitored:
                continue  # unmonitored specials don't count
            have = state == "acquired" or ep_id in other
            st["episodes"] += 1
            st["monitored"] += bool(monitored)
            st["acquired"] += have
            if monitored and not have and air is not None and air <= today:
                st["missing"] += 1
                st["asked_only"] += _asked_only(lock, next_at)
                st["held"] += int(is_held(next_at))
        return out

    def list_query(self, kind: str | None) -> Select[Any]:
        q = select(Title)
        return q.where(Title.kind == kind) if kind else q

    async def get_title(self, title_id: str) -> Title:
        async with self.db.sessionmaker() as s:
            return await self._title(s, title_id)

    async def _title(self, s: AsyncSession, title_id: str) -> Title:
        row = await s.get(Title, title_id)
        if row is None:
            raise NotFoundError("title", title_id)
        return row

    async def all_titles(self) -> list[Title]:
        async with self.db.sessionmaker() as s:
            return list((await s.execute(select(Title))).scalars())

    async def wanted_for(self, title_ids: list[str]) -> dict[str, list[WantedItem]]:
        if not title_ids:
            return {}
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(WantedItem).where(WantedItem.title_id.in_(title_ids), main_version())
                )
            ).scalars()
            out: dict[str, list[WantedItem]] = {}
            for w in rows:
                out.setdefault(w.title_id, []).append(w)
        return out

    async def update_title(
        self, title_id: str, changes: dict[str, Any], *, if_match: str | None, actor: Actor
    ) -> Title:
        try:
            return await self._update_title(title_id, changes, if_match=if_match, actor=actor)
        except StaleDataError:
            # a background save (a refresh) landed between reading and saving it: without
            # If-Match the change is simply made again on the new version; with it, the
            # caller's copy is out of date (412)
            if if_match is not None:
                raise PreconditionFailed() from None
            return await self._update_title(title_id, changes, if_match=None, actor=actor)

    async def _update_title(
        self, title_id: str, changes: dict[str, Any], *, if_match: str | None, actor: Actor
    ) -> Title:
        async with self.db.sessionmaker() as s:
            kind = (await self._title(s, title_id)).kind
        if "profile_id" in changes:
            changes = {
                **changes,
                "profile_id": await self._check_profile(changes["profile_id"], kind),
            }
        async with self.db.sessionmaker() as s:
            row = await self._title(s, title_id)
            check_if_match(row, if_match)
            mode = changes.get("monitor_mode")
            if mode is not None and row.kind == "movie" and mode not in MOVIE_MONITOR_MODES:
                raise _invalid(
                    "body.monitor_mode",
                    f"a movie's monitor mode is one of {', '.join(MOVIE_MONITOR_MODES)}",
                )
            if (
                mode is not None
                and row.kind == "music"
                and mode not in ("all", "future", "latest", "none")
            ):
                raise _invalid(
                    "body.monitor_mode", "an artist's monitor mode is all, future, latest or none"
                )
            if mode is not None and row.kind == "series" and mode not in SERIES_MODES:
                raise _invalid(
                    "body.monitor_mode",
                    f"a series' monitor mode is one of {', '.join(SERIES_MODES)}",
                )
            # Set every title field before querying: a query autoflushes, and each flush
            # bumps the version (ETag) once.
            if mode is not None:
                row.monitor_mode = mode
            if "profile_id" in changes:
                with s.no_autoflush:  # (a look, not a save: the title's version moves once)
                    taken = await s.scalar(
                        select(TitleVersion.id).where(
                            TitleVersion.title_id == row.id,
                            TitleVersion.profile_id == changes["profile_id"],
                        )
                    )
                if taken is not None:
                    raise ConflictError(
                        "That quality is already a version of this title: delete that version first"
                    )
                row.profile_id = changes["profile_id"]
            if "size_allowance" in changes:
                row.size_allowance = changes["size_allowance"]
            if "any_size" in changes:
                row.any_size = bool(changes["any_size"])
            if "minimum_availability" in changes:
                if row.kind != "movie" or changes["minimum_availability"] not in AVAILABILITY:
                    raise _invalid(
                        "body.minimum_availability",
                        f"movies only; one of {', '.join(AVAILABILITY)}",
                    )
                row.minimum_availability = changes["minimum_availability"]
            if mode is not None and row.kind == "movie":
                items = await s.execute(select(WantedItem).where(WantedItem.title_id == row.id))
                for w in items.scalars():  # (its versions too)
                    w.monitored = mode == "all"
            elif mode is not None and row.kind == "series":
                await self._remonitor(s, row.id, mode)
                await s.flush()
                await self._follow_main(s, row.id)
            elif mode is not None and row.kind == "music":
                await self._remonitor_albums(s, row, mode)
            await s.commit()
        await self._emit("title.updated", row, actor, fields=sorted(changes))
        return row

    async def set_picture(
        self, title_id: str, url: str | None, *, actor: Actor, background: bool = False
    ) -> Title:
        """Show ``url`` as the title's picture (``background``: behind its page's header),
        kept through refreshes; None: its sources' again."""
        key = BACKGROUND_CHOICE if background else POSTER_CHOICE
        for attempt in range(3):
            try:
                async with self.db.sessionmaker() as s:
                    row = await self._title(s, title_id)
                    meta = dict(row.meta or {})
                    if url:
                        meta[key] = url
                    else:
                        meta.pop(key, None)
                    row.meta = meta
                    await s.commit()
                    await s.refresh(row)
                break
            except StaleDataError:  # a background save landed meanwhile: on the new version
                if attempt == 2:
                    raise
        await self._emit("title.updated", row, actor,
                         fields=["background" if background else "picture"])  # fmt: skip
        return row

    async def chosen_pictures(self) -> set[str]:
        """The titles with a picture chosen for them (their pictures in other languages
        aren't shown)."""
        async with self.db.sessionmaker() as s:
            rows = await s.execute(select(Title.id, Title.meta))
            return {tid for tid, meta in rows if (meta or {}).get(POSTER_CHOICE)}

    async def refresh_stale(
        self, *, older_than: timedelta = STALE_AFTER, limit: int = REFRESH_BATCH
    ) -> dict[str, Any]:
        """Scheduled refresh: titles not refreshed for ``older_than``, oldest first. One
        failing title doesn't stop the rest. With a TMDB key or without (TVmaze and
        Wikidata): new episodes are found either way."""
        cutoff = utcnow() - older_than
        async with self.db.sessionmaker() as s:
            ids = list(
                (
                    await s.execute(
                        select(Title.id)
                        .where(
                            Title.tmdb_id.is_not(None),
                            or_(Title.refreshed_at.is_(None), Title.refreshed_at < cutoff),
                        )
                        .order_by(Title.refreshed_at.is_not(None), Title.refreshed_at)
                        .limit(limit)
                    )
                ).scalars()
            )
            # titles from before ratings were kept (0.10.37): read again soon, not in a week
            if len(ids) < limit:
                rows = await s.execute(
                    select(Title.id, Title.meta).where(
                        Title.tmdb_id.is_not(None), Title.kind.in_(("movie", "series"))
                    )
                )
                ids += [
                    i for i, meta in rows
                    if i not in ids and "rating" not in (meta or {})
                ][: limit - len(ids)]  # fmt: skip
        done, failed = 0, []
        for tid in ids:
            try:
                await self.refresh_title(tid, actor=SYSTEM, emit=False)
                done += 1
            except (ProblemError, NotFoundError) as exc:
                failed.append(f"{tid}: {exc}")
            except StaleDataError:  # changed meanwhile (another refresh, an edit): next time
                failed.append(f"{tid}: changed while refreshing")
        return {"refreshed": done, "failed": failed}

    async def _refreshable_ids(self) -> list[str]:
        async with self.db.sessionmaker() as s:
            return list(
                (await s.execute(select(Title.id).where(Title.tmdb_id.is_not(None)))).scalars()
            )

    async def refresh_everything(self, ids: list[str] | None = None) -> dict[str, Any]:
        """These titles (None: every one), each once, after the metadata source changed.
        One failing doesn't stop the rest; it's tried again at the scheduled refresh."""
        if ids is None:
            ids = await self._refreshable_ids()
        done, failed = 0, []
        for tid in ids:
            try:
                await self.refresh_title(tid, actor=SYSTEM, emit=False)
                done += 1
            except (ProblemError, NotFoundError) as exc:
                failed.append(f"{tid}: {exc}")
            except StaleDataError:  # changed meanwhile (another refresh, an edit): next time
                failed.append(f"{tid}: changed while refreshing")
        return {"refreshed": done, "failed": failed}

    async def _follow_main(self, s: AsyncSession, title_id: str) -> None:
        """Every extra version's item monitored as its episode (or movie) is: what the
        title's Download and Monitored say goes for all its versions."""
        main = {
            w.episode_id: w.monitored
            for w in (
                await s.execute(
                    select(WantedItem).where(
                        WantedItem.title_id == title_id,
                        main_version(),
                        WantedItem.album_id.is_(None),
                        WantedItem.plugin_item_id.is_(None),
                    )
                )
            ).scalars()
        }
        rows = await s.execute(
            select(WantedItem).where(
                WantedItem.title_id == title_id, WantedItem.version_id.is_not(None)
            )
        )
        for w in rows.scalars():
            want = main.get(w.episode_id)
            if want is not None and w.monitored != want:
                w.monitored = want
                w.version += 1

    async def _remonitor(self, s: AsyncSession, title_id: str, mode: SeriesMode) -> None:
        """Apply a (new) monitor mode to every season and episode of a series."""
        rows = (
            await s.execute(
                select(Season, Episode, WantedItem)
                .join(Episode, Episode.season_id == Season.id)
                .join(WantedItem, WantedItem.episode_id == Episode.id)
                .where(Season.title_id == title_id, main_version())
            )
        ).all()
        eps = [
            Ep(se.number, ep.number, ep.air_date, has_file=w.state == "acquired")
            for se, ep, w in rows
        ]
        flags = monitor_initial(mode, eps, utcnow().date())
        season_flags = seasons_monitored(mode, flags)
        for se, ep, w in rows:
            w.monitored = flags[(se.number, ep.number)]
            se.monitored = season_flags.get(se.number, False)

    async def refresh_title(self, title_id: str, *, actor: Actor, emit: bool = True) -> Title:
        row = await self.get_title(title_id)
        tmdb_id = row.tmdb_id
        if tmdb_id is None:
            raise ProblemError(409, "Conflict", "this title has no TMDB id", slug="conflict")
        added = 0
        try:
            if row.kind == "movie":
                movie = await self.discovery.movie(tmdb_id, fresh=True)
            else:
                series = await self.discovery.series(tmdb_id, fresh=True)
        except ProblemError as exc:
            # TMDB itself says it has no such title (removed, or merged into another): said
            # on its page, and automatic search leaves it alone. (Only TMDB: the open
            # sources' gaps aren't a title gone.)
            if exc.problem.status == 404 and self.discovery.tmdb_key:
                await self.mark_gone(title_id)
            raise
        if row.kind == "movie":
            async with self.db.sessionmaker() as s:
                row = await self._title(s, title_id)
                _apply_movie(row, movie)
                row.refreshed_at = utcnow()
                await s.commit()
        else:
            # Fetched before the session: no network call while holding a write lock.
            absolute = await self.discovery.absolute_numbers(series.tvdb_id)
            async with self.db.sessionmaker() as s:
                row = await self._title(s, title_id)
                _apply_series(row, series)
                row.refreshed_at = utcnow()
                added = await self._sync_episodes(s, row, series, absolute)
                await s.commit()
        if emit:
            await self._emit("title.refreshed", row, actor, new_episodes=added)
        return row

    async def mark_gone(self, title_id: str) -> None:
        """Its source no longer has it (kept until a refresh finds it again)."""
        async with self.db.sessionmaker() as s:
            row = await self._title(s, title_id)
            if not gone_since(row):
                row.meta = {**(row.meta or {}), GONE: utcnow().date().isoformat()}
                await s.commit()

    # what's done before a title goes (the app sets it: its downloads stopped)
    before_remove: Callable[[str, Actor], Awaitable[Any]] | None = None

    async def check_title(self, title_id: str, if_match: str | None) -> None:
        """404 when it isn't there, 412 when ``if_match`` names another version of it."""
        async with self.db.sessionmaker() as s:
            check_if_match(await self._title(s, title_id), if_match)

    async def unwant_items(self, title_id: str, ids: list[str], *, actor: Actor) -> list[str]:
        """Episodes of a show (their wanted items) no longer monitored, their other
        versions with them. Returns every item of those episodes (versions too)."""
        async with self.db.sessionmaker() as s:
            title = await self._title(s, title_id)
            rows = list(
                (
                    await s.execute(
                        select(WantedItem).where(
                            WantedItem.id.in_(ids), WantedItem.title_id == title_id
                        )
                    )
                ).scalars()
            )
            if len(rows) != len(set(ids)) or any(w.episode_id is None for w in rows):
                raise NotFoundError("episode", ",".join(sorted(set(ids) - {w.id for w in rows})))
            eps = {w.episode_id for w in rows}
            every = list(
                (
                    await s.execute(
                        select(WantedItem).where(
                            WantedItem.title_id == title_id, WantedItem.episode_id.in_(eps)
                        )
                    )
                ).scalars()
            )
            for w in every:
                if w.monitored:
                    w.monitored = False
                    w.version += 1
            await s.commit()
        await self._emit("title.updated", title, actor, fields=["episodes monitored"])
        return [w.id for w in every]

    async def forget_items(self, ids: list[str]) -> None:
        """Items whose files went: no longer counted as here (unmonitored, not looked for)."""
        if not ids:
            return
        async with self.db.sessionmaker() as s:
            await s.execute(
                update(WantedItem)
                .where(WantedItem.id.in_(ids), WantedItem.state == "acquired")
                .values(state="missing", lock=None, version=WantedItem.version + 1)
                .execution_options(synchronize_session=False)
            )
            await s.commit()

    async def only_its_items(self, title_id: str, item_ids: list[str]) -> bool:
        """These wanted items are all this title's (a file covering another title's too: no)."""
        if not item_ids:
            return True
        async with self.db.sessionmaker() as s:
            other = await s.scalar(
                select(WantedItem.id)
                .where(WantedItem.id.in_(item_ids), WantedItem.title_id != title_id)
                .limit(1)
            )
        return other is None

    async def delete_title(self, title_id: str, *, if_match: str | None, actor: Actor) -> None:
        """Remove the title, its wanted items and the records of its files (files on disk are
        untouched: a library check then lists them as not in Fetchbox). A file record shared
        with another title's items is kept."""
        from fetchbox.modules.library.models import MediaFile, MediaFileItem

        async with self.db.sessionmaker() as s:
            check_if_match(await self._title(s, title_id), if_match)
        # its downloads still under way: stopped first (their unfinished data deleted),
        # while they're still linked to it
        if self.before_remove is not None:
            await self.before_remove(title_id, actor)
        async with self.db.sessionmaker() as s:
            row = await self._title(s, title_id)
            check_if_match(row, if_match)
            mine = select(WantedItem.id).where(WantedItem.title_id == title_id)
            files = set(
                (await s.execute(
                    select(MediaFileItem.media_file_id).where(MediaFileItem.wanted_item_id.in_(mine))
                )).scalars()
            )  # fmt: skip
            if files:
                shared = set(
                    (await s.execute(
                        select(MediaFileItem.media_file_id).where(
                            MediaFileItem.media_file_id.in_(files),
                            MediaFileItem.wanted_item_id.not_in(mine),
                        )
                    )).scalars()
                )  # fmt: skip
                if gone := files - shared:
                    await s.execute(delete(MediaFile).where(MediaFile.id.in_(gone)))
            await s.delete(row)  # wanted items cascade in the database
            await s.commit()
        await self._emit("title.removed", row, actor)

    async def _emit(self, type_: str, t: Title, actor: Actor, **data: Any) -> None:
        await self.bus.emit(
            type_,
            subject=Subject(type="title", id=t.id),
            actor=actor,
            name=t.name,
            year=t.year,
            kind=t.kind,
            **data,
        )

    # ---- wanted -----------------------------------------------------------------------------

    def wanted_query(self, state: WantedFilter | None, monitored: bool | None) -> Select[Any]:
        q = select(WantedItem).where(main_version())
        if state == "missing":
            q = q.where(WantedItem.state != "acquired")
        elif state == "cutoff_unmet":
            q = q.where(WantedItem.state == "acquired", WantedItem.cutoff_met.is_(False))
        if monitored is not None:
            q = q.where(WantedItem.monitored.is_(monitored))
        return q

    async def titles_by_id(self, ids: set[str]) -> dict[str, Title]:
        if not ids:
            return {}
        async with self.db.sessionmaker() as s:
            rows = (await s.execute(select(Title).where(Title.id.in_(ids)))).scalars()
            return {t.id: t for t in rows}

    async def episode_info(self, episode_ids: set[str]) -> dict[str, tuple[int, Episode]]:
        """episode id -> (season number, episode)."""
        if not episode_ids:
            return {}
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(Season.number, Episode)
                    .join(Episode, Episode.season_id == Season.id)
                    .where(Episode.id.in_(episode_ids))
                )
            ).all()
        return {ep.id: (n, ep) for n, ep in rows}

    async def get_wanted(self, wanted_id: str) -> WantedItem:
        async with self.db.sessionmaker() as s:
            row = await s.get(WantedItem, wanted_id)
            if row is None:
                raise NotFoundError("wanted item", wanted_id)
            return row

    async def update_wanted(
        self, wanted_id: str, *, monitored: bool, if_match: str | None, actor: Actor
    ) -> WantedItem:
        async with self.db.sessionmaker() as s:
            row = await s.get(WantedItem, wanted_id)
            if row is None:
                raise NotFoundError("wanted item", wanted_id)
            check_if_match(row, if_match)
            row.monitored = monitored
            title = await self._title(s, row.title_id)
            if title.kind == "movie" and row.version_id is None:
                title.monitor_mode = "all" if monitored else "none"  # mirrors its one item
            if row.version_id is None:
                await self._follow_main(s, row.title_id)
            await s.commit()
        await self.bus.emit(
            "wanted.updated",
            subject=Subject(type="wanted_item", id=row.id),
            actor=actor,
            name=title.name,
            monitored=monitored,
        )
        return row

    async def mark_searched(self, wanted_id: str, when: datetime) -> None:
        """Runtime state: a raw UPDATE so the item's version (ETag) doesn't change."""
        async with self.db.sessionmaker() as s:
            await s.execute(
                update(WantedItem)
                .where(WantedItem.id == wanted_id)
                .values(last_search_at=when)
                .execution_options(synchronize_session=False)
            )
            await s.commit()

    def history_query(
        self, *, title_id: str | None, wanted_item_id: str | None, type_: str | None
    ) -> Select[Any]:
        q = select(HistoryEvent)
        if title_id:
            q = q.where(HistoryEvent.title_id == title_id)
        if wanted_item_id:
            q = q.where(HistoryEvent.wanted_item_id == wanted_item_id)
        if type_:
            q = q.where(HistoryEvent.type == type_)
        return q


CALENDAR_MAX_DAYS = 100
MOVIE_DATES = (
    ("theatrical_date", "cinema"),
    ("digital_date", "digital"),
    ("physical_date", "disc"),
)


async def calendar(db: Database, start: date, end: date) -> list[dict[str, Any]]:
    """Episodes airing and movie release dates (cinema, digital, disc) from ``start`` to
    ``end`` inclusive, by date then title."""
    out: list[dict[str, Any]] = []
    q = (
        select(Episode, Season.number, Title, WantedItem)
        .join(Season, Season.id == Episode.season_id)
        .join(Title, Title.id == Season.title_id)
        .join(WantedItem, WantedItem.episode_id == Episode.id)
        .where(Episode.air_date >= start, Episode.air_date <= end, main_version())
    )
    async with db.sessionmaker() as s:
        for ep, season, title, w in (await s.execute(q)).all():
            out.append(
                {
                    "date": ep.air_date,
                    "kind": "episode",
                    "title_id": title.id,
                    "name": title.name,
                    "poster_url": poster_of(title.meta),
                    "season": season,
                    "episode": ep.number,
                    "episode_name": ep.name,
                    "release": None,
                    "state": w.state,
                    "monitored": w.monitored,
                    "asked_only": w.asked_only,
                    "held": w.held,
                    "gone": bool(gone_since(title)),
                    "tmdb_id": title.tmdb_id,
                }
            )
        mq = (
            select(Title, WantedItem)
            .join(WantedItem, WantedItem.title_id == Title.id)
            .where(Title.kind == "movie", main_version())
        )
        movies = (await s.execute(mq)).all()
        from fetchbox.modules.media.models import Album

        albums = (
            await s.execute(
                select(Album, Title, WantedItem)
                .join(Title, Title.id == Album.title_id)
                .join(WantedItem, WantedItem.album_id == Album.id)
                .where(
                    Album.release_date >= start,
                    Album.release_date <= end,
                    WantedItem.monitored.is_(True),
                )
            )
        ).all()
    for album, title, w in albums:
        out.append(
            {
                "date": album.release_date,
                "kind": "album",
                "title_id": title.id,
                "name": title.name,
                "poster_url": (album.meta or {}).get("cover"),
                "season": None,
                "episode": None,
                "episode_name": None,
                "release": None,
                "state": w.state,
                "monitored": w.monitored,
                "asked_only": w.asked_only,
                "held": w.held,
                "gone": bool(gone_since(title)),
                "tmdb_id": title.tmdb_id,
                "album": album.name,
            }
        )
    async with db.sessionmaker() as s:
        from fetchbox.modules.media.models import PluginItem

        plugin_items = (
            await s.execute(
                select(PluginItem, Title, WantedItem)
                .join(Title, Title.id == PluginItem.title_id)
                .join(WantedItem, WantedItem.plugin_item_id == PluginItem.id)
                .where(PluginItem.released >= start, PluginItem.released <= end)
            )
        ).all()
    for item, title, w in plugin_items:  # a plugin media kind's (an issue of a comic series)
        n = item.number
        out.append(
            {
                "date": item.released,
                "kind": "item",
                "media_kind": title.kind,
                "title_id": title.id,
                "name": title.name,
                "poster_url": poster_of(title.meta),
                "season": None,
                "episode": int(n) if n is not None and float(n).is_integer() else None,
                "episode_name": item.name,
                "release": None,
                "state": w.state,
                "monitored": w.monitored,
                "asked_only": w.asked_only,
                "held": w.held,
                "gone": bool(gone_since(title)),
                "tmdb_id": title.tmdb_id,
            }
        )
    for title, w in movies:
        meta = title.meta or {}
        for key, label in MOVIE_DATES:
            v = meta.get(key) or (meta.get("release_date") if key == "theatrical_date" else None)
            when = date.fromisoformat(v) if v else None
            if when is None or not start <= when <= end:
                continue
            out.append(
                {
                    "date": when,
                    "kind": "movie",
                    "title_id": title.id,
                    "name": title.name,
                    "poster_url": poster_of(title.meta),
                    "season": None,
                    "episode": None,
                    "episode_name": None,
                    "release": label,
                    "state": w.state,
                    "monitored": w.monitored,
                    "asked_only": w.asked_only,
                    "held": w.held,
                    "gone": bool(gone_since(title)),
                    "tmdb_id": title.tmdb_id,
                    # when it counts as out (its minimum availability): before that, a date
                    # passed (in cinemas, when you wait for digital) is still Not out yet
                    "available_from": available_from(title),
                }
            )
    out.sort(key=lambda e: (e["date"], e["name"].lower(), e["season"] or 0, e["episode"] or 0))
    return out
