"""Keeping a title only for a while: "until I've watched it" (movies and shows: each
episode on its own) or "for some days" (every kind). Kept for good is the default (no
TitleKeep).

Every 15 minutes: each kept title's items that have arrived are followed (ItemKeep). One
watched (on the chooser's own media server when they're linked to it, else by anyone) is
deleted a few days later (Settings > Library: 2 by default); one kept for days, that many
days after it arrived. A day before, the chooser is told (the bell, and email or ntfy when
they have them), with whether it's still sharing; Extend and Keep for good are one click on
its page. Then its files are deleted (to the recycle folder, as Delete does), the torrents
that are only its are removed with their data, and it's no longer wanted: the title stays,
the item marked watched and not kept.

Wording: Delete is files to the recycle folder; Remove (from the library) keeps the files.
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from fetchbox.core.db import Database, utcnow
from fetchbox.core.errors import ConflictError, FieldError, NotFoundError, ProblemError
from fetchbox.core.events import Actor, EventBus, Subject
from fetchbox.modules.media.models import Episode, ItemKeep, Season, Title, TitleKeep, WantedItem

log = structlog.get_logger(__name__)

JOB = "keep.tick"
EVERY = timedelta(minutes=15)
WARN_BEFORE = timedelta(days=1)  # "deleted tomorrow"
GRACE_DAYS = 2  # watched: deleted this many days later (Settings > Library)
WATCHED_KINDS = ("movie", "series")  # "until watched": what media servers can tell
MODES = ("forever", "watched", "days")
SYSTEM = Actor(type="system", id="keeping", name="keeping")

Notify = Callable[..., Awaitable[None]]


class TitleKeepIn(BaseModel):
    """How long a title is kept (adding it, or later on its page)."""

    mode: str = Field(description="forever (the default), watched (movies and shows: until "
                      "it's watched, each episode on its own), or days")  # fmt: skip
    days: int | None = Field(None, ge=1, le=365, description="days: how many, after it arrives")


NEEDS_SERVER = (
    "Until watched needs a media server (Plex, Jellyfin or Emby) to say it was "
    "watched: connect one in Settings > Media servers"
)


def _bad(field: str, message: str) -> ProblemError:
    return ProblemError(422, "Validation Failed", slug="validation",
                        errors=[FieldError(field=field, message=message)])  # fmt: skip


class KeepService:
    def __init__(
        self, db: Database, bus: EventBus, *, media: Any, library: Any, downloads: Any,
        integrations: Any, grace_days: Callable[[], int] = lambda: GRACE_DAYS,
        remove_when_deleted: Callable[[], bool] = lambda: True,
    ) -> None:  # fmt: skip
        self.db = db
        self.bus = bus
        self.media = media
        self.library = library
        self.downloads = downloads
        self.integrations = integrations
        self.grace_days = grace_days
        self.remove_when_deleted = remove_when_deleted
        self.notify: Notify | None = None  # (the requests' bell: set by the app)
        self.busy: Callable[[str], bool] = lambda _title_id: False  # (being saved now)

    def _grace(self) -> timedelta:
        return timedelta(days=max(1, int(self.grace_days() or GRACE_DAYS)))

    # ---- reading --------------------------------------------------------------------------

    async def get(self, title_id: str) -> dict[str, Any]:
        """How long the title is kept, and each item on its way (deleted ones too)."""
        await self.media.get_title(title_id)  # (404)
        async with self.db.sessionmaker() as s:
            tk = await s.get(TitleKeep, title_id)
            items = list(
                (await s.execute(select(ItemKeep).where(ItemKeep.title_id == title_id))).scalars()
            )
        return {
            "mode": tk.mode if tk else "forever",
            "days": tk.days if tk else None,
            "grace_days": self._grace().days,
            "watch_app": await self._app(),
            "items": [
                {"wanted_item_id": i.wanted_item_id, "arrived_at": i.arrived_at,
                 "watched_at": i.watched_at, "expires_at": i.expires_at,
                 "warned_at": i.warned_at, "deleted_at": i.deleted_at}
                for i in items
            ],
        }  # fmt: skip

    async def leaving(self) -> dict[str, datetime]:
        """Each title with something on its way to being deleted: when the first goes."""
        async with self.db.sessionmaker() as s:
            rows = await s.execute(
                select(ItemKeep.title_id, ItemKeep.expires_at).where(
                    ItemKeep.deleted_at.is_(None), ItemKeep.expires_at.is_not(None)
                )
            )
            out: dict[str, datetime] = {}
            for tid, when in rows:
                if when is not None and (tid not in out or when < out[tid]):
                    out[tid] = when
        return out

    async def not_kept(self) -> dict[str, bool]:
        """Titles whose files watch-once has deleted, every one (none left in the library):
        title -> whether it was watched (else its days were up)."""
        async with self.db.sessionmaker() as s:
            rows = list(
                (
                    await s.execute(
                        select(ItemKeep.title_id, ItemKeep.deleted_at, ItemKeep.watched_at)
                    )
                ).all()
            )
            here = set(
                (
                    await s.execute(
                        select(WantedItem.title_id).where(
                            WantedItem.title_id.in_({t for t, _, _ in rows}),
                            WantedItem.state == "acquired",
                        )
                    )
                ).scalars()
            )
        out: dict[str, bool] = {}
        pending: set[str] = set()
        for tid, deleted, watched in rows:
            if deleted is None:
                pending.add(tid)
            else:
                out[tid] = out.get(tid, False) or watched is not None
        return {t: w for t, w in out.items() if t not in pending and t not in here}

    # ---- choosing --------------------------------------------------------------------------

    async def choose(
        self, title_id: str, mode: str, days: int | None, *, user_id: str | None, actor: Actor
    ) -> dict[str, Any]:
        """Kept for good, until watched, or for ``days``. Items on their way are timed
        again by the new choice; ones already deleted stay as they are."""
        title = await self.media.get_title(title_id)
        if mode not in MODES:
            raise _bad("body.mode", "forever, watched or days")
        if mode == "watched" and title.kind not in WATCHED_KINDS:
            raise _bad("body.mode", "only movies and shows can be kept until watched")
        if mode == "days" and (days is None or not 1 <= days <= 365):
            raise _bad("body.days", "a number of days, 1 to 365")
        if mode == "watched" and not await self._app():
            # nothing could say it was watched (one chosen while there was: stays)
            async with self.db.sessionmaker() as s:
                was = await s.get(TitleKeep, title_id)
            if was is None or was.mode != "watched":
                raise _bad("body.mode", NEEDS_SERVER)
        async with self.db.sessionmaker() as s:
            tk = await s.get(TitleKeep, title_id)
            if mode == "forever":
                if tk is not None:
                    await s.delete(tk)
                await s.execute(
                    delete(ItemKeep).where(
                        ItemKeep.title_id == title_id, ItemKeep.deleted_at.is_(None)
                    )
                )
            else:
                if tk is None:
                    tk = TitleKeep(title_id=title_id, mode=mode)
                    s.add(tk)
                tk.mode, tk.days = mode, days if mode == "days" else None
                tk.user_id = user_id or tk.user_id
                for ik in (
                    await s.execute(
                        select(ItemKeep).where(
                            ItemKeep.title_id == title_id, ItemKeep.deleted_at.is_(None)
                        )
                    )
                ).scalars():
                    ik.expires_at = self._deadline(tk, ik)
                    ik.warned_at = None
            await s.commit()
        await self.bus.emit("title.keep", subject=Subject(type="title", id=title_id),
                            actor=actor, name=title.name, mode=mode, days=days)  # fmt: skip
        return await self.get(title_id)

    def _deadline(self, tk: TitleKeep, ik: ItemKeep) -> datetime | None:
        if tk.mode == "days":
            return ik.arrived_at + timedelta(days=tk.days or 1)
        if tk.mode == "watched" and ik.watched_at is not None:
            return ik.watched_at + self._grace()
        return None

    async def extend(
        self, title_id: str, days: int, item_ids: Iterable[str] | None = None
    ) -> dict[str, Any]:
        """Its items on their way kept ``days`` longer (from now, if they were due)."""
        if not 1 <= days <= 365:
            raise _bad("body.days", "a number of days, 1 to 365")
        await self.media.get_title(title_id)
        now = utcnow()
        async with self.db.sessionmaker() as s:
            for ik in await self._due(s, title_id, item_ids):
                base = max(ik.expires_at or now, now)
                ik.expires_at, ik.warned_at = base + timedelta(days=days), None
            await s.commit()
        return await self.get(title_id)

    async def delete_now(
        self, title_id: str, item_ids: Iterable[str] | None = None, *, actor: Actor
    ) -> dict[str, Any]:
        """Its items on their way deleted now (or these of them)."""
        title = await self.media.get_title(title_id)
        async with self.db.sessionmaker() as s:
            if await s.get(TitleKeep, title_id) is None:
                raise ConflictError(f"{title.name} is kept for good")
            due = await self._due(s, title_id, item_ids, any_time=True)
        if due:
            await self._expire(title, due, actor=actor)
        return await self.get(title_id)

    async def _due(
        self, s: Any, title_id: str, item_ids: Iterable[str] | None, *, any_time: bool = False
    ) -> list[ItemKeep]:
        q = select(ItemKeep).where(ItemKeep.title_id == title_id, ItemKeep.deleted_at.is_(None))
        if not any_time:
            q = q.where(ItemKeep.expires_at.is_not(None))
        if item_ids is not None:  # (and their other versions: one clock for them all)
            q = q.where(ItemKeep.wanted_item_id.in_(await self._with_versions(s, item_ids)))
        return list((await s.execute(q)).scalars())

    @staticmethod
    async def _with_versions(s: Any, item_ids: Iterable[str]) -> list[str]:
        """These items and their other versions' (the same episode, or movie)."""
        ids = list(item_ids)
        rows = list((await s.execute(select(WantedItem).where(WantedItem.id.in_(ids)))).scalars())
        out = set(ids)
        for w in rows:
            if w.album_id is not None or w.plugin_item_id is not None:
                continue
            same = select(WantedItem.id).where(WantedItem.title_id == w.title_id)
            same = same.where(
                WantedItem.episode_id == w.episode_id
                if w.episode_id is not None
                else WantedItem.episode_id.is_(None)
            )
            out |= set((await s.execute(same)).scalars())
        return list(out)

    # ---- every 15 minutes -----------------------------------------------------------------

    async def tick(self) -> dict[str, int]:
        """Arrived, watched, deleted tomorrow, deleted: each kept title moved along."""
        counts = {"arrived": 0, "watched": 0, "warned": 0, "deleted": 0}
        await self._back()
        async with self.db.sessionmaker() as s:
            keeps = list((await s.execute(select(TitleKeep))).scalars())
        for tk in keeps:
            try:
                await self._tick_title(tk, counts)
            except NotFoundError:
                continue
            except Exception as exc:  # one title's trouble doesn't stop the others
                log.warning("keep.tick_failed", title=tk.title_id, error=str(exc))
        return counts

    async def _back(self) -> None:
        """Items deleted once and here again (wanted again, downloaded: in the library
        again): no longer "not kept"; followed afresh, as their title's keep says. (One
        whose file stays for another item, a double episode's, isn't back.)"""
        async with self.db.sessionmaker() as s:
            await s.execute(
                delete(ItemKeep).where(
                    ItemKeep.deleted_at.is_not(None),
                    ItemKeep.wanted_item_id.in_(
                        select(WantedItem.id).where(WantedItem.state == "acquired")
                    ),
                )
            )
            await s.commit()

    async def _tick_title(self, tk: TitleKeep, counts: dict[str, int]) -> None:
        if self.busy(tk.title_id):  # someone's saving it to their device: next time
            return
        title = await self.media.get_title(tk.title_id)
        now = utcnow()
        async with self.db.sessionmaker() as s:
            here = list(
                (
                    await s.execute(
                        select(WantedItem).where(
                            WantedItem.title_id == title.id, WantedItem.state == "acquired"
                        )
                    )
                ).scalars()
            )
            have = {
                i.wanted_item_id: i
                for i in (
                    await s.execute(select(ItemKeep).where(ItemKeep.title_id == title.id))
                ).scalars()
            }

            # one clock per episode (or movie) for all its versions: a version arriving
            # later takes the clock of the first one here (albums, items: their own)
            def key(w: WantedItem) -> str | None:
                if w.album_id is not None or w.plugin_item_id is not None:
                    return None
                return w.episode_id or "movie"

            first: dict[str, ItemKeep] = {}
            for w in here:
                ik0, k = have.get(w.id), key(w)
                # (one deleted already too: a version arriving after it goes as well)
                if (ik0 is not None and k is not None
                        and (k not in first or ik0.arrived_at < first[k].arrived_at)):  # fmt: skip
                    first[k] = ik0
            for w in here:  # arrived: followed from now
                if w.id not in have:
                    k = key(w)
                    lead = first.get(k) if k is not None else None
                    ik = ItemKeep(wanted_item_id=w.id, title_id=title.id,
                                  arrived_at=lead.arrived_at if lead else now)  # fmt: skip
                    if lead is not None:
                        ik.watched_at, ik.warned_at = lead.watched_at, lead.warned_at
                        ik.expires_at = lead.expires_at  # (extended with it, too)
                    else:
                        ik.expires_at = self._deadline(tk, ik)
                    s.add(ik)
                    have[w.id] = ik
                    counts["arrived"] += 1
            await s.commit()
        if tk.mode == "watched":
            counts["watched"] += await self._watched(tk, title)
        async with self.db.sessionmaker() as s:
            on_way = list(
                (
                    await s.execute(
                        select(ItemKeep).where(
                            ItemKeep.title_id == title.id,
                            ItemKeep.deleted_at.is_(None),
                            ItemKeep.expires_at.is_not(None),
                        )
                    )
                ).scalars()
            )
        due = [i for i in on_way if i.expires_at is not None and i.expires_at <= now]
        soon = [i for i in on_way if i not in due and i.expires_at is not None
                and i.expires_at - now <= WARN_BEFORE and i.warned_at is None]  # fmt: skip
        if soon:
            await self._warn(tk, title, soon)
            counts["warned"] += len(soon)
        if due:
            remove = bool(self.remove_when_deleted())  # (Settings > Library)
            counts["deleted"] += await self._expire(
                title, due, actor=SYSTEM, user_id=tk.user_id, remove=remove
            )

    async def _who(self, user_id: str | None) -> Any:
        if not user_id:
            return None
        from fetchbox.modules.auth.models import AppUser

        async with self.db.sessionmaker() as s:
            return await s.get(AppUser, user_id)

    @staticmethod
    def _guids(t: Title) -> list[str]:
        return [g for g in (
            t.tmdb_id and f"tmdb://{t.tmdb_id}", t.imdb_id and f"imdb://{t.imdb_id}",
            t.tvdb_id and f"tvdb://{t.tvdb_id}") if g]  # fmt: skip

    async def _watched(self, tk: TitleKeep, title: Title) -> int:
        """Items not watched yet, asked about: the chooser's own watching when they're
        linked to a media server, else anyone's. Watched ones get their deadline."""
        async with self.db.sessionmaker() as s:
            waiting = list(
                (
                    await s.execute(
                        select(ItemKeep).where(
                            ItemKeep.title_id == title.id,
                            ItemKeep.deleted_at.is_(None),
                            ItemKeep.watched_at.is_(None),
                        )
                    )
                ).scalars()
            )
        if not waiting:
            return 0
        user = await self._who(tk.user_id)
        linked = bool(user is not None and user.media_kind and user.media_user_id)
        who: dict[str, Any] = (
            {"media_kind": user.media_kind, "user_id": user.media_user_id,
             "user_name": user.media_user_name or user.username}
            if linked else {}
        )  # fmt: skip
        when: dict[str, datetime] = {}  # wanted item -> watched
        if title.kind == "movie":
            if linked:
                seen = await self.integrations.watched(
                    "movie", self._guids(title), title.name, title.year, **who
                )
            else:
                seen = await self.integrations.last_watched(
                    "movie", self._guids(title), title.name, title.year
                )
            if seen is not None:
                when = {i.wanted_item_id: seen for i in waiting}
        elif title.kind == "series":
            eps = await self.integrations.watched_episodes(
                self._guids(title), title.name, title.year, **who
            )
            if eps:
                where = await self._episodes([i.wanted_item_id for i in waiting])
                when = {wid: eps[se] for wid, se in where.items() if se in eps}
        if not when:
            return 0
        async with self.db.sessionmaker() as s:
            for wid, seen in when.items():
                ik = await s.get(ItemKeep, wid)
                if ik is not None and ik.watched_at is None:
                    ik.watched_at = seen
                    ik.expires_at = self._deadline(tk, ik)
            await s.commit()
        return len(when)

    async def _episodes(self, wanted_ids: list[str]) -> dict[str, str]:
        """Wanted items' episodes: wanted item -> "season:episode"."""
        async with self.db.sessionmaker() as s:
            rows = await s.execute(
                select(WantedItem.id, Season.number, Episode.number)
                .join(Episode, Episode.id == WantedItem.episode_id)
                .join(Season, Season.id == Episode.season_id)
                .where(WantedItem.id.in_(wanted_ids))
            )
            return {wid: f"{sn}:{en}" for wid, sn, en in rows}

    async def _sharing(self, wanted_ids: list[str]) -> list[Any]:
        """The downloads of these items still sharing (seeding)."""
        from fetchbox.modules.downloads.models import Download
        from fetchbox.modules.releases.models import GrabItem

        async with self.db.sessionmaker() as s:
            return list(
                (
                    await s.execute(
                        select(Download)
                        .join(GrabItem, GrabItem.grab_id == Download.grab_id)
                        .where(
                            GrabItem.wanted_item_id.in_(wanted_ids),
                            Download.status == "completed",
                            Download.removed_at.is_(None),
                            Download.seeded_at.is_(None),
                        )
                    )
                )
                .scalars()
                .unique()
            )

    async def _warn(self, tk: TitleKeep, title: Title, soon: list[ItemKeep]) -> None:
        now = utcnow()
        async with self.db.sessionmaker() as s:
            for ik in soon:
                row = await s.get(ItemKeep, ik.wanted_item_id)
                if row is not None:
                    row.warned_at = now
            await s.commit()
        what = title.name
        if title.kind == "series":
            where = await self._episodes([i.wanted_item_id for i in soon])
            n = len(set(where.values())) or len(soon)  # (episodes, not their versions)
            if n > 1:
                what = f"{n} episodes of {title.name}"
            elif where:
                sn, en = next(iter(where.values())).split(":")
                what = f"{title.name} S{int(sn):02d}E{int(en):02d}"
        app = await self._app()
        text = f"{what} will be deleted tomorrow" + (f", from {app} too" if app else "")
        sharing = await self._sharing([i.wanted_item_id for i in soon])
        if sharing:
            ratio = max((d.ratio or 0.0) for d in sharing)
            text += f"; it's still sharing (ratio {ratio:.1f}): deleting stops that"
        await self._tell(tk.user_id, "keep_leaving", text, title)

    async def can_watch(self, mode: str) -> None:
        """Before adding a title kept ``mode``: until watched needs a media server."""
        if mode == "watched" and not await self._app():
            raise _bad("body.keep.mode", NEEDS_SERVER)

    async def _app(self) -> str:
        """The media server's app (Plex, Jellyfin, Emby), or "" (none connected)."""
        try:
            return str((await self.integrations.media_server())[1] or "")
        except Exception:
            return ""

    async def _tell(self, user_id: str | None, kind: str, text: str, title: Title) -> None:
        if self.notify is None:
            return
        ids = [user_id] if user_id else []
        if not ids:  # (chosen by an API key: the admins are told)
            from fetchbox.modules.auth.models import AppUser

            async with self.db.sessionmaker() as s:
                ids = list(
                    (
                        await s.execute(
                            select(AppUser.id).where(
                                AppUser.role == "admin", AppUser.enabled.is_(True)
                            )
                        )
                    ).scalars()
                )
        try:
            await self.notify(ids, kind, text, title_id=title.id,
                              poster_url=(title.meta or {}).get("poster_url"))  # fmt: skip
        except Exception as exc:
            log.warning("keep.notice_failed", title=title.id, error=str(exc))

    async def _finished(self, title: Title) -> bool:
        """Nothing more to come of it: a movie; a show that has ended with none of it here
        and none of it wanted (one still running stays, for its new episodes)."""
        if title.kind == "movie":
            return True
        if title.kind != "series" or not (title.meta or {}).get("ended"):
            return False
        async with self.db.sessionmaker() as s:
            left = (
                await s.execute(
                    select(WantedItem.id)
                    .where(
                        WantedItem.title_id == title.id,
                        (WantedItem.state == "acquired") | WantedItem.monitored.is_(True),
                    )
                    .limit(1)
                )
            ).first()
        return left is None

    async def _expire(
        self,
        title: Title,
        items: list[ItemKeep],
        *,
        actor: Actor,
        user_id: str | None = None,
        remove: bool = False,
    ) -> int:
        """These items deleted: their files to the recycle folder, the downloads that are
        only theirs removed with their data, no longer wanted. A file shared with an item
        that stays (a double episode) is kept until that one goes too. ``remove`` (time up,
        Settings > Library): a movie, or an ended show with nothing left, then leaves the
        library too."""  # fmt: skip
        from fetchbox.modules.library.models import MediaFileItem

        going = {i.wanted_item_id for i in items}
        async with self.db.sessionmaker() as s:
            gone = set(
                (
                    await s.execute(
                        select(ItemKeep.wanted_item_id).where(
                            ItemKeep.title_id == title.id, ItemKeep.deleted_at.is_not(None)
                        )
                    )
                ).scalars()
            )
            links = list(
                (
                    await s.execute(
                        select(MediaFileItem.media_file_id, MediaFileItem.wanted_item_id).where(
                            MediaFileItem.media_file_id.in_(
                                select(MediaFileItem.media_file_id).where(
                                    MediaFileItem.wanted_item_id.in_(going)
                                )
                            )
                        )
                    )
                ).all()
            )
        by_file: dict[str, set[str]] = {}
        for fid, wid in links:
            by_file.setdefault(fid, set()).add(wid)
        done = going | gone
        for fid, wids in by_file.items():
            if not wids <= done:
                continue  # (shared with an item that stays)
            try:
                await self.library.delete_file(fid, delete_from_disk=True, actor=actor)
            except NotFoundError:
                continue
            except ConflictError as exc:  # couldn't delete it: tried again next time
                log.warning("keep.delete_failed", title=title.id, file=fid, error=str(exc))
                return 0
        await self._remove_downloads(going, done, actor)
        for wid in going:
            try:
                await self.media.update_wanted(wid, monitored=False, if_match=None, actor=actor)
            except NotFoundError:
                continue
        now = utcnow()
        async with self.db.sessionmaker() as s:
            for wid in going:
                row = await s.get(ItemKeep, wid)
                if row is not None:
                    row.deleted_at = now
            # not in the library any more (Delete leaves an item as it was: here, its files
            # gone): its status, counts and Library's filters say so
            await s.execute(
                update(WantedItem)
                .where(WantedItem.id.in_(going))
                .values(state="missing", next_search_at=None)
                .execution_options(synchronize_session=False)
            )
            await s.commit()
        removing = remove and await self._finished(title)
        n = len(set((await self._episodes(list(going))).values())) or len(going)  # (episodes)
        if removing:
            text = f"{title.name} was deleted (not kept) and removed from your library"
        elif title.kind == "series" and n > 1:
            text = f"{n} episodes of {title.name} were deleted (watched, not kept)"
        elif title.kind == "series":
            where = await self._episodes(list(going))
            se = next(iter(where.values()), "")
            label = f" S{int(se.split(':')[0]):02d}E{int(se.split(':')[1]):02d}" if se else ""
            text = f"{title.name}{label} was deleted (not kept)"
        else:
            text = f"{title.name} was deleted (not kept)"
        app = await self._app()  # (its folder rescanned there: the media server drops it)
        text += "; its files are in the recycle folder" + (f", and {app} drops it" if app else "")
        await self._tell(user_id, "keep_deleted", text, title)
        await self.bus.emit("title.keep_deleted", subject=Subject(type="title", id=title.id),
                            actor=actor, name=title.name, items=len(going))  # fmt: skip
        if removing:
            with contextlib.suppress(NotFoundError):
                await self.media.delete_title(title.id, if_match=None, actor=actor)
        return len(going)

    async def _remove_downloads(self, going: set[str], done: set[str], actor: Actor) -> None:
        """The downloads of these items that are only of items deleted: removed, with what
        they downloaded (a season pack with episodes that stay: kept)."""
        from fetchbox.modules.downloads.models import Download
        from fetchbox.modules.releases.models import GrabItem

        async with self.db.sessionmaker() as s:
            rows = list(
                (
                    await s.execute(
                        select(Download.id, Download.grab_id)
                        .join(GrabItem, GrabItem.grab_id == Download.grab_id)
                        .where(GrabItem.wanted_item_id.in_(going), Download.removed_at.is_(None))
                    )
                ).all()
            )
            grabs = {g for _, g in rows}
            covers: dict[str, set[str]] = {}
            for gid, wid in (
                await s.execute(
                    select(GrabItem.grab_id, GrabItem.wanted_item_id).where(
                        GrabItem.grab_id.in_(grabs)
                    )
                )
            ).all():
                covers.setdefault(gid, set()).add(wid)
        for did, gid in {(d, g) for d, g in rows}:
            if not covers.get(gid, set()) <= done:
                continue
            try:
                await self.downloads.remove(did, delete_data=True, blocklist=False, actor=actor)
            except Exception as exc:  # (its client unreachable: the files are deleted anyway)
                log.info("keep.download_remove_failed", download=did, error=str(exc))
