"""Saving files to your device (Can save files): a copy of a movie, an episode or an album
from the library, for someone who watches on their own player instead of the media server.

- What can be saved: anything in the library's folders (every version, each episode, an
  album as one zip), and the subtitle files beside a video.
- A Save link is only that person's, and works for a day (a new one each time they press
  Save). It stops working at once when Can save files is turned off, or they're switched
  off.
- A dropped file picks up where it left off (byte ranges; an album's zip, made as it
  goes out, starts again); it counts as saved only
  once every byte of it has gone out, over however many tries.
- Two at once per person, so one person can't use up the whole upload.
- Files are streamed from disk (never read whole into memory). On Windows they're opened
  so that an upgrade or a cleanup can still replace or remove them mid-save.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import queue
import secrets
import sys
import threading
import time
import zipfile
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import IO, Any

import structlog
from sqlalchemy import select

from fetchbox.core.db import Database, utcnow
from fetchbox.core.errors import ConflictError, NotFoundError, ProblemError
from fetchbox.core.events import Actor, EventBus, Subject
from fetchbox.core.ids import new_id
from fetchbox.modules.auth.models import AppUser
from fetchbox.modules.media_requests.models import FileSave, MediaRequest

log = structlog.get_logger(__name__)

LINK_TTL = timedelta(days=1)
AT_ONCE = 2  # saves running at once, per person
CHUNK = 1024 * 1024
# a save that sent nothing for this long isn't counted any more (one that never got going,
# say: the person's limit and the title's "being saved" never stay stuck)
STALE = 10 * 60.0
SUBTITLES = (".srt", ".ass", ".ssa", ".vtt", ".sub", ".idx", ".sup")


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def can_save(user: AppUser) -> bool:
    return user.enabled and (user.role == "admin" or bool(user.can_save))


def open_shared(path: str) -> IO[bytes]:
    """Open to read, letting others rename or delete it meanwhile (Windows locks a file
    that's open; elsewhere that's how files always behave)."""
    if sys.platform == "win32":
        import _winapi
        import msvcrt

        share = 0x1 | 0x2 | 0x4  # FILE_SHARE_READ | WRITE | DELETE
        handle = _winapi.CreateFile(path, _winapi.GENERIC_READ, share, 0,
                                    _winapi.OPEN_EXISTING, 0x08000000, 0)  # fmt: skip
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        return os.fdopen(fd, "rb")
    return open(path, "rb")


def merge(spans: list[list[int]], start: int, end: int) -> list[list[int]]:
    """Byte spans sent, with [start, end) added, overlapping ones joined."""
    out: list[list[int]] = []
    for a, b in sorted([*spans, [start, end]]):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def covers(spans: list[list[int]], size: int) -> bool:
    return size >= 0 and bool(spans) and spans[0][0] <= 0 and spans[0][1] >= size


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """``Range: bytes=a-b`` (one range) as [start, end); None: the whole file. Raises
    ValueError when it can't be satisfied."""
    if not header or not header.startswith("bytes=") or "," in header:
        return None
    a, _, b = header[6:].strip().partition("-")
    if not a:  # the last b bytes
        n = int(b)
        if n <= 0:
            raise ValueError
        return max(0, size - n), size
    start = int(a)
    end = min(size, int(b) + 1) if b else size
    if start >= size or end <= start:
        raise ValueError
    return start, end


@dataclass
class Savable:
    """One thing to save: a file (or an album), how it's called, and its subtitles."""

    target: str  # file, album
    id: str
    label: str  # "2160p", "S01E02 · 1080p", an album's name
    name: str  # the name it's saved as
    size: int
    group: str = ""  # "Season 1", an album's name: for listing
    subs: list[dict[str, Any]] = field(default_factory=list)  # {suffix, size, name}
    mbid: str | None = None  # an album's MusicBrainz id


class SaveService:
    def __init__(self, db: Database, bus: EventBus) -> None:
        self.db = db
        self.bus = bus
        self._going: list[dict[str, Any]] = []  # saves under way, each with when it last sent
        self._tasks: set[asyncio.Task[Any]] = set()
        self.on_saved: Callable[[AppUser, str], Any] | None = None  # (user, title id)

    # ---- what there is to save ----------------------------------------------------------

    async def _paths(self, file_ids: list[str]) -> dict[str, tuple[str, int]]:
        from fetchbox.modules.library.models import MediaFile
        from fetchbox.modules.storage.models import Destination

        if not file_ids:
            return {}
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(MediaFile.id, MediaFile.relative_path, MediaFile.size, Destination.path)
                    .join(Destination, Destination.id == MediaFile.destination_id)
                    .where(MediaFile.id.in_(file_ids))
                )
            ).all()
        return {fid: (str(Path(root) / rel), int(size or 0)) for fid, rel, size, root in rows}

    async def path_of(self, file_id: str) -> tuple[str, int]:
        got = (await self._paths([file_id])).get(file_id)
        if got is None:
            raise NotFoundError("file", file_id)
        return got

    @staticmethod
    def _subs(path: str) -> list[dict[str, Any]]:
        """Subtitle files beside a video: <its name without extension>.<anything>.srt."""
        p = Path(path)
        try:
            near = list(p.parent.iterdir())
        except OSError:
            return []
        out = []
        for f in sorted(near):
            if (f.name.startswith(p.stem + ".") and f.suffix.lower() in SUBTITLES
                    and f.is_file()):  # fmt: skip
                with contextlib.suppress(OSError):
                    out.append({"suffix": f.name[len(p.stem) + 1 :], "size": f.stat().st_size,
                                "name": f.name})  # fmt: skip
        return out

    async def files(self, title_id: str) -> list[Savable]:
        """What of a title can be saved: each version of the movie, each episode's, each
        album (one zip)."""
        from fetchbox.modules.library.models import MediaFile, MediaFileItem
        from fetchbox.modules.media.models import Album, Episode, Season, Title, WantedItem

        async with self.db.sessionmaker() as s:
            title = await s.get(Title, title_id)
            if title is None:
                raise NotFoundError("title", title_id)
            rows = (
                await s.execute(
                    select(MediaFile.id, MediaFile.quality, MediaFile.track_id,
                           WantedItem.episode_id, WantedItem.album_id)
                    .join(MediaFileItem, MediaFileItem.media_file_id == MediaFile.id)
                    .join(WantedItem, WantedItem.id == MediaFileItem.wanted_item_id)
                    .where(WantedItem.title_id == title_id)
                )
            ).all()  # fmt: skip
            eps: dict[str, tuple[int, int]] = {}
            ep_ids = {r[3] for r in rows if r[3]}
            if ep_ids:
                for eid, num, season in (
                    await s.execute(
                        select(Episode.id, Episode.number, Season.number)
                        .join(Season, Season.id == Episode.season_id)
                        .where(Episode.id.in_(ep_ids))
                    )
                ).all():
                    eps[eid] = (int(season or 0), int(num or 0))
            albums: dict[str, tuple[str, str]] = {}
            album_ids = {r[4] for r in rows if r[4]}
            if album_ids:
                for aid, name, mbid in (
                    await s.execute(
                        select(Album.id, Album.name, Album.mbid).where(Album.id.in_(album_ids))
                    )
                ).all():
                    albums[aid] = (name, mbid)
        paths = await self._paths(list({r[0] for r in rows}))
        out: list[Savable] = []
        by_album: dict[str, int] = {}
        seen: set[str] = set()
        for fid, quality, _track, ep, album in rows:
            if fid in seen or fid not in paths:
                continue
            seen.add(fid)
            path, size = paths[fid]
            res = str((quality or {}).get("resolution") or "").strip()
            res = f"{res}p" if res.isdigit() else res
            if album:
                by_album[album] = by_album.get(album, 0) + size
                continue
            if ep and ep in eps:
                sn, en = eps[ep]
                label = f"S{sn:02d}E{en:02d}" + (f" · {res}" if res else "")
                group = f"Season {sn}" if sn else "Specials"
            else:
                label, group = res or Path(path).suffix.lstrip(".").upper(), ""
            out.append(Savable(target="file", id=fid, label=label, name=Path(path).name,
                               size=size, group=group,
                               subs=await asyncio.to_thread(self._subs, path)))  # fmt: skip
        for aid, size in by_album.items():
            name, mbid = albums.get(aid, ("Album", ""))
            safe = "".join(c for c in f"{title.name} - {name}" if c not in '\\/:*?"<>|')
            out.append(Savable(target="album", id=aid, label=name, name=f"{safe}.zip",
                               size=size, group=name, mbid=mbid))  # fmt: skip
        out.sort(key=lambda x: (x.group, x.label))
        return out

    async def saved(self, user_id: str, title_id: str) -> dict[tuple[str, str, str], Any]:
        """What of a title they've saved all of: (target, id, part) -> when."""
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(FileSave.target, FileSave.target_id, FileSave.part, FileSave.done_at)
                    .where(FileSave.user_id == user_id, FileSave.title_id == title_id,
                           FileSave.done_at.is_not(None))
                )
            ).all()  # fmt: skip
        return {(t, i, p or ""): d for t, i, p, d in rows}

    async def _album_tracks(self, album_id: str) -> list[tuple[str, str]]:
        """An album's track files: (path on disk, name inside the zip)."""
        from fetchbox.modules.library.models import MediaFile, MediaFileItem
        from fetchbox.modules.media.models import WantedItem

        async with self.db.sessionmaker() as s:
            ids = list(
                (
                    await s.execute(
                        select(MediaFile.id)
                        .join(MediaFileItem, MediaFileItem.media_file_id == MediaFile.id)
                        .join(WantedItem, WantedItem.id == MediaFileItem.wanted_item_id)
                        .where(WantedItem.album_id == album_id)
                    )
                ).scalars()
            )
        paths = await self._paths(list(dict.fromkeys(ids)))
        return sorted((p, Path(p).name) for p, _ in paths.values())

    # ---- links ---------------------------------------------------------------------------

    async def link(
        self, user: AppUser, title_id: str, target: str, target_id: str, part: str | None
    ) -> tuple[str, FileSave]:
        """A Save link (its token, shown once) for one of the title's files, its subtitles,
        or an album."""
        if not can_save(user):
            raise ProblemError(403, "Forbidden", "Saving files isn't turned on for you: ask "
                               "the admin", slug="cant-save")  # fmt: skip
        items = await self.files(title_id)
        pick = next((x for x in items if x.id == target_id
                     and x.target == ("album" if target == "album" else "file")), None)  # fmt: skip
        if pick is None:
            raise NotFoundError("file", target_id)
        name, size = pick.name, pick.size
        if target == "sub":
            sub = next((x for x in pick.subs if x["suffix"] == part), None)
            if sub is None:
                raise NotFoundError("subtitles", part or "")
            name, size = sub["name"], int(sub["size"])
        elif target not in ("file", "album"):
            raise ConflictError("file, sub or album")
        token = secrets.token_urlsafe(24)
        async with self.db.sessionmaker() as s:
            row = (
                await s.execute(
                    select(FileSave).where(
                        FileSave.user_id == user.id, FileSave.target == target,
                        FileSave.target_id == target_id,
                        FileSave.part.is_(None) if part is None else FileSave.part == part,
                    )
                )
            ).scalars().first()  # fmt: skip
            if row is None:
                row = FileSave(id=new_id(), user_id=user.id, target=target, target_id=target_id,
                               part=part if target == "sub" else None, title_id=title_id,
                               name=name, size=size, sent=[], created_at=utcnow())  # fmt: skip
                s.add(row)
            if row.size != size:  # (replaced by another copy since: start over)
                row.size, row.sent, row.done_at = size, [], None
            row.name = name
            row.token_hash, row.expires_at = _sha256(token), utcnow() + LINK_TTL
            await s.commit()
            await s.refresh(row)
        return token, row

    async def by_token(self, token: str) -> tuple[FileSave, AppUser]:
        async with self.db.sessionmaker() as s:
            row = (
                (await s.execute(select(FileSave).where(FileSave.token_hash == _sha256(token))))
                .scalars()
                .first()
            )
            user = await s.get(AppUser, row.user_id) if row is not None else None
        if (row is None or user is None or row.expires_at is None
                or row.expires_at <= utcnow()):  # fmt: skip
            raise ProblemError(410, "Gone", "This Save link has expired: press Save again",
                               slug="link-expired")  # fmt: skip
        if not can_save(user):
            raise ProblemError(403, "Forbidden", "Saving files isn't turned on for you",
                               slug="cant-save")  # fmt: skip
        return row, user

    async def resize(self, row: FileSave, size: int) -> None:
        """The file was replaced by another copy (an upgrade) since: counted afresh."""
        async with self.db.sessionmaker() as s:
            got = await s.get(FileSave, row.id)
            if got is not None:
                got.size, got.sent, got.done_at = size, [], None
                await s.commit()
        row.size, row.sent, row.done_at = size, [], None

    async def revoke(self, user_id: str) -> None:
        """Can save files turned off: their links stop working."""
        async with self.db.sessionmaker() as s:
            for row in (
                await s.execute(select(FileSave).where(FileSave.user_id == user_id))
            ).scalars():
                row.token_hash, row.expires_at = None, None
            await s.commit()

    # ---- sending -------------------------------------------------------------------------

    def _live(self) -> list[dict[str, Any]]:
        cut = time.monotonic() - STALE
        self._going = [e for e in self._going if e["seen"] >= cut]
        return self._going

    @property
    def now(self) -> list[dict[str, Any]]:
        """Who's saving what, right now."""
        return [{k: v for k, v in e.items() if k != "seen"} for e in self._live()]

    def busy(self, title_id: str | None) -> bool:
        """Someone is saving one of its files right now (it isn't removed meanwhile)."""
        return bool(title_id) and any(e["title_id"] == title_id for e in self._live())

    def _start(self, row: FileSave, user: AppUser) -> dict[str, Any]:
        if sum(e["user_id"] == user.id for e in self._live()) >= AT_ONCE:
            raise ProblemError(429, "Too Many Requests", f"You're already saving {AT_ONCE} "
                               "files: wait for one to finish", slug="saving-already",
                               headers={"Retry-After": "60"})  # fmt: skip
        entry = {"user_id": user.id, "user": user.display_name or user.username,
                 "name": row.name, "title_id": row.title_id, "started_at": utcnow(),
                 "seen": time.monotonic()}  # fmt: skip
        self._going.append(entry)
        return entry

    def _stop(self, entry: dict[str, Any]) -> None:
        with contextlib.suppress(ValueError):
            self._going.remove(entry)

    def _later(self, coro: Any) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _record(self, row_id: str, user: AppUser, start: int, end: int,
                      *, whole: bool = False) -> None:  # fmt: skip
        """[start, end) went out: done once all of it has (an album: once the zip ended)."""
        async with self.db.sessionmaker() as s:
            row = await s.get(FileSave, row_id)
            if row is None:
                return
            if end > start:
                row.sent = merge(list(row.sent or []), start, end)
            row.last_at = utcnow()
            newly = row.done_at is None and (whole or covers(row.sent, row.size))
            if newly:
                row.done_at = utcnow()
            title_id, name, target = row.title_id, row.name, row.target
            await s.commit()
        if not newly or target == "sub":
            return
        await self.bus.emit("requests.saved", subject=Subject(type="user", id=user.id),
                            actor=Actor(type="user", id=user.id, name=user.username),
                            user=user.display_name or user.username, name=name)  # fmt: skip
        if self.on_saved is not None and title_id:
            try:
                await self.on_saved(user, title_id)
            except Exception as exc:
                log.warning("saving.on_saved_failed", error=str(exc))

    async def open(self, row: FileSave) -> str:
        """The file's path on disk now (it may have been renamed since the link)."""
        if row.target in ("file", "sub"):
            path, _ = await self.path_of(row.target_id)
            if row.target == "sub":
                path = str(Path(path).with_name(f"{Path(path).stem}.{row.part}"))
            if not await asyncio.to_thread(os.path.isfile, path):
                raise NotFoundError("file", row.name)
            return path
        raise ConflictError("an album is sent as a zip")

    async def send_file(
        self, row: FileSave, user: AppUser, start: int, end: int
    ) -> AsyncIterator[bytes]:
        """Bytes [start, end) of the file, then what went out recorded."""
        path = await self.open(row)
        fh = await asyncio.to_thread(open_shared, path)  # (before it counts: it may fail)
        try:
            entry = self._start(row, user)
        except ProblemError:
            fh.close()
            raise

        async def gen() -> AsyncIterator[bytes]:
            sent = 0
            try:
                await asyncio.to_thread(fh.seek, start)
                left = end - start
                while left > 0:
                    chunk = await asyncio.to_thread(fh.read, min(CHUNK, left))
                    if not chunk:
                        break
                    yield chunk
                    entry["seen"] = time.monotonic()
                    sent += len(chunk)
                    left -= len(chunk)
            finally:
                fh.close()
                self._stop(entry)
                self._later(self._record(row.id, user, start, start + sent))

        return gen()

    async def send_album(self, row: FileSave, user: AppUser) -> AsyncIterator[bytes]:
        """An album's tracks as one zip, made as it goes out (stored, not compressed)."""
        tracks = await self._album_tracks(row.target_id)
        if not tracks:
            raise NotFoundError("album", row.name)
        entry = self._start(row, user)
        q: queue.Queue[bytes | None] = queue.Queue(maxsize=8)
        stop = threading.Event()

        class Pipe:
            def write(self, b: bytes) -> int:
                if not b:  # (zipfile writes nothing sometimes; b"" means "ended" here)
                    return 0
                while not stop.is_set():
                    try:
                        q.put(bytes(b), timeout=0.5)
                        return len(b)
                    except queue.Full:
                        continue
                raise OSError("stopped")

            def flush(self) -> None:
                pass

        def make() -> None:
            try:
                with zipfile.ZipFile(Pipe(), "w", zipfile.ZIP_STORED) as z:  # type: ignore[call-overload]
                    for path, arc in tracks:
                        with open_shared(path) as src, z.open(arc, "w", force_zip64=True) as dst:
                            while chunk := src.read(CHUNK):
                                dst.write(chunk)
                q.put(None)
            except Exception as exc:
                if not stop.is_set():
                    log.warning("saving.zip_failed", album=row.name, error=str(exc))
                stop.set()  # (the reader sees it ended: it stops waiting)

        worker = threading.Thread(target=make, daemon=True)

        def take() -> bytes | None:
            """The zip's next piece; b"" once it stopped without finishing."""
            while True:
                try:
                    return q.get(timeout=0.5)
                except queue.Empty:
                    if stop.is_set() or not worker.is_alive():
                        return b""

        async def gen() -> AsyncIterator[bytes]:
            finished = False
            worker.start()
            try:
                while True:
                    chunk = await asyncio.to_thread(take)
                    if chunk is None:
                        finished = True
                        break
                    if not chunk:
                        break
                    yield chunk
                    entry["seen"] = time.monotonic()
            finally:
                stop.set()
                self._stop(entry)
                self._later(self._record(row.id, user, 0, 0, whole=finished))

        return gen()


async def mark_saved(db: Database, saves: SaveService, user: AppUser, title_id: str,
                     deadline: Callable[[MediaRequest], Any]) -> list[MediaRequest]:  # fmt: skip
    """Their approved requests for this title that they've now saved all of (a movie: one
    version; a show: every episode here; music: every album here, or the one asked for)."""
    items = await saves.files(title_id)
    got = await saves.saved(user.id, title_id)
    async with db.sessionmaker() as s:
        reqs = list(
            (
                await s.execute(
                    select(MediaRequest).where(
                        MediaRequest.user_id == user.id, MediaRequest.title_id == title_id,
                        MediaRequest.state == "approved", MediaRequest.saved_at.is_(None),
                        MediaRequest.available_at.is_not(None),
                    )
                )
            ).scalars()
        )  # fmt: skip
        done: list[MediaRequest] = []
        for req in reqs:
            album = (req.options or {}).get("album_mbid")
            files = [x for x in items if x.target == "file"]
            albums = [x for x in items if x.target == "album"]
            if req.kind == "movie":
                ok = any(("file", x.id, "") in got for x in files)
            elif req.kind == "music":
                want = [x for x in albums if not album or x.mbid == album]
                ok = bool(want) and all(("album", x.id, "") in got for x in want)
            else:  # a show: every episode (any version of each)
                eps: dict[str, bool] = {}
                for x in files:
                    key = x.label.split(" · ")[0]
                    eps[key] = eps.get(key, False) or ("file", x.id, "") in got
                ok = bool(eps) and all(eps.values())
            if ok:
                req.saved_at = utcnow()
                req.expires_at = None if req.owned_before else deadline(req)
                req.warned_at = None
                done.append(req)
        await s.commit()
    return done
