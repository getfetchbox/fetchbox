"""Not in Fetchbox: what you still have that Fetchbox doesn't follow (the Library's "Not in
Fetchbox").

Two places say you have it:

- **on disk**: a folder in one of your library folders that no title of Fetchbox's owns
  (removed from Fetchbox, files kept; or never added). The existing-library import's scan
  reads each library folder and matches what's in it (an id in the folder name, else its
  name and year); only sure matches are listed (a doubtful one: the import page);
- **on the media server** (Plex, Jellyfin, Emby): a movie or show it has that isn't in
  Fetchbox or in your folders.

What's gone (removed with its files, deleted after watching) isn't anywhere: not listed.
Nothing here needs a media server. Reading it takes a while (every folder, a lookup per
new one): it's done in the background and kept; the list says when it's still reading, and
anything added or removed has it read again.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select

from fetchbox.core.db import Database
from fetchbox.core.events import Event, EventBus

log = structlog.get_logger(__name__)

Kind = str  # "movie", "series", "music", or a plugin's ("book", "comic")
KEEP = 6 * 3600.0  # read again after this, or when something's added or removed
# MusicBrainz too busy to look some albums up (it often is): read again after this instead
KEEP_UNFINISHED = 600.0
LOOKUPS_AT_ONCE = 4  # a media server's title's poster, looked up
SURE = ("exact", "high")  # how sure a folder's match is, to be listed
# what changes what's in Fetchbox or on disk: read again (next time it's asked for)
CHANGES = ("title.added", "title.removed", "file.deleted", "import.completed",
           "library.imported_existing")  # fmt: skip


class OutsideItem(BaseModel):
    key: str
    kind: Kind
    name: str = Field(description="The movie's, show's or artist's name")
    year: int | None = None
    poster_url: str | None = None
    where: Literal["disk", "server"] = Field(
        description="disk: in one of your library folders; server: only on the media server"
    )
    tmdb_id: int | None = None
    hit: dict[str, Any] | None = Field(
        None, description="A plugin's kind: its search result (Add's dialog opens with it)"
    )
    artist_mbid: str | None = None
    album_mbid: str | None = None
    albums: int = Field(0, description="Music: how many of the artist's albums are there")
    compilations: bool = Field(
        False,
        description="Music: a library folder's compilations (Various Artists' albums): nobody's "
        "to add, so they can't be added; Delete files deletes them",
    )
    destination_id: str | None = Field(None, description="disk: its library folder")
    library_folder: str | None = Field(None, description="disk: its library folder's name")
    library_path: str | None = Field(
        None,
        description="disk: its library folder's path (Add's dialog: added there, the "
        "folder already there used)",
    )
    folder: str | None = Field(
        None,
        description="disk: its own folder, as the import names it (an artist's: theirs; a "
        "loose file: none)",
    )
    paths: list[str] = Field(
        default_factory=list,
        description="disk: what's there, in its library folder (its folder or file; an "
        "artist's album folders): what Delete files deletes",
    )
    files: int = Field(0, description="disk: how many files")
    size: int = Field(0, description="disk: their size, in bytes")


class DeletedOut(BaseModel):
    deleted: int = Field(description="How many were deleted (recycled when the folder has one)")
    failed: list[dict[str, str]] = Field(
        default_factory=list, description="Ones that couldn't be: key, name, error"
    )


class OutsideOut(BaseModel):
    kind: Kind
    reading: bool = Field(description="Still reading your folders (the list fills in)")
    server: str | None = Field(None, description='The media server\'s name ("Plex"), if one')
    items: list[OutsideItem]


class NotInFetchbox:
    def __init__(self, db: Database, bus: EventBus, existing: Any, storage: Any,
                 discovery: Any) -> None:  # fmt: skip
        self.db = db
        self.bus = bus
        self.existing = existing
        self.storage = storage
        self.discovery = discovery
        # (the app's name, the titles the media servers have): integrations.titles
        self.server_titles: Callable[[str], Awaitable[tuple[str, list[dict[str, Any]]]]] | None
        self.server_titles = None
        # plugin kinds' titles (their search, file names read by their plugins): set by the app
        self.plugins: Any = None
        self._hits: dict[tuple[str, str], dict[str, Any] | None] = {}
        # kind -> (when read, the changes counted then, what was read)
        self._kept: dict[str, tuple[float, int, OutsideOut]] = {}
        self._changes = 0  # something added or removed: each one counted
        self._reading: dict[str, asyncio.Task[None]] = {}
        self._posters: dict[tuple[str, int], str | None] = {}
        self._unfinished: set[Kind] = set()  # (read while MusicBrainz was busy)

        @bus.on(*CHANGES)
        async def changed(ev: Event) -> None:
            self.stale()

    def stale(self) -> None:
        """Read again the next time it's asked for (what's kept is shown meanwhile); a read
        under way when this happens counts as stale too."""
        self._changes += 1

    async def get(self, kind: Kind) -> OutsideOut:
        kept = self._kept.get(kind)
        keep = KEEP_UNFINISHED if kind in self._unfinished else KEEP
        old = kept is None or kept[1] != self._changes or time.monotonic() - kept[0] >= keep
        if old and kind not in self._reading:
            self._reading[kind] = asyncio.create_task(self._read(kind))
        if kept is None:
            return OutsideOut(kind=kind, reading=True, items=[])
        return kept[2].model_copy(update={"reading": kind in self._reading})

    async def _read(self, kind: Kind) -> None:
        try:
            changes = self._changes  # (one after this: it's read again)
            out = await self.read(kind)
            self._kept[kind] = (time.monotonic(), changes, out)
        except Exception:  # (the list stays as it was; tried again next time)
            log.exception("outside.read_failed", kind=kind)
        finally:
            self._reading.pop(kind, None)

    async def read(self, kind: Kind) -> OutsideOut:
        if kind not in ("movie", "series", "music"):
            return OutsideOut(kind=kind, reading=False, items=await self._plugin_disk(kind))
        self._unfinished.discard(kind)
        items = await self._on_disk(kind)
        server = None
        if kind != "music" and self.server_titles is not None:
            server, more = await self._on_server(kind, {i.tmdb_id for i in items if i.tmdb_id})
            items += more
        items.sort(key=lambda i: (i.name.casefold(), i.year or 0))
        return OutsideOut(kind=kind, reading=False, server=server or None, items=items)

    async def delete(self, kind: Kind, keys: list[str], *, actor: Any) -> DeletedOut:
        """These (as listed now; in your library folders) deleted: to their library folder's
        recycle folder when it has one, as removing a title with its files does. Only what the
        list names, and only inside its library folder; the media servers told."""
        from fetchbox.core.events import Subject
        from fetchbox.modules.storage.service import RECYCLE_DIR

        kept = self._kept.get(kind)
        listed = {i.key: i for i in (kept[2].items if kept else [])}
        out = DeletedOut(deleted=0)
        for key in dict.fromkeys(keys):
            item = listed.get(key)
            if item is None or item.where != "disk" or not item.destination_id:
                out.failed.append({"key": key, "name": item.name if item else key,
                                   "error": "not in your library folders"})  # fmt: skip
                continue
            dest = await self.storage.destination(item.destination_id)
            recycle = str(Path(dest.path) / RECYCLE_DIR) if dest.recycle else None
            error = ""
            for rel in item.paths:
                parts = PurePosixPath(rel).parts
                if not parts or PurePosixPath(rel).is_absolute() or ".." in parts:
                    error = f"{rel} isn't inside {dest.path}"
                    break
                full = Path(dest.path, *parts)
                try:
                    await self.storage.local.delete(str(full), recycle_dir=recycle)
                except Exception as exc:  # (busy, no permission: said, the rest go on)
                    error = getattr(exc, "message", None) or str(exc)
                    break
                # (as a title's file deleted: the media servers rescan its folder)
                await self.bus.emit("file.deleted", subject=Subject(type="path", id=str(full)),
                                    actor=actor, path=rel, title_id=None, from_disk=True,
                                    folders=[str(full.parent)])  # fmt: skip
            if error:
                out.failed.append({"key": key, "name": item.name, "error": error})
            else:
                out.deleted += 1
        self.stale()
        return out

    async def _on_disk(self, kind: Kind) -> list[OutsideItem]:
        from fetchbox.modules.media.models import Title

        out: list[OutsideItem] = []
        from fetchbox.modules.library.existing_music import is_compilation

        artists: dict[str, dict[str, Any]] = {}  # music: by artist, their albums there
        various: dict[str, dict[str, Any]] = {}  # music: compilations, by library folder
        for d in await self.storage.destinations(kind):
            if d.status == "unknown":  # (not looked at yet since it started: now)
                d = await self.storage.check(d.id)
            if d.status not in ("online", "degraded", "low_space"):
                continue  # (an unplugged drive: nothing said about it)
            try:
                scan = await self.existing.scan(d.id)
            except Exception as exc:  # (a folder that can't be read: the others still are)
                log.info("outside.scan_failed", folder=d.path, error=str(exc))
                continue
            if any(i.get("error") for i in scan["items"]):
                self._unfinished.add(kind)  # (some not looked up: looked up again soon)
            for i in scan["items"]:
                m = i.get("match")
                if kind == "music" and i.get("status") == "new" and not m and is_compilation(i):
                    v = various.setdefault(d.id, {"dest": d, "paths": [], "files": 0, "size": 0})
                    v["paths"].append(i["folder"])
                    v["files"] += len(i["files"])
                    v["size"] += sum(f["size"] for f in i["files"])
                    continue
                if i.get("status") != "new" or not m or i.get("confidence") not in SURE:
                    continue
                if kind == "music":
                    if not m.get("artist_mbid"):
                        continue
                    a = artists.setdefault(m["artist_mbid"], {
                        "name": m.get("artist") or "", "albums": 0, "dest": d,
                        "year": None, "paths": [], "files": 0, "size": 0})  # fmt: skip
                    a["albums"] += 1
                    a["paths"].append(i["folder"])
                    a["files"] += len(i["files"])
                    a["size"] += sum(f["size"] for f in i["files"])
                    continue
                out.append(OutsideItem(
                    key=f"disk:{d.id}:{i['folder']}", kind=kind, name=m["name"],
                    year=m.get("year"), poster_url=m.get("poster_url"), where="disk",
                    tmdb_id=m["tmdb_id"], destination_id=d.id, library_folder=d.name,
                    library_path=d.path, paths=[i["folder"]],
                    # (its own folder, used when it's added; a loose file has none)
                    folder=i["folder"] if any("/" in f["path"] for f in i["files"]) else None,
                    files=len(i["files"]), size=sum(f["size"] for f in i["files"]),
                ))  # fmt: skip
        if artists:
            # (an artist in Fetchbox already: their albums there are found by its own look)
            async with self.db.sessionmaker() as s:
                mine = set(
                    (await s.execute(select(Title.mbid).where(Title.kind == "music"))).scalars()
                )
            for mbid, a in artists.items():
                if mbid in mine:
                    continue
                d = a["dest"]
                out.append(OutsideItem(
                    key=f"disk:{d.id}:artist:{mbid}", kind="music", name=a["name"],
                    where="disk", artist_mbid=mbid, albums=a["albums"],
                    destination_id=d.id, library_folder=d.name, library_path=d.path,
                    folder=_common(a["paths"]), paths=a["paths"], files=a["files"],
                    size=a["size"],
                ))  # fmt: skip
        for v in various.values():
            d = v["dest"]
            out.append(OutsideItem(
                key=f"disk:{d.id}:compilations", kind="music", name="Compilations",
                where="disk", compilations=True, albums=len(v["paths"]), destination_id=d.id,
                library_folder=d.name, library_path=d.path, folder=_common(v["paths"]),
                paths=v["paths"], files=v["files"], size=v["size"],
            ))  # fmt: skip
        return out

    async def _plugin_disk(self, kind: str) -> list[OutsideItem]:
        """A plugin's kind (books, comics): each folder (or loose file) in its library
        folders that no title owns, named as its plugin reads its files' names, found with
        its plugin's search; only a result of that very name is listed."""
        from fetchbox.modules.library.models import MediaFile
        from fetchbox.modules.media.models import Title
        from fetchbox.modules.releases.decision import title_key

        if self.plugins is None:
            return []
        try:
            k, _got = self.plugins.kind(kind)
        except Exception:  # (its plugin isn't running: nothing to read its files with)
            return []
        types = {t.lower() for t in k.file_types}
        async with self.db.sessionmaker() as s:
            titles = (await s.execute(select(Title).where(Title.kind == kind))).scalars().all()
        mine_refs = {(t.meta or {}).get("ref") for t in titles}
        mine_keys = {title_key(t.name) for t in titles}
        out: list[OutsideItem] = []
        for d in await self.storage.destinations(kind):
            if d.status == "unknown":
                d = await self.storage.check(d.id)
            if d.status not in ("online", "degraded", "low_space"):
                continue
            async with self.db.sessionmaker() as s:
                recorded = set((await s.execute(select(MediaFile.relative_path).where(
                    MediaFile.destination_id == d.id))).scalars())  # fmt: skip
            try:
                entries = await asyncio.to_thread(_entries, Path(d.path), types)
            except OSError as exc:
                log.info("outside.scan_failed", folder=d.path, error=str(exc))
                continue
            for name, is_dir, files, size in entries:
                if all(f in recorded for f in files):
                    continue
                try:
                    parsed = await k.parse(PurePosixPath(files[0]).name)
                except Exception:
                    parsed = None
                words = (parsed.title if parsed and parsed.title else "") or (
                    name if is_dir else PurePosixPath(name).stem)  # fmt: skip
                key = title_key(words)
                if not key or key in mine_keys:
                    continue
                hit = await self._hit(kind, words, key)
                if hit is None or hit["ref"] in mine_refs:
                    continue
                out.append(OutsideItem(
                    key=f"disk:{d.id}:{name}", kind=kind, name=hit["name"], year=hit.get("year"),
                    poster_url=hit.get("poster_url"), where="disk", hit=hit,
                    destination_id=d.id, library_folder=d.name, library_path=d.path,
                    folder=name if is_dir else None, paths=[name], files=len(files), size=size,
                ))  # fmt: skip
        return out

    async def _hit(self, kind: str, words: str, key: str) -> dict[str, Any] | None:
        """Its plugin's search result of that very name (kept: asked once)."""
        from fetchbox.modules.releases.decision import title_key

        if (kind, key) in self._hits:
            return self._hits[(kind, key)]
        try:
            hits = await self.plugins.search(kind, words)
        except Exception as exc:  # (its source busy: asked again next time)
            log.info("outside.search_failed", kind=kind, error=str(exc))
            return None
        found = None
        for h in hits:
            names = [h.name, *(getattr(h, "aliases", None) or [])]
            if key in {title_key(n) for n in names}:
                found = {"ref": h.ref, "name": h.name, "year": h.year, "overview": h.overview,
                         "poster_url": h.poster_url, "byline": getattr(h, "byline", ""),
                         "facts": list(getattr(h, "facts", []) or []),
                         "rating": getattr(h, "rating", None), "title_id": None}  # fmt: skip
                break
        self._hits[(kind, key)] = found
        return found

    async def _on_server(self, kind: Kind, on_disk: set[int]) -> tuple[str, list[OutsideItem]]:
        from fetchbox.modules.media.models import Title

        assert self.server_titles is not None
        try:
            app, rows = await self.server_titles(kind)
        except Exception as exc:  # (a server down: what's on disk is still listed)
            log.info("outside.server_failed", error=repr(exc))
            return "", []
        async with self.db.sessionmaker() as s:
            mine = set((await s.execute(select(Title.tmdb_id).where(Title.kind == kind))).scalars())
        rows = [r for r in rows if r.get("tmdb_id") and r["tmdb_id"] not in mine | on_disk]
        sem = asyncio.Semaphore(LOOKUPS_AT_ONCE)

        async def poster(tmdb_id: int) -> str | None:
            if (kind, tmdb_id) not in self._posters:
                async with sem:
                    try:
                        d = await (self.discovery.movie(tmdb_id) if kind == "movie"
                                   else self.discovery.series(tmdb_id))  # fmt: skip
                        self._posters[(kind, tmdb_id)] = d.poster_url
                    except Exception:
                        return None  # (looked up again next time)
            return self._posters[(kind, tmdb_id)]

        pics = await asyncio.gather(*(poster(r["tmdb_id"]) for r in rows))
        return app, [
            OutsideItem(key=f"server:{r['tmdb_id']}", kind=kind, name=r["name"], year=r.get("year"),
                        poster_url=p, where="server", tmdb_id=r["tmdb_id"])
            for r, p in zip(rows, pics, strict=True)
        ]  # fmt: skip


def _entries(root: Path, types: set[str]) -> list[tuple[str, bool, list[str], int]]:
    """A library folder's top-level folders and loose files of these file types: (name, is a
    folder, its files relative to the library folder, their size)."""
    out: list[tuple[str, bool, list[str], int]] = []
    for e in sorted(root.iterdir(), key=lambda e: e.name.lower()):
        if e.name.startswith(".") or e.name == ".fetchbox-recycle":
            continue
        if e.is_file():
            if e.suffix.lower() in types:
                out.append((e.name, False, [e.name], e.stat().st_size))
            continue
        if not e.is_dir():
            continue
        files: list[str] = []
        size = 0
        for dirpath, dirnames, names in os.walk(e):
            dirnames[:] = [x for x in dirnames if not x.startswith(".")]
            for n in names:
                if Path(n).suffix.lower() in types:
                    files.append(Path(dirpath, n).relative_to(root).as_posix())
                    size += Path(dirpath, n).stat().st_size
        if files:
            out.append((e.name, True, sorted(files), size))
    return out


def _common(paths: list[str]) -> str | None:
    """An artist's folder: the one their album folders are all in (Portishead/Dummy (1994),
    Portishead/Third (2008): Portishead), or None."""
    tops = {PurePosixPath(p).parts[0] for p in paths if len(PurePosixPath(p).parts) > 1}
    return tops.pop() if len(tops) == 1 and all("/" in p for p in paths) else None
