"""Versions: extra copies of a movie or show in another quality profile, kept beside the
main one (Plex shows one title, with a choice of version).

The main version is the title's own profile; its wanted items have no version (every item
there was before versions). An extra version (``TitleVersion``) has its own wanted items,
one per episode it covers (or one for a movie), each searched, grabbed, upgraded and
replaced on its own, through the same pipeline: the version is decided when grabbing (the
item grabbed for), never guessed at import.

What a version covers: a movie; a whole show (its future episodes too); some seasons
(their future episodes too); or just some episodes. Adding covers more, removing less;
a version left covering nothing goes.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select

from fetchbox.core.db import Database
from fetchbox.core.errors import ConflictError, FieldError, NotFoundError, ProblemError
from fetchbox.core.events import Actor, EventBus, Subject
from fetchbox.modules.media.models import Episode, Season, Title, TitleVersion, WantedItem
from fetchbox.modules.profiles.qualities import BY_NAME
from fetchbox.modules.profiles.service import ProfilesService, to_spec

# a version's running time when TMDB has none: a typical movie's, a typical episode's
DEFAULT_MINUTES = {"movie": 120, "series": 45}


def _invalid(field: str, message: str) -> ProblemError:
    return ProblemError(
        422,
        "Validation Failed",
        slug="validation",
        errors=[FieldError(field=field, message=message)],
    )


@dataclass
class VersionInfo:
    """A title's version, the main one (``id`` None) or an extra one."""

    id: str | None
    profile_id: str
    profile_name: str
    resolution: str  # "2160p" (its "good enough" quality's), else the profile's name
    main: bool
    scope: str = "title"
    seasons: list[int] | None = None


def resolution_of(spec: Any, name: str) -> str:
    """A profile's resolution as people write it ("1080p"): its cutoff tier's best one."""
    tier = next((t for t in spec.ladder if t.name == spec.cutoff), spec.ladder[-1])
    res = [BY_NAME[q].resolution for q in tier.qualities if q in BY_NAME]
    best = max((r for r in res if r), default=None)
    if best:
        return f"{best}p"
    m = re.search(r"(\d{3,4})p", name)
    return m.group(0) if m else name


def allowed_qualities(spec: Any) -> set[str]:
    return {q for t in spec.ladder for q in t.qualities}


class VersionsService:
    # what's done before a version's items go (the app sets it: their downloads stopped)
    before_remove: Callable[[list[str], Actor], Awaitable[Any]] | None = None

    def __init__(self, db: Database, bus: EventBus, *, profiles: ProfilesService) -> None:
        self.db = db
        self.bus = bus
        self.profiles = profiles

    async def _info(self, profile_id: str, **kw: Any) -> VersionInfo:
        row = await self.profiles.get_profile(profile_id)
        spec = to_spec(row)
        return VersionInfo(
            profile_id=profile_id,
            profile_name=row.name,
            resolution=resolution_of(spec, row.name),
            **kw,
        )

    async def every(self, title_id: str) -> list[VersionInfo]:
        """The main version first, then the extra ones (oldest first)."""
        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None:
                raise NotFoundError("title", title_id)
            rows = list(
                (
                    await s.execute(
                        select(TitleVersion)
                        .where(TitleVersion.title_id == title_id)
                        .order_by(TitleVersion.created_at, TitleVersion.id)
                    )
                ).scalars()
            )
        out = [await self._info(title.profile_id, id=None, main=True)]
        for v in rows:
            out.append(
                await self._info(
                    v.profile_id, id=v.id, main=False, scope=v.scope, seasons=v.seasons
                )
            )
        return out

    async def items(self, title_id: str) -> list[WantedItem]:
        """Every extra version's wanted items of a title."""
        async with self.db.sessionmaker() as s:
            return list(
                (
                    await s.execute(
                        select(WantedItem).where(
                            WantedItem.title_id == title_id, WantedItem.version_id.is_not(None)
                        )
                    )
                ).scalars()
            )

    async def siblings(self, items: list[WantedItem]) -> list[WantedItem]:
        """The other versions' items of the same episodes (or movie): every version's but
        these items' own."""
        if not items:
            return []
        ids = {w.id for w in items}
        title_ids = {w.title_id for w in items}
        eps = {w.episode_id for w in items if w.episode_id}
        movie = any(
            w.episode_id is None and w.album_id is None and w.plugin_item_id is None for w in items
        )
        async with self.db.sessionmaker() as s:
            q = select(WantedItem).where(
                WantedItem.title_id.in_(title_ids), WantedItem.id.not_in(ids)
            )
            rows = list((await s.execute(q)).scalars())
        return [
            w
            for w in rows
            if (w.episode_id and w.episode_id in eps)
            or (movie and w.episode_id is None and w.album_id is None and w.plugin_item_id is None)
        ]

    async def _targets(
        self, s: Any, title: Title, season: int | None, item_ids: list[str] | None
    ) -> list[str | None]:
        """The episodes (ids) a version is added to or removed from: a movie's one (None),
        a show's every one, a season's, or the episodes of the given (main) items."""
        if title.kind == "movie":
            return [None]
        q = (
            select(Episode.id)
            .join(Season, Season.id == Episode.season_id)
            .where(Season.title_id == title.id)
        )
        if season is not None:
            q = q.where(Season.number == season)
        if item_ids:
            q = q.join(WantedItem, WantedItem.episode_id == Episode.id).where(
                WantedItem.id.in_(item_ids)
            )
        eps = list((await s.execute(q)).scalars())
        if season is not None and not eps and not item_ids:
            raise NotFoundError("season", f"{title.id}/{season}")
        if item_ids and not eps:
            raise _invalid("body.item_ids", "no episodes of this title")
        return list(dict.fromkeys(eps))

    async def add(
        self,
        title_id: str,
        profile_id: str,
        *,
        season: int | None = None,
        item_ids: list[str] | None = None,
        actor: Actor,
        search_after: Any = None,
    ) -> tuple[VersionInfo, list[str]]:
        """Add a version (or widen one the title has in that profile) to the whole title, a
        season or some episodes. Returns (the version, its new wanted items' ids): each is
        searched like any wanted item."""
        profile = await self.profiles.get_profile(profile_id)
        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None:
                raise NotFoundError("title", title_id)
            if title.kind not in ("movie", "series"):
                raise ConflictError("only movies and shows have versions")
            if (profile.kind or "movie") != title.kind:
                raise _invalid("body.profile_id", f"a {title.kind} profile is needed")
            if profile_id == title.profile_id:
                raise _invalid("body.profile_id", "that's the title's main version already")
            if season is not None and item_ids:
                raise _invalid("body", "give a season or episodes, not both")
            v = await s.scalar(
                select(TitleVersion).where(
                    TitleVersion.title_id == title_id, TitleVersion.profile_id == profile_id
                )
            )
            if v is None:
                v = TitleVersion(
                    title_id=title_id,
                    profile_id=profile_id,
                    scope="title"
                    if season is None and not item_ids
                    else ("seasons" if season is not None else "items"),
                    seasons=[season] if season is not None else None,
                )
                s.add(v)
                await s.flush()
            elif season is None and not item_ids:
                v.scope, v.seasons = "title", None
            elif season is not None and v.scope != "title":
                v.scope, v.seasons = "seasons", sorted({*(v.seasons or []), season})
            targets = await self._targets(s, title, season, item_ids)
            # each monitored as its episode (or the movie) is: Download and Monitored go
            # for every version
            main = {
                w.episode_id: w.monitored
                for w in (
                    await s.execute(
                        select(WantedItem).where(
                            WantedItem.title_id == title_id, WantedItem.version_id.is_(None)
                        )
                    )
                ).scalars()
            }
            have = {
                w.episode_id
                for w in (
                    await s.execute(select(WantedItem).where(WantedItem.version_id == v.id))
                ).scalars()
            }
            new: list[WantedItem] = []
            for ep in targets:
                if ep in have:
                    continue
                w = WantedItem(
                    title_id=title_id,
                    episode_id=ep,
                    version_id=v.id,
                    monitored=main.get(ep, True),
                    next_search_at=search_after,
                )
                s.add(w)
                new.append(w)
            await s.commit()
            new_ids = [w.id for w in new]
            info = await self._info(
                profile_id, id=v.id, main=False, scope=v.scope, seasons=v.seasons
            )
        await self.bus.emit(
            "title.version_added",
            subject=Subject(type="title", id=title_id),
            actor=actor,
            name=title.name,
            version=info.resolution,
            items=len(new_ids),
        )
        return info, new_ids

    async def remove(
        self,
        title_id: str,
        version_id: str,
        *,
        season: int | None = None,
        item_ids: list[str] | None = None,
        delete_files: bool,
        library: Any,
        actor: Actor,
    ) -> int:
        """Take a version off the whole title, a season or some episodes: their items go
        (and their files with them, to the recycle folder, if asked; kept, they stay on
        disk, no longer any row's). A version left covering nothing goes. Returns how many
        items went."""
        from fetchbox.modules.library.models import MediaFileItem

        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            v = await s.get(TitleVersion, version_id)
            if title is None:
                raise NotFoundError("title", title_id)
            if v is None or v.title_id != title_id:
                raise NotFoundError("version", version_id)
            whole = season is None and not item_ids
            targets = None if whole else set(await self._targets(s, title, season, item_ids))
            mine = [
                w
                for w in (
                    await s.execute(select(WantedItem).where(WantedItem.version_id == v.id))
                ).scalars()
                if targets is None or w.episode_id in targets
            ]
            busy = [w.id for w in mine if w.state in ("grabbed", "downloading", "importing")]
        # its downloads stop (their unfinished data deleted); one not added yet skips itself
        if busy and self.before_remove is not None:
            await self.before_remove(busy, actor)
        async with self.db.sessionmaker() as s:
            files = set(
                (
                    await s.execute(
                        select(MediaFileItem.media_file_id).where(
                            MediaFileItem.wanted_item_id.in_([w.id for w in mine])
                        )
                    )
                ).scalars()
            )
        for fid in files:
            if delete_files:
                await library.delete_file(fid, delete_from_disk=True, actor=actor)
        async with self.db.sessionmaker() as s:
            v = await s.get(TitleVersion, version_id)
            assert v is not None
            await s.execute(delete(WantedItem).where(WantedItem.id.in_([w.id for w in mine])))
            if season is not None and v.scope == "seasons":
                v.seasons = [n for n in (v.seasons or []) if n != season] or None
            elif season is not None and v.scope == "title":
                # the rest of the show keeps it (its future episodes too), not this season
                others = list(
                    (
                        await s.execute(
                            select(Season.number).where(
                                Season.title_id == title_id, Season.number != season
                            )
                        )
                    ).scalars()
                )
                v.scope, v.seasons = "seasons", sorted(others) or None
            left = await s.scalar(
                select(WantedItem.id).where(WantedItem.version_id == v.id).limit(1)
            )
            if whole or left is None:
                await s.delete(v)
            elif v.scope == "seasons" and not v.seasons:
                v.scope = "items"
            await s.commit()
        await self.bus.emit(
            "title.version_removed",
            subject=Subject(type="title", id=title_id),
            actor=actor,
            name=title.name,
            items=len(mine),
            deleted_files=len(files) if delete_files else 0,
        )
        return len(mine)

    async def estimate(
        self, title_id: str, *, season: int | None = None, item_ids: list[str] | None = None
    ) -> dict[str, int]:
        """Roughly how much space each other profile of the title's kind would take for the
        whole title, a season or some episodes: its "good enough" quality's ideal size for
        the running time. {profile id: bytes}."""
        from fetchbox.modules.profiles.models import QualityProfile

        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None:
                raise NotFoundError("title", title_id)
            n = len(await self._targets(s, title, season, item_ids))
            profiles = list(
                (
                    await s.execute(select(QualityProfile).where(QualityProfile.kind == title.kind))
                ).scalars()
            )
        minutes = int((title.meta or {}).get("runtime") or DEFAULT_MINUTES.get(title.kind, 60))
        out: dict[str, int] = {}
        for p in profiles:
            spec = to_spec(p)
            tier = next((t for t in spec.ladder if t.name == spec.cutoff), spec.ladder[-1])
            limit = spec.size_limit(tier.qualities[0])
            per_min = limit.preferred or limit.max or limit.min
            out[p.id] = int(per_min * 1_000_000 * minutes * n)
        return out
