"""Search: query every indexer for wanted items and decide each result.

A search covers one movie, one episode, or episodes of one season (a season search asks
indexers for the whole season, so season packs come back too; the decision engine then
prefers packs and fills gaps with single episodes).

Interactive search returns everything; automatic search (``modules.automation``) grabs
the top pick. Both judge an acquired item's results against its current file, so only
real upgrades are accepted. Interactive results are kept in an in-memory cache
(``release_id`` -> release) for an hour, so a grab can refer to a release a user picked
from the list without resending it.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fetchbox.core.db import Database, utcnow
from fetchbox.core.errors import FieldError, NotFoundError, ProblemError
from fetchbox.core.events import Actor, EventBus, Subject
from fetchbox.core.ids import new_id
from fetchbox.modules.library.models import MediaFile, MediaFileItem
from fetchbox.modules.media.models import Title, TitleVersion, WantedItem
from fetchbox.modules.media.service import MediaService
from fetchbox.modules.profiles.scoring import scored
from fetchbox.modules.profiles.service import ProfilesService, to_spec
from fetchbox.modules.releases.decision import (
    Candidate,
    Decision,
    DecisionContext,
    EpisodeKey,
    Existing,
    Target,
    WantedEpisode,
    allowance_needed,
    decide_all,
)
from fetchbox.modules.releases.decision import select as pick_releases
from fetchbox.modules.releases.grabs import GrabsService, Reason, blocklist_keys, grabbed_keys
from fetchbox.modules.releases.models import Grab, GrabItem
from fetchbox.modules.releases.refusals import Refused, record, round_up, summarize
from fetchbox.modules.releases.rules import compile_rules
from fetchbox.modules.releases.search import (
    Recheck,
    SearchOutcome,
    SourceFailure,
    dedupe,
    gather,
    search,
)
from fetchbox.modules.releases.targets import movie_target, series_target
from fetchbox.modules.sources.service import SourcesService
from fetchbox.modules.system.config import ConfigService
from fetchbox.providers.indexers import SearchQuery

Mode = Literal["interactive", "automatic"]


def _daily(title: Title) -> bool:
    """Daily shows (talk shows, news) are searched by air date. TMDB has no flag for it;
    the genre is the hint."""
    return any(g in ("Talk", "News") for g in (title.meta or {}).get("genres") or [])


CACHE_TTL = 3600.0
CACHE_SIZE = 5000


@dataclass(frozen=True)
class CachedRelease:
    release_id: str
    wanted_item_id: str  # the first item it covers (a movie's only one)
    decision: Decision
    expires: float
    wanted_item_ids: tuple[str, ...] = ()  # every item it covers (a season pack: many)


@dataclass(frozen=True)
class InteractiveResult:
    wanted_item_id: str | None  # the episode or movie searched; None for a season search
    indexers: int
    outcome: SearchOutcome
    release_ids: list[str]  # parallel to outcome.decisions
    title_id: str = ""
    season: int | None = None


@dataclass
class Plan:
    """One search: what it's for, the query, how to judge results, and which wanted item
    each covered episode is (a movie: its one item under the key (0, 0))."""

    title_id: str
    target: Target
    query: SearchQuery
    ctx: DecisionContext
    items: dict[EpisodeKey, str]

    def covered(self, d: Decision) -> list[str]:
        if self.target.kind in ("movie", "music"):
            return list(self.items.values())
        return [self.items[e] for e in d.episodes if e in self.items]


class ReleaseCache:
    def __init__(self, size: int = CACHE_SIZE) -> None:
        self.size = size
        self._data: OrderedDict[str, CachedRelease] = OrderedDict()

    def put(self, wanted_item_ids: list[str], decision: Decision) -> str:
        rid = new_id()
        self._data[rid] = CachedRelease(
            rid,
            wanted_item_ids[0] if wanted_item_ids else "",
            decision,
            time.monotonic() + CACHE_TTL,
            tuple(wanted_item_ids),
        )
        while len(self._data) > self.size:
            self._data.popitem(last=False)
        return rid

    def get(self, release_id: str) -> CachedRelease | None:
        hit = self._data.get(release_id)
        if hit is None or hit.expires < time.monotonic():
            self._data.pop(release_id, None)
            return None
        return hit


@dataclass(frozen=True)
class Offered:
    """A release offered to download as it is (no title): from a search of the indexers by
    text, or from Trending."""

    release_id: str
    candidate: Candidate
    kind: str  # the list it was found for: movie, series, music, a plugin's kind
    expires: float


class OfferedReleases:
    def __init__(self, size: int = CACHE_SIZE) -> None:
        self.size = size
        self._data: OrderedDict[str, Offered] = OrderedDict()

    def put(self, candidate: Candidate, kind: str) -> str:
        rid = new_id()
        self._data[rid] = Offered(rid, candidate, kind, time.monotonic() + CACHE_TTL)
        while len(self._data) > self.size:
            self._data.popitem(last=False)
        return rid

    def get(self, release_id: str) -> Offered | None:
        hit = self._data.get(release_id)
        if hit is None or hit.expires < time.monotonic():
            self._data.pop(release_id, None)
            return None
        return hit


class ReleasesService:
    def __init__(
        self,
        db: Database,
        bus: EventBus,
        grabs: GrabsService,
        media: MediaService,
        profiles: ProfilesService,
        config: ConfigService,
        sources: SourcesService,
    ) -> None:
        self.db = db
        self.bus = bus
        self.grabs = grabs
        self.media = media
        self.profiles = profiles
        self.config = config
        self.sources = sources
        self.cache = ReleaseCache()
        self.offered = OfferedReleases()
        # What the download clients take (set by the app): a Usenet release with no Usenet
        # client is rejected, saying so, instead of grabbed and stuck
        self.protocols: Callable[[], Awaitable[frozenset[str]]] | None = None
        # live seeders from the trackers (the app sets it: through the torrent engine's VPN)
        self.seed_check: Recheck | None = None
        # an album's track list when it has none yet (the app sets it: MusicService's
        # choose_edition): its length judges releases' sizes and formats
        self.album_tracks: Callable[[str], Awaitable[object]] | None = None
        self.uploads_dir = Path("uploads")  # Upload torrent's .torrent files (the app sets it)

    async def recent_names(self, kind: str, limit: int = 40) -> list[str]:
        """Release names seen lately for a media type, for previewing Download rules: what
        was searched for (still in the cache) and what was grabbed, newest first."""
        from fetchbox.modules.media.models import Title

        cached = list(reversed(self.cache._data.values()))
        async with self.db.sessionmaker() as s:
            kinds = dict(
                (
                    await s.execute(
                        select(WantedItem.id, Title.kind)
                        .join(Title, Title.id == WantedItem.title_id)
                        .where(WantedItem.id.in_({c.wanted_item_id for c in cached}))
                    )
                ).all()
            )
            grabbed = (
                await s.execute(
                    select(Grab.release_title)
                    .join(GrabItem, GrabItem.grab_id == Grab.id)
                    .join(WantedItem, WantedItem.id == GrabItem.wanted_item_id)
                    .join(Title, Title.id == WantedItem.title_id)
                    .where(Title.kind == kind)
                    .order_by(Grab.created_at.desc())
                    .limit(limit)
                )
            ).scalars()
            names = [c.decision.candidate.title for c in cached
                     if kinds.get(c.wanted_item_id) == kind]  # fmt: skip
            names += list(grabbed)
        return list(dict.fromkeys(names))[:limit]

    async def plan(
        self, items: list[WantedItem], *, season_query: bool = False, whole: bool = False
    ) -> Plan:
        """Build a search for some wanted items of one title: a movie, one episode, or
        episodes of one season (``season_query``: ask indexers for the season, so packs
        come back too). ``whole``: episodes of any season, the show asked for (no season),
        so complete-series packs come back too."""
        if not items:
            raise ValueError("nothing to search for")
        title = await self.media.get_title(items[0].title_id)
        ids = {"tmdb": str(title.tmdb_id)} if title.tmdb_id else {}
        if title.imdb_id:
            ids["imdb"] = title.imdb_id
        by_key: dict[EpisodeKey, str] = {}
        if title.kind == "music":
            w = items[0]
            target = await self._album_target(title, w)
            query = SearchQuery("music", (f"{title.name} {target.album}",))
            by_key[(0, 0)] = w.id
        elif title.kind == "movie":
            w = items[0]
            # Only an acquired item is compared with its file: after a redownload the item
            # is missing and the kept file is just replaced.
            existing = await self.existing(w.id) if w.state == "acquired" else None
            target = movie_target(title, existing)
            query = SearchQuery("movie", (title.name,), year=title.year, ids=ids)
            by_key[(0, 0)] = w.id
        else:
            if title.tvdb_id:
                ids["tvdb"] = str(title.tvdb_id)
            rows = await self.media.episode_items(title.id, item_ids=[w.id for w in items])
            wanted_eps = []
            for season, ep, w in rows:
                existing = await self.existing(w.id) if w.state == "acquired" else None
                wanted_eps.append(
                    WantedEpisode(
                        season, ep.number, ep.absolute_number, ep.air_date, existing=existing
                    )
                )
                by_key[(season, ep.number)] = w.id
            if not wanted_eps:
                raise ProblemError(
                    422, "Validation Failed", "no episodes to search for", slug="validation"
                )
            seasons = await self.media.season_info(title.id)
            target = series_target(title, wanted_eps, seasons)
            first = wanted_eps[0]
            single = len(wanted_eps) == 1 and not season_query
            query = SearchQuery(
                "series",
                (title.name,),
                year=title.year,
                season=None if whole else first.season,
                episode=first.episode if single and not whole else None,
                air_date=first.air_date if single and _daily(title) else None,
                ids=ids,
            )
        cfg = self.config.current.search
        async with self.db.sessionmaker() as s:
            # an extra version's items are judged by its profile; the main version's by the
            # title's (one plan, one version: its items are always one version's)
            version = (
                await s.get(TitleVersion, items[0].version_id) if items[0].version_id else None
            )
            profile_id = version.profile_id if version is not None else title.profile_id
            blocked = await blocklist_keys(s, title.id)
            grabbed = [k for w in items for k in await grabbed_keys(s, w.id)]
            # what the same episodes' (or movie's) other versions grabbed is never grabbed
            # for this one: two versions are never the same release
            for w in await self._siblings(s, items):
                grabbed += await grabbed_keys(s, w.id)
        profile = to_spec(await self.profiles.get_profile(profile_id))
        # Download rules: Never / Must include reject; Prefer words and patterns score (as
        # formats for video, as a rank for music); the preferred protocol breaks ties
        rules_cfg = self.config.current.rules
        rules = compile_rules(rules_cfg, title.kind)
        extra, extra_scores = rules.formats() if title.kind != "music" else ([], {})
        # (and release scoring, TRaSH Guides', when it's on for the type)
        profile, formats = scored(profile, await self.profiles.format_specs(), rules_cfg,
                                  title.kind, extra, extra_scores)  # fmt: skip
        ctx = DecisionContext(
            profile=profile,
            formats=formats,
            blocklist=blocked,
            grabbed=grabbed,
            min_seeders=cfg.min_seeders,
            season_pack_share=cfg.season_pack_share,
            rules=rules.rules(),
            protocols=await self.protocols() if self.protocols else DecisionContext.protocols,
            prefer_protocol=rules_cfg.prefer_protocol,
            bonus=rules.bonus if title.kind == "music" and rules.prefer else None,
            # the title's own file sizes (its page); its profile has its type's
            size_allowance=title.size_allowance,
            check_size=not title.any_size,
            choose_by=rules_cfg.picks_by(),
        )
        return Plan(title.id, target, query, ctx, by_key)

    async def default_context(self, kind: str) -> DecisionContext | None:
        """How a release is judged for a new title of this type: its default quality list
        (Download rules), the Download rules' words, Fewest seeders and the download clients
        there are; nothing blocked or grabbed yet, any size (no runtime to judge it by).
        None: the type has no quality list. (Explore's Downloadable marks.)"""
        from fetchbox.modules.releases.rules import default_profile_id

        rules_cfg = self.config.current.rules
        profile_id = await default_profile_id(self.profiles, rules_cfg, kind)
        if profile_id is None:
            return None
        profile = to_spec(await self.profiles.get_profile(profile_id))
        rules = compile_rules(rules_cfg, kind)
        extra, extra_scores = rules.formats() if kind != "music" else ([], {})
        profile, formats = scored(profile, await self.profiles.format_specs(), rules_cfg,
                                  kind, extra, extra_scores)  # fmt: skip
        cfg = self.config.current.search
        return DecisionContext(
            profile=profile,
            formats=formats,
            min_seeders=cfg.min_seeders,
            season_pack_share=cfg.season_pack_share,
            rules=rules.rules(),
            protocols=await self.protocols() if self.protocols else DecisionContext.protocols,
            prefer_protocol=rules_cfg.prefer_protocol,
            bonus=rules.bonus if kind == "music" and rules.prefer else None,
            choose_by=rules_cfg.picks_by(),
        )

    async def _album_target(self, title: Title, w: WantedItem) -> Target:
        """An album: its name, the artist's other titles (to tell albums apart), and the
        wanted edition's length and track count (to judge sizes)."""
        from fetchbox.modules.media.models import Album, Track

        async with self.db.sessionmaker() as s:
            album = await s.get(Album, w.album_id) if w.album_id else None
            if album is None:
                raise ProblemError(422, "Validation Failed", "no album to search for",
                                   slug="validation")  # fmt: skip
            others = list(
                (
                    await s.execute(
                        select(Album.name).where(
                            Album.title_id == title.id,
                            Album.id != album.id,
                            Album.kind.in_(("album", "ep", "compilation", "live")),
                        )
                    )
                ).scalars()
            )
            lengths = list(
                (
                    await s.execute(select(Track.length_ms).where(Track.album_id == album.id))
                ).scalars()
            )
        if not lengths and self.album_tracks is not None:
            # no track list yet (an album not wanted: none picked in the background): its
            # standard edition's now, or a size can't be told (a 6 MB bonus track would pass
            # for the album, a 320 kbps MP3 couldn't be told by its size)
            try:
                await self.album_tracks(album.id)
            except Exception as exc:  # (MusicBrainz busy: judged without, as before)
                structlog.get_logger(__name__).info(
                    "releases.album_tracks_failed", album=album.id, error=str(exc)
                )
            async with self.db.sessionmaker() as s:
                ask = select(Track.length_ms).where(Track.album_id == album.id)
                lengths = list((await s.execute(ask)).scalars())
        existing = await self.existing(w.id) if w.state == "acquired" else None
        return Target(
            "music",
            (title.name,),
            year=album.release_date.year if album.release_date else None,
            existing=existing,
            album=album.name,
            album_kind=album.kind,
            other_albums=tuple(others),
            album_ms=sum(x or 0 for x in lengths) or None,
            album_tracks=len(lengths) or None,
        )

    async def _siblings(self, s: AsyncSession, items: list[WantedItem]) -> list[WantedItem]:
        """The other versions' items of these items' episodes (or movie)."""
        ids = [w.id for w in items]
        eps = [w.episode_id for w in items if w.episode_id]
        q = select(WantedItem).where(
            WantedItem.title_id == items[0].title_id,
            WantedItem.id.not_in(ids),
            WantedItem.album_id.is_(None),
            WantedItem.plugin_item_id.is_(None),
        )
        q = (
            q.where(WantedItem.episode_id.in_(eps))
            if eps
            else q.where(WantedItem.episode_id.is_(None))
        )
        return list((await s.execute(q)).scalars())

    async def existing(self, wanted_item_id: str) -> Existing | None:
        """The item's current file, as the decision engine compares upgrades against it."""
        q = (
            select(MediaFile)
            .join(MediaFileItem, MediaFileItem.media_file_id == MediaFile.id)
            .where(MediaFileItem.wanted_item_id == wanted_item_id)
            .order_by(MediaFile.imported_at.desc())
        )
        async with self.db.sessionmaker() as s:
            f = (await s.execute(q)).scalars().first()
        if f is None or not (f.quality or {}).get("name"):
            return None
        return Existing(
            quality=f.quality["name"],
            format_score=f.custom_format_score,
            revision=int(f.quality.get("revision") or 1),
            name=f.original_name,
        )

    async def run(
        self,
        items: list[WantedItem],
        *,
        mode: Mode,
        actor: Actor,
        season_query: bool = False,
        whole: bool = False,
        uploaded: Candidate | None = None,
    ) -> tuple[int, SearchOutcome, Plan]:
        """Search every enabled indexer. Returns (indexers asked, outcome, the plan).
        ``uploaded`` (Upload torrent): just that one judged, as a search would, no indexer
        asked."""
        plan = await self.plan(items, season_query=season_query, whole=whole)
        if uploaded is not None:
            return 0, SearchOutcome(decide_all([uploaded], plan.target, plan.ctx), [], []), plan
        sources = await self.sources.release_sources()
        q = plan.query
        what = plan.target.names[0]
        if q.kind == "series" and q.season is not None:
            what += f" S{q.season:02d}" + (f"E{q.episode:02d}" if q.episode is not None else "")
        subject = (
            Subject(type="wanted_item", id=items[0].id)
            if len(items) == 1
            else Subject(type="title", id=plan.title_id)
        )
        await self.bus.emit(
            "search.started", subject=subject, actor=actor, name=what,
            mode=mode, indexers=len(sources),
        )  # fmt: skip
        recheck = self.seed_check if self.config.current.search.live_seeders else None
        outcome = await search(sources, q, plan.target, plan.ctx, recheck=recheck)
        now = utcnow()
        for w in items:
            await self.media.mark_searched(w.id, now)
        await self.bus.emit(
            "search.completed",
            subject=subject,
            actor=actor,
            name=what,
            mode=mode,
            indexers=len(sources),
            results=len(outcome.decisions),
            accepted=sum(d.accepted for d in outcome.decisions),
            failed_indexers=[f.source_name for f in outcome.failures],
        )
        if all(w.state != "acquired" for w in items):  # missing: found but not taken?
            await self._refusals(items[0].title_id, what, outcome, plan)
        return len(sources), outcome, plan

    async def _refusals(self, title_id: str, what: str, outcome: SearchOutcome, plan: Plan) -> None:
        refused = [
            Refused(
                title=d.candidate.title,
                size=d.candidate.size,
                seeders=d.candidate.seeders,
                quality=d.quality,
                reasons=tuple(r.code for r in d.rejections),
                message=d.rejections[0].message if d.rejections else "",
                allowance_needed=(
                    round_up(n) if (n := allowance_needed(d, plan.target, plan.ctx)) else None
                ),
            )
            for d in outcome.decisions
            if not d.accepted
        ]
        accepted = sum(d.accepted for d in outcome.decisions)
        title = await self.media.get_title(title_id)
        await record(self.db, self.bus, title_id, title.name, summarize(what, refused, accepted))

    async def evaluate(
        self, items: list[WantedItem], candidates: list[Candidate]
    ) -> tuple[SearchOutcome, Plan]:
        """Decide on releases found some other way (an RSS feed) as a search would."""
        plan = await self.plan(items, season_query=True)
        decisions = decide_all(dedupe(candidates), plan.target, plan.ctx)
        return SearchOutcome(decisions, pick_releases(decisions, plan.target), []), plan

    def _cache(self, plan: Plan, outcome: SearchOutcome) -> list[str]:
        return [self.cache.put(plan.covered(d), d) for d in outcome.decisions]

    async def interactive(
        self, wanted_item_id: str, *, actor: Actor, uploaded: Candidate | None = None
    ) -> InteractiveResult:
        """One movie or one episode."""
        wanted = await self.media.get_wanted(wanted_item_id)
        n, outcome, plan = await self.run([wanted], mode="interactive", actor=actor,
                                          uploaded=uploaded)  # fmt: skip
        return InteractiveResult(wanted.id, n, outcome, self._cache(plan, outcome), plan.title_id)

    async def interactive_season(
        self, title_id: str, season: int, *, actor: Actor, version_id: str | None = None,
        uploaded: Candidate | None = None,
    ) -> InteractiveResult:  # fmt: skip
        """A whole season: packs and single episodes, judged against every episode of it
        ticked that isn't on disk yet (or all of those when every one is); the main
        version's, or an extra version's."""
        title = await self.media.get_title(title_id)
        if title.kind != "series":
            raise ProblemError(409, "Conflict", "only series have seasons", slug="conflict")
        rows = await self.media.episode_items(title_id, season=season, version_id=version_id)
        if not rows:
            raise NotFoundError("season", f"{title_id}/{season}")
        # the episodes ticked (none ticked: every one), of those the ones not here yet, else
        # all of them
        ticked = [w for _, _, w in rows if w.monitored] or [w for _, _, w in rows]
        items = [w for w in ticked if w.state != "acquired"] or ticked
        n, outcome, plan = await self.run(items, mode="interactive", actor=actor, season_query=True,
                                          uploaded=uploaded)  # fmt: skip
        return InteractiveResult(None, n, outcome, self._cache(plan, outcome), title_id, season)

    async def interactive_title(
        self, title_id: str, *, actor: Actor, version_id: str | None = None,
        uploaded: Candidate | None = None,
    ) -> InteractiveResult:  # fmt: skip
        """A title as a whole: a movie's one item; a series' every episode not on disk
        yet (or all of them when every one is), the show asked for, so complete-series
        and season packs come back."""
        title = await self.media.get_title(title_id)
        if title.kind == "movie":
            if version_id:
                async with self.db.sessionmaker() as s:
                    wid = await s.scalar(
                        select(WantedItem.id).where(WantedItem.version_id == version_id)
                    )
                if wid is None:
                    raise NotFoundError("version", version_id)
                return await self.interactive(wid, actor=actor, uploaded=uploaded)
            items = (await self.media.wanted_for([title_id])).get(title_id, [])
            if not items:
                raise NotFoundError("wanted item", title_id)
            return await self.interactive(items[0].id, actor=actor, uploaded=uploaded)
        if title.kind != "series":
            raise ProblemError(
                409, "Conflict", "only movies and series are searched as a whole", slug="conflict"
            )
        rows = await self.media.episode_items(title_id, version_id=version_id)
        if not rows:
            raise NotFoundError("episodes", title_id)
        items = [w for _, _, w in rows if w.state != "acquired"] or [w for _, _, w in rows]
        n, outcome, plan = await self.run(
            items, mode="interactive", actor=actor, season_query=True, whole=True,
            uploaded=uploaded,
        )  # fmt: skip
        return InteractiveResult(None, n, outcome, self._cache(plan, outcome), title_id, None)

    async def upload(
        self,
        *,
        torrent: bytes | None,
        magnet: str | None,
        actor: Actor,
        wanted_item_id: str | None = None,
        title_id: str | None = None,
        season: int | None = None,
        version_id: str | None = None,
    ) -> InteractiveResult:
        """Upload torrent: a .torrent file or a magnet link you give, judged for a movie, an
        episode, a season or a whole show (its version's) as Choose a release judges what the
        indexers found; downloaded like one of them when chosen."""
        from fetchbox.modules.releases.torrents import (
            TorrentError,
            keep,
            parse_magnet,
            parse_torrent,
        )

        try:
            t = parse_torrent(torrent) if torrent else parse_magnet(magnet or "")
        except TorrentError as exc:
            raise ProblemError(422, "Validation Failed", str(exc), slug="validation") from None
        url = await asyncio.to_thread(keep, self.uploads_dir, t) if t.data is not None else None
        c = Candidate(
            title=t.name,
            source_name="Uploaded",
            info_hash=t.info_hash,
            magnet_url=t.magnet,
            download_url=url,
            size=t.size,
            protocol="torrent",
            priority=0,
        )
        if wanted_item_id:
            return await self.interactive(wanted_item_id, actor=actor, uploaded=c)
        if title_id and season is not None:
            return await self.interactive_season(title_id, season, actor=actor,
                                                 version_id=version_id, uploaded=c)  # fmt: skip
        if title_id:
            return await self.interactive_title(title_id, actor=actor, version_id=version_id,
                                                uploaded=c)  # fmt: skip
        raise ProblemError(422, "Validation Failed", "give wanted_item_id, or title_id",
                           slug="validation")  # fmt: skip

    async def find_text(
        self, text: str, kind: str, categories: tuple[int, ...] = ()
    ) -> tuple[int, list[Candidate], list[SourceFailure]]:
        """Search every enabled indexer for any text, in a kind's categories: what they
        have, as it is (nothing decided: there's no title to judge it by)."""
        sources = await self.sources.release_sources()
        q = SearchQuery(kind=kind, terms=(text,), categories=categories)
        found, failures = await gather(sources, q)
        return len(sources), dedupe(found), failures

    def cached(self, release_id: str) -> CachedRelease | None:
        return self.cache.get(release_id)

    async def grab(
        self,
        release_id: str,
        *,
        wanted_item_ids: list[str] | None,
        reason: Reason,
        allow_rejected: bool,
        actor: Actor,
        songs: list[str] | None = None,
    ) -> tuple[Grab, bool]:
        """Grab a release from a recent search. A rejected release needs ``allow_rejected``:
        manual grabs may override the decision engine, but only on purpose."""
        hit = self.cache.get(release_id)
        if hit is None:
            raise ProblemError(
                410,
                "Gone",
                f"release {release_id!r} is unknown or expired (results are kept for an "
                "hour); search again",
                slug="release-expired",
            )
        d = hit.decision
        if d.rejections and not allow_rejected:
            raise ProblemError(
                422,
                "Release Rejected",
                "the decision engine rejected this release; send allow_rejected: true to "
                "grab it anyway",
                slug="release-rejected",
                errors=[
                    FieldError(field="body.release_id", message=r.message) for r in d.rejections
                ],
            )
        ids = wanted_item_ids or list(hit.wanted_item_ids) or [hit.wanted_item_id]
        return await self.grabs.grab(d, ids, reason=reason, actor=actor, songs=songs)
