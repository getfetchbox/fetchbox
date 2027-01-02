"""Media-server connections: Plex / Jellyfin / Emby rescan what Fetchbox changes.

Imports, upgrades, renames and existing-library imports announce the folders they
touched; those are gathered for a few seconds (a season pack is one refresh, not ten),
mapped to the server's view of the paths, and each enabled server is asked to rescan
just those folders. Failures are recorded on the connection and logged, never raised:
a media server being down mustn't affect downloads.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import PurePath
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from fetchbox.core.concurrency import check_if_match
from fetchbox.core.db import Database, utcnow
from fetchbox.core.errors import ConflictError, FieldError, NotFoundError, ProblemError
from fetchbox.core.events import Actor, Event, EventBus, Subject
from fetchbox.core.ids import new_id
from fetchbox.core.providers import ProviderRegistry, TestResult
from fetchbox.core.secrets import (
    SecretBox,
    mask_settings,
    merge_update,
    open_settings,
    seal_settings,
)
from fetchbox.modules.integrations.models import MediaServer
from fetchbox.providers.media_servers import (
    Library,
    MediaLink,
    MediaServerError,
    MediaServerProvider,
    Watched,
    album_key,
    covering,
    folder_key,
    place,
    same_path,
)

log = structlog.get_logger(__name__)

GATHER_SECONDS = 5.0
SAMPLE = 300  # files asked of each server library to line up with Fetchbox's
LEARN_SECONDS = 6 * 3600  # how long what the files said is trusted before asking again
LOCAL_FILES = 20000
# Open in Plex: how long an answer is remembered (a miss shorter: Plex may be scanning it in)
LINK_TTL = 600.0
LINK_MISS_TTL = 120.0
HAVE_TTL = 600.0  # what the media servers have (Add's "In Plex"): read again after this
# a title an older agent matched (an IMDb or TVDB id only): its TMDB id, looked up
XLATE_MISS = 24 * 3600.0  # s: one not found, looked up again after
XLATE_AT_ONCE = 4
XLATE_PER_PASS = 300  # looked up in one go (the rest: next time)
# after something's removed or deleted: what they have is read fresh each time for a while
# (the server drops it once it has rescanned its folder, a moment later)
HAVE_FRESH_AFTER = 300.0
PRODUCTS = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby"}
EVENTS = (
    "import.completed",
    "file.deleted",  # (from disk: its folder, so Plex drops it)
    "library.renamed",
    "library.imported_existing",
    "library.folder_changed",
)


class PathMapping(BaseModel):
    local: str = Field(min_length=1, description="Path as Fetchbox sees it")
    remote: str = Field(min_length=1, description="The same path as the media server sees it")


def to_remote(path: str, mappings: list[PathMapping]) -> str:
    """Fetchbox's path as the server sees it (longest matching prefix wins)."""
    norm = path.replace("\\", "/")
    for m in sorted(mappings, key=lambda m: len(m.local), reverse=True):
        local = m.local.replace("\\", "/").rstrip("/")
        if norm == local or norm.startswith(local + "/"):
            remote = m.remote.rstrip("/\\")
            sep = "\\" if "\\" in remote and "/" not in remote else "/"
            return remote + norm[len(local) :].replace("/", sep)
    return path


def _parts(path: str) -> list[str]:
    return [x for x in path.replace("\\", "/").split("/") if x]


def _join(like: str, parts: list[str]) -> str:
    """Folder names joined in the style of the path ``like`` (/a/b, D:\\a, \\\\nas\\a)."""
    sep = "\\" if "\\" in like and "/" not in like else "/"
    lead = "\\\\" if like.startswith("\\\\") else "/" if like.startswith("/") else ""
    return lead + sep.join(parts)


def learn_mappings(local: list[tuple[str, str]], remote: list[str]) -> list[PathMapping]:
    """Where the server sees each library folder, from files both know: Fetchbox's
    ``(library folder, path inside it)`` and the server's full paths. A server file
    ending in the same path inside the folder gives the folder's place on the server
    (``/Volumes/Public/Movies`` + ``Dune (2021)/Dune.mkv`` vs ``/volume1/Public/Movies/
    Dune (2021)/Dune.mkv``: ``/volume1/Public/Movies``). The most-agreed place wins."""
    by_name: dict[str, list[tuple[str, list[str]]]] = {}
    for root, rel in local:
        parts = [x.casefold() for x in _parts(rel)]
        if parts:
            by_name.setdefault(parts[-1], []).append((root, parts))
    votes: Counter[tuple[str, str]] = Counter()
    for path in remote:
        theirs = _parts(path)
        if not theirs:
            continue
        for root, parts in by_name.get(theirs[-1].casefold(), []):
            n = len(parts)
            if len(theirs) > n and [x.casefold() for x in theirs[-n:]] == parts:
                votes[(root, _join(path, theirs[:-n]))] += 1
    best: dict[str, tuple[int, str]] = {}
    for (root, there), n in votes.most_common():
        best.setdefault(root, (n, there))
    return [
        PathMapping(local=root, remote=there)
        for root, (_, there) in sorted(best.items())
        if not same_path(root, there)
    ]


def guess_mappings(path: str, libraries: list[Library]) -> list[PathMapping]:
    """When no shared file says, a guess from the names: the server library folder
    sharing the most trailing folder names with ``path`` (or one of its parents), e.g.
    /Volumes/Public/Media/Movies and /volume1/Public/Media/Movies. Several equally good
    places are all returned (the caller asks the server which one it has)."""
    mine = _parts(path)
    best: dict[str, PathMapping] = {}  # the path as each place would have it -> mapping
    score = 0
    for lib in libraries:
        for root in lib.paths:
            theirs = _parts(root)
            for cut in range(len(mine), 0, -1):  # path itself, then each parent
                head = mine[:cut]
                k = 0
                while k < min(len(head), len(theirs)) and (
                    head[-1 - k].casefold() == theirs[-1 - k].casefold()
                ):
                    k += 1
                if k == 0 or k < score:
                    continue
                m = PathMapping(local=_join(path, head), remote=root)
                if k > score:
                    score, best = k, {}
                best[to_remote(path, [m])] = m
    return list(best.values())


Where = Literal["", "mapping", "files", "names"]


def _invalid(exc: ValidationError, prefix: str) -> ProblemError:
    return ProblemError(
        422,
        "Validation Failed",
        slug="validation",
        errors=[
            FieldError(
                field=".".join(str(p) for p in (prefix, *e["loc"])),
                message=e["msg"].removeprefix("Value error, "),
            )
            for e in exc.errors()
        ],
    )


class IntegrationsService:
    def __init__(
        self, db: Database, bus: EventBus, box: SecretBox, providers: ProviderRegistry
    ) -> None:
        self.db = db
        self.bus = bus
        self.box = box
        self.providers = providers
        self.gather_seconds = GATHER_SECONDS
        self.provider_kwargs: dict[str, Any] = {}  # tests: a fake transport
        self._pending: set[str] = set()
        self._flush: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._learned: dict[str, tuple[float, list[PathMapping]]] = {}  # server id ->
        self._links: dict[tuple[Any, ...], tuple[float, tuple[str, MediaLink] | None]] = {}
        self._have: dict[str, tuple[float, str, dict[str, set[str]]]] = {}
        self._folders: dict[str, tuple[float, dict[str, set[str]]]] = {}  # (folder_ids)
        self._titles: dict[str, tuple[float, str, list[dict[str, Any]]]] = {}
        self._albums: tuple[float, str, set[str]] | None = None
        self._fresh_until = 0.0  # what they have isn't kept until then (something was removed)
        # an IMDb or TVDB id -> the title it is (its kind and TMDB id): set by the app
        self.find_title: Callable[[str, str], Awaitable[Any]] | None = None
        self._xlate: dict[str, tuple[float, int | None]] = {}  # "movie:imdb://tt.." -> TMDB id
        self._xlating: dict[str, asyncio.Task[None]] = {}

        @bus.on("title.removed", "file.deleted")
        async def gone(ev: Event) -> None:
            # (no longer "In Plex" once the server drops it: asked again, not kept)
            self._have.clear()
            self._folders.clear()
            self._links.clear()
            self._fresh_until = time.monotonic() + HAVE_FRESH_AFTER

        @bus.on(*EVENTS)
        async def changed(ev: Event) -> None:
            folders = ev.data.get("folders") or []
            if not folders:
                return
            self._pending.update(str(f) for f in folders)
            if self._flush is None or self._flush.done():
                self._flush = asyncio.create_task(self._later(), name="media-server-refresh")

    async def stop(self) -> None:
        for t in list(self._xlating.values()):
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        if self._flush is not None and not self._flush.done():
            self._flush.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._flush

    # ---- refresh ------------------------------------------------------------------------------

    async def _later(self) -> None:
        await asyncio.sleep(self.gather_seconds)
        await self.refresh_pending()

    async def refresh_pending(self) -> None:
        async with self._lock:
            folders, self._pending = sorted(self._pending), set()
            if not folders:
                return
            for row in await self.all():
                if row.enabled:
                    await self._refresh_one(row, folders)
            self._have.clear()  # (rescanned: what they have may have changed)
            self._folders.clear()

    async def _refresh_one(self, row: MediaServer, folders: list[str]) -> None:
        mappings = [PathMapping.model_validate(m) for m in row.path_mappings or []]
        remote = sorted({to_remote(f, mappings) for f in folders})
        error: str | None = None
        problems: list[str] = []
        provider = self._provider(row)
        try:
            # a server on another machine (Plex on a NAS) sees these folders elsewhere
            libs = await provider.libraries()
            places = await self._places(row, provider, libs, mappings, folders)
            remote = sorted(set(places.values()))
            wanted = []
            product = PRODUCTS.get(row.kind, row.name)
            for local, there in sorted(places.items()):
                # a folder that's here but not there: the scan would quietly do nothing.
                # (One gone from here too, e.g. renamed away, is scanned so it's dropped.)
                here: bool = await asyncio.to_thread(os.path.isdir, local)
                if here and covering(libs, there) and await provider.exists(there) is False:
                    problems.append(f"{product} can't see {there} (here it's {local})")
                elif there not in wanted:
                    wanted.append(there)
            if wanted:
                problems += await provider.refresh(sorted(wanted))
        except MediaServerError as exc:
            error = exc.message
        except Exception as exc:  # a broken server must not break imports
            log.exception("media_server.refresh_failed", server=row.name)
            error = f"{type(exc).__name__}: {exc}"
        finally:
            await provider.aclose()
        if problems and not error:
            error = "; ".join(problems) + (
                " (add that folder to a library in the server, or a path mapping in "
                "Fetchbox if the server sees it under another name)"
            )
        async with self.db.sessionmaker() as s:
            r = await s.get(MediaServer, row.id)
            if r is not None:
                r.last_refresh_at, r.last_error = utcnow(), error
                await s.commit()
        await self.bus.emit(
            "media_server.refreshed" if error is None else "media_server.refresh_failed",
            subject=Subject(type="media_server", id=row.id),
            name=row.name,
            folders=remote,
            error=error,
        )

    # ---- connections --------------------------------------------------------------------------

    def _provider(self, row: MediaServer) -> MediaServerProvider:
        cls = self.providers.get("media_server", row.kind)
        settings = open_settings(
            self.box, cls.Settings, row.settings, context=f"media_server:{row.id}"
        )
        p = cls(settings, **self.provider_kwargs)
        assert isinstance(p, MediaServerProvider)
        return p

    def kinds(self) -> list[str]:
        return [c.kind for c in self.providers.of("media_server")]

    async def plex_token(self, server_id: str) -> tuple[str, str]:
        """A Plex server's name and the token it was added with (the account's token:
        it also reads that account's watchlist)."""
        row = await self.get(server_id)
        if row.kind != "plex":
            raise ConflictError(f"{row.name} isn't a Plex server")
        cls = self.providers.get("media_server", row.kind)
        settings = open_settings(
            self.box, cls.Settings, row.settings, context=f"media_server:{row.id}"
        )
        token = getattr(settings, "token", None)
        if token is None:
            raise ConflictError(f"{row.name} has no token")
        return row.name, token.get_secret_value()

    async def link(
        self, kind: str, guids: list[str], name: str, year: int | None
    ) -> tuple[str, MediaLink] | None:
        """(server name, where) of the first enabled server that has this title.
        Remembered for a few minutes (a title page asks each time it opens)."""
        key = (kind, tuple(sorted(guids)), name, year)
        now = time.monotonic()
        if (got := self._links.get(key)) and now - got[0] < (LINK_TTL if got[1] else LINK_MISS_TTL):
            return got[1]
        found = await self._link(kind, guids, name, year)
        self._links[key] = (now, found)
        if len(self._links) > 500:
            self._links.pop(next(iter(self._links)))
        return found

    async def have(self, kind: str, libraries: set[str] | None = None) -> tuple[str, set[str]]:
        """(the app's name, every id) of the movies or shows the enabled media servers have:
        Plex, Jellyfin, Emby together; ``libraries``: only in these (their ids: what one
        person sees; None: all). Kept 10 minutes; a server that doesn't answer adds nothing
        (Add then just doesn't say "In Plex")."""
        app, by = await self._have_by_library(kind)
        if libraries is None:
            return app, set().union(*by.values())
        wanted = {x.replace("-", "") for x in libraries} | {""}  # ("": a library it can't say)
        return app, set().union(*(ids for lib, ids in by.items() if lib in wanted))

    async def _have_by_library(self, kind: str) -> tuple[str, dict[str, set[str]]]:
        now = time.monotonic()
        if (got := self._have.get(kind)) and now - got[0] < HAVE_TTL and now >= self._fresh_until:
            return got[1], got[2]
        app, by = "", dict[str, set[str]]()
        unknown: set[str] = set()  # an older agent's ids (no TMDB id): looked up
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            got_any = False
            try:
                for lib, items in (await p.catalog_by_library(kind)).items():
                    found: set[str] = set().union(*items)
                    for item in items:
                        if not any(x.startswith("tmdb://") for x in item):
                            known = self._known_tmdb(kind, item, unknown)
                            if known is not None:
                                found.add(f"tmdb://{known}")
                    if found:
                        by.setdefault(lib, set()).update(found)
                        got_any = True
            except NotImplementedError:
                continue
            except Exception as exc:  # unreachable, refused: say nothing rather than fail
                log.info("media_servers.catalog_failed", server=row.name, error=str(exc))
                continue
            finally:
                await p.aclose()
            if got_any:
                app = app or {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby"}.get(
                    row.kind, row.name
                )
        if by:  # nothing (no server yet, one down): asked again next time, not kept
            self._have[kind] = (now, app, by)
        if unknown and self.find_title is not None:
            task = self._xlating.get(kind)
            if task is None or task.done():
                self._xlating[kind] = asyncio.create_task(
                    self._look_up(kind, sorted(unknown)), name="media-server-ids"
                )
        return app, by

    async def folder_ids(self, kind: str) -> dict[str, set[str]]:
        """What the enabled media servers matched in each movie's or show's folder, by the
        folder's ``folder_key`` ("superman" -> {"tmdb://1061474", …}): which film a
        folder named only by a title holds. Kept 10 minutes; a server that doesn't answer
        adds nothing."""
        now = time.monotonic()
        if (got := self._folders.get(kind)) and now - got[0] < HAVE_TTL:
            return got[1]
        out: dict[str, set[str]] = {}
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            try:
                for folder, ids in await p.catalog_folders(kind):
                    out.setdefault(folder_key(folder), set()).update(ids)
            except NotImplementedError:
                continue
            except Exception as exc:  # unreachable, refused: say nothing rather than fail
                log.info("media_servers.folders_failed", server=row.name, error=str(exc))
                continue
            finally:
                await p.aclose()
        if out:
            self._folders[kind] = (now, out)
        return out

    async def albums(self) -> tuple[str, set[str]]:
        """(the app's name, a key for every album the enabled media servers have): its
        MusicBrainz ids ("mbid://<id>") where the server knows them, and always its artist
        and name ("name://<artist>|<album>", as ``album_key`` makes them). Kept as long as
        ``have``; a server that doesn't answer adds nothing."""
        now = time.monotonic()
        if (got := self._albums) and now - got[0] < HAVE_TTL and now >= self._fresh_until:
            return got[1], got[2]
        app, keys = "", set[str]()
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            try:
                found = await p.catalog_titles("album")
            except NotImplementedError:
                continue
            except Exception as exc:  # unreachable, refused: say nothing rather than fail
                log.info("media_servers.albums_failed", server=row.name, error=str(exc))
                continue
            finally:
                await p.aclose()
            if not found:
                continue
            app = app or {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby"}.get(
                row.kind, row.name
            )
            for a in found:
                keys.update(i for i in a.ids if i.startswith("mbid://"))
                if a.artist and a.name:
                    keys.add(album_key(a.artist, a.name))
        if keys:
            self._albums = (now, app, keys)
        return app, keys

    async def titles(self, kind: str) -> tuple[str, list[dict[str, Any]]]:
        """(the app's name, every movie or show the enabled media servers have, named): one
        row per title (the same one on two servers once), with its TMDB and IMDb ids where
        known. Kept as long as ``have``; a server that doesn't answer adds nothing."""
        now = time.monotonic()
        if (got := self._titles.get(kind)) and now - got[0] < HAVE_TTL and now >= self._fresh_until:
            return got[1], got[2]
        app, rows, seen = "", list[dict[str, Any]](), set[str]()
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            try:
                found = await p.catalog_titles(kind)
            except NotImplementedError:
                continue
            except Exception as exc:  # unreachable, refused: say nothing rather than fail
                log.info("media_servers.titles_failed", server=row.name, error=str(exc))
                continue
            finally:
                await p.aclose()
            app = app or {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby"}.get(
                row.kind, row.name
            )
            for t in found:
                tmdb = next((int(i[7:]) for i in t.ids
                             if i.startswith("tmdb://") and i[7:].isdigit()), None)  # fmt: skip
                if tmdb is None:
                    tmdb = self._known_tmdb(kind, set(t.ids), set())
                imdb = next((i[7:] for i in t.ids if i.startswith("imdb://")), None)
                key = f"tmdb:{tmdb}" if tmdb else f"name:{t.name.casefold()}:{t.year}"
                if key in seen:
                    continue
                seen.add(key)
                rows.append({"name": t.name, "year": t.year, "tmdb_id": tmdb, "imdb_id": imdb,
                             "server": row.name, "library": t.library})  # fmt: skip
        if rows:
            self._titles[kind] = (now, app, rows)
        return app, rows

    def _known_tmdb(self, kind: str, item: set[str], unknown: set[str]) -> int | None:
        """The TMDB id of a title known only by IMDb or TVDB ids, when looked up already;
        else its ids go in ``unknown`` (looked up, in the background)."""
        now = time.monotonic()
        mine = sorted(i for i in item if i.startswith(("imdb://", "tvdb://")))
        for i in mine:
            got = self._xlate.get(f"{kind}:{i}")
            if got is not None and got[1] is not None:
                return got[1]
        for i in mine:
            got = self._xlate.get(f"{kind}:{i}")
            if got is None or now - got[0] >= XLATE_MISS:
                unknown.add(i)
        return None

    async def _look_up(self, kind: str, ids: list[str]) -> None:
        """Find the TMDB ids of these (TMDB's, else Wikidata's); once some are found, what
        the servers have is read again with them ("In Plex" for those too)."""
        assert self.find_title is not None
        find = self.find_title
        gate = asyncio.Semaphore(XLATE_AT_ONCE)
        found = False

        async def one(i: str) -> None:
            nonlocal found
            source, _, value = i.partition("://")
            async with gate:
                try:
                    t = await find(source, value)
                except Exception as exc:  # (not a valid id, the source down: a miss for now)
                    log.debug("media_servers.id_unknown", id=i, error=repr(exc))
                    t = None
            tmdb = getattr(t, "tmdb_id", None) if t is not None and t.kind == kind else None
            self._xlate[f"{kind}:{i}"] = (time.monotonic(), int(tmdb) if tmdb else None)
            found = found or bool(tmdb)

        await asyncio.gather(*(one(i) for i in ids[:XLATE_PER_PASS]))
        if found:
            self._have.pop(kind, None)

    async def watched(
        self, kind: str, guids: list[str], name: str, year: int | None,
        *, media_kind: str, user_id: str, user_name: str,
    ) -> datetime | None:  # fmt: skip
        """When this person finished the title, on their own media server (Plex for a
        Plex user, Jellyfin or Emby for theirs), or None: not yet, or it can't say."""
        for row in await self.all():
            if not row.enabled or row.kind != media_kind:
                continue
            p = self._provider(row)
            try:
                found = await p.link(kind, guids, name, year)
                if found and (when := await p.watched(found, user_id, user_name)):
                    return when
            except Exception as exc:  # unreachable: it can't say
                log.info("media_servers.watched_failed", server=row.name, error=str(exc))
            finally:
                await p.aclose()
        return None

    async def watched_episodes(
        self, guids: list[str], name: str, year: int | None, *, media_kind: str | None = None,
        user_id: str | None = None, user_name: str | None = None,
    ) -> dict[str, datetime]:  # fmt: skip
        """A show's episodes watched ("season:episode" -> when): by this person on their
        own media server, or by anyone on any of them when no one is given."""
        out: dict[str, datetime] = {}
        for row in await self.all():
            if not row.enabled or (media_kind and row.kind != media_kind):
                continue
            p = self._provider(row)
            try:
                found = await p.link("series", guids, name, year)
                got = await p.watched_episodes(found, user_id, user_name) if found else {}
            except Exception as exc:  # unreachable: it can't say
                log.info("media_servers.watched_failed", server=row.name, error=str(exc))
                got = {}
            finally:
                await p.aclose()
            for se, when in got.items():
                if se not in out or when > out[se]:
                    out[se] = when
        return out

    async def last_watched(
        self, kind: str, guids: list[str], name: str, year: int | None
    ) -> datetime | None:
        """When anyone last watched any of it, on any media server (None: never, or they
        can't say)."""
        latest: datetime | None = None
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            try:
                found = await p.link(kind, guids, name, year)
                when = await p.last_watched(found) if found else None
            except Exception as exc:
                log.info("media_servers.watched_failed", server=row.name, error=str(exc))
                when = None
            finally:
                await p.aclose()
            if when and (latest is None or when > latest):
                latest = when
        return latest

    async def recently_watched(
        self, kind: str, *, media_kind: str | None = None, user_id: str | None = None,
        user_name: str | None = None, limit: int = 10, resume: bool = False,
    ) -> list[Watched]:  # fmt: skip
        """Movies or shows watched lately (``limit`` from each server; ``resume``: and
        what's on Continue Watching), the latest first: by this person on their own media
        server, or by anyone on any of them when no one is given. A server that doesn't
        answer adds nothing."""
        out: list[Watched] = []
        for row in await self.all():
            if not row.enabled or (media_kind and row.kind != media_kind):
                continue
            p = self._provider(row)
            try:
                if resume:
                    out += await p.continue_watching(kind, user_id, user_name, limit)
                out += await p.recently_watched(kind, user_id, user_name, limit)
            except Exception as exc:  # unreachable: it can't say
                log.info("media_servers.watched_failed", server=row.name, error=str(exc))
            finally:
                await p.aclose()
        return sorted(out, key=lambda w: w.when, reverse=True)

    async def sign_in(self, username: str, password: str) -> tuple[str, str, str] | None:
        """A person signing in with their Jellyfin or Emby account: (kind, their id, their
        name) on the first server that accepts it."""
        for row in await self.all():
            if not row.enabled or row.kind not in ("jellyfin", "emby"):
                continue
            p = self._provider(row)
            try:
                got = await p.sign_in(username, password)
            finally:
                await p.aclose()
            if got:
                return row.kind, got[0], got[1]
        return None

    async def folder_libraries(self, kind: str, folders: list[str]) -> dict[str, str | None]:
        """Which library (its id) of the first media server of ``kind`` holds each of these
        folders of yours (as it sees them); None: none, or it can't say."""
        out: dict[str, str | None] = dict.fromkeys(folders)
        for row in await self.all():
            if not row.enabled or row.kind != kind:
                continue
            p = self._provider(row)
            try:
                libs = await p.libraries()
                mappings = [PathMapping.model_validate(m) for m in row.path_mappings or []]
                places = await self._places(row, p, libs, mappings, folders)
                for f, there in places.items():
                    lib = covering(libs, there)
                    out[f] = lib.id.replace("-", "") if lib else None
            except Exception as exc:
                log.info("media_servers.folder_libraries_failed", server=row.name, error=str(exc))
            finally:
                await p.aclose()
            break
        return out

    async def user_libraries(
        self, kind: str, user_id: str, token: str | None = None
    ) -> set[str] | None:
        """The libraries a person sees on the first media server of ``kind``."""
        for row in await self.all():
            if not row.enabled or row.kind != kind:
                continue
            p = self._provider(row)
            try:
                return await p.user_libraries(user_id, token)
            except Exception:
                return None
            finally:
                await p.aclose()
        return None

    async def media_server(self) -> tuple[str, str]:
        """(kind, app name) of the first media server that's on ("plex", "Plex"), or
        ("", ""): requests need one."""
        for row in await self.all():
            if row.enabled:
                return row.kind, {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby"}.get(
                    row.kind, row.name
                )
        return "", ""

    async def server_users(self) -> list[dict[str, str | None]]:
        """The people on the media servers that are on: who a requester can be."""
        out: list[dict[str, str | None]] = []
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            try:
                for u in await p.users():
                    out.append({"kind": row.kind, "id": u.id, "name": u.name,
                                "email": u.email, "server": row.name})  # fmt: skip
            except Exception as exc:
                log.info("media_servers.users_failed", server=row.name, error=str(exc))
            finally:
                await p.aclose()
        return out

    async def plex_owner(self) -> tuple[str, set[str]] | None:
        """(the token the first Plex server was added with, every enabled Plex server's
        machine id): what reads your friends and Home users from plex.tv, and what an
        account must be able to see to sign in. None: no Plex server."""
        token, ids = None, set()
        for row in await self.all():
            if not row.enabled or row.kind != "plex":
                continue
            if token is None:
                token = (await self.plex_token(row.id))[1]
            p = self._provider(row)
            try:
                if mid := await p.machine_id():
                    ids.add(mid)
            finally:
                await p.aclose()
        return (token, ids) if token else None

    async def plex_first(self) -> tuple[str, str] | None:
        """(the token, the machine id) of the first Plex server that's on: the one invites
        share. None: no Plex server, or it didn't answer."""
        for row in await self.all():
            if not row.enabled or row.kind != "plex":
                continue
            token = (await self.plex_token(row.id))[1]
            p = self._provider(row)
            try:
                mid = await p.machine_id()
            finally:
                await p.aclose()
            return (token, mid) if token and mid else None
        return None

    async def make_account(
        self, name: str, password: str, libraries: list[str] | None
    ) -> tuple[str, str, str]:
        """A new account on the first media server that's on (Jellyfin, Emby): (kind, its
        id, its name). Raises MediaServerError."""
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            try:
                made = await p.create_user(name, password, libraries)
            finally:
                await p.aclose()
            return row.kind, made.id, made.name
        raise MediaServerError("config", "No media server is on")

    async def sign_in_kinds(self) -> list[str]:
        """Which media servers people can sign in with (Plex: on plex.tv)."""
        return sorted({r.kind for r in await self.all() if r.enabled})

    async def _link(
        self, kind: str, guids: list[str], name: str, year: int | None
    ) -> tuple[str, MediaLink] | None:
        for row in await self.all():
            if not row.enabled:
                continue
            p = self._provider(row)
            try:
                found = await p.link(kind, guids, name, year)
            finally:
                await p.aclose()
            if found:
                return row.name, found
        return None

    def view(self, row: MediaServer) -> dict[str, Any]:
        cls = self.providers.get("media_server", row.kind)
        return mask_settings(cls.Settings, row.settings)

    async def all(self) -> list[MediaServer]:
        async with self.db.sessionmaker() as s:
            return list((await s.execute(select(MediaServer).order_by(MediaServer.name))).scalars())

    async def get(self, server_id: str) -> MediaServer:
        async with self.db.sessionmaker() as s:
            row = await s.get(MediaServer, server_id)
        if row is None:
            raise NotFoundError("media server", server_id)
        return row

    async def create(self, data: dict[str, Any], *, actor: Actor) -> MediaServer:
        self._folders.clear()  # (another server, or changed: asked again)
        self._links.clear()
        self._have.clear()
        try:
            cls = self.providers.get("media_server", data["kind"])
        except LookupError:
            raise ProblemError(
                422,
                "Validation Failed",
                slug="validation",
                errors=[FieldError(field="body.kind",
                                   message=f"unknown kind; known: {', '.join(self.kinds())}")],
            ) from None  # fmt: skip
        try:
            model = cls.Settings.model_validate(data.get("settings") or {})
            mappings = [PathMapping.model_validate(m) for m in data.get("path_mappings") or []]
        except ValidationError as exc:
            raise _invalid(exc, "body") from None
        row = MediaServer(
            id=new_id(),
            kind=data["kind"],
            name=data["name"],
            enabled=data.get("enabled", True),
            path_mappings=[m.model_dump() for m in mappings],
        )
        row.settings = seal_settings(self.box, model, context=f"media_server:{row.id}")
        async with self.db.sessionmaker() as s:
            s.add(row)
            try:
                await s.commit()
            except IntegrityError:
                raise ConflictError(f"a media server named {row.name!r} exists") from None
        await self.bus.emit(
            "media_server.added",
            subject=Subject(type="media_server", id=row.id),
            actor=actor,
            name=row.name,
            kind=row.kind,
        )
        return row

    async def update(
        self, server_id: str, changes: dict[str, Any], *, if_match: str | None, actor: Actor
    ) -> MediaServer:
        self._learned.pop(server_id, None)
        self._folders.clear()  # (another server, or changed: asked again)
        self._links.clear()
        self._have.clear()
        async with self.db.sessionmaker() as s:
            row = await s.get(MediaServer, server_id)
            if row is None:
                raise NotFoundError("media server", server_id)
            check_if_match(row, if_match)
            cls = self.providers.get("media_server", row.kind)
            try:
                if "settings" in changes:
                    current = open_settings(
                        self.box, cls.Settings, row.settings, context=f"media_server:{row.id}"
                    ).model_dump(mode="python")
                    current = {k: (v.get_secret_value() if hasattr(v, "get_secret_value") else v)
                               for k, v in current.items()}  # fmt: skip
                    model = cls.Settings.model_validate(
                        merge_update(cls.Settings, current, changes["settings"])
                    )
                    row.settings = seal_settings(self.box, model, context=f"media_server:{row.id}")
                if "path_mappings" in changes:
                    row.path_mappings = [
                        PathMapping.model_validate(m).model_dump()
                        for m in changes["path_mappings"] or []
                    ]
            except ValidationError as exc:
                raise _invalid(exc, "body") from None
            for key in ("name", "enabled"):
                if key in changes:
                    setattr(row, key, changes[key])
            try:
                await s.commit()
            except IntegrityError:
                raise ConflictError(
                    f"a media server named {changes.get('name')!r} exists"
                ) from None
        await self.bus.emit(
            "media_server.updated",
            subject=Subject(type="media_server", id=server_id),
            actor=actor,
            name=row.name,
        )
        return row

    async def delete(self, server_id: str, *, if_match: str | None, actor: Actor) -> None:
        self._folders.clear()  # (another server, or changed: asked again)
        self._learned.pop(server_id, None)
        self._links.clear()
        self._have.clear()
        async with self.db.sessionmaker() as s:
            row = await s.get(MediaServer, server_id)
            if row is None:
                raise NotFoundError("media server", server_id)
            check_if_match(row, if_match)
            await s.delete(row)
            await s.commit()
        await self.bus.emit(
            "media_server.removed",
            subject=Subject(type="media_server", id=server_id),
            actor=actor,
            name=row.name,
        )

    async def test(self, server_id: str, folders: list[tuple[str, str]]) -> dict[str, Any]:
        """Connection test, plus which library holds each of Fetchbox's library folders
        (``folders``: [(name, local path)]), as the server sees them, and whether the
        server can see that folder."""
        row = await self.get(server_id)
        mappings = [PathMapping.model_validate(m) for m in row.path_mappings or []]
        provider = self._provider(row)
        coverage = []
        try:
            res: TestResult = await provider.test()
            libs = (
                [Library.model_validate(x) for x in res.details.get("libraries", [])]
                if res.ok
                else []
            )
            if res.ok:
                learned = await self._known(row, provider, libs, fresh=True)
                for name, local in folders:
                    remote, how = await self._where(local, mappings, learned, libs, provider)
                    lib = covering(libs, remote)
                    coverage.append(
                        {"folder": name, "local": local, "remote": remote,
                         "library": lib.name if lib else None, "how": how,
                         "found": how in ("files", "names"),
                         "visible": await provider.exists(remote) if lib else None}
                    )  # fmt: skip
        finally:
            await provider.aclose()
        return {
            "ok": res.ok,
            "message": res.message,
            "libraries": [lib.model_dump() for lib in libs],
            "coverage": coverage,
        }

    # ---- where the server sees Fetchbox's folders ---------------------------------------------

    async def _places(
        self,
        row: MediaServer,
        provider: MediaServerProvider,
        libs: list[Library],
        mappings: list[PathMapping],
        folders: list[str],
    ) -> dict[str, str]:
        """Each folder as the server sees it; what the files said is asked again (once)
        when it leaves a folder outside every library, e.g. a library added since."""
        cached = row.id in self._learned
        learned = await self._known(row, provider, libs)
        out = {f: (await self._where(f, mappings, learned, libs, provider))[0] for f in folders}
        if cached and any(covering(libs, x) is None for x in out.values()):
            learned = await self._known(row, provider, libs, fresh=True)
            out = {f: (await self._where(f, mappings, learned, libs, provider))[0] for f in folders}
        return out

    async def _where(
        self,
        path: str,
        mappings: list[PathMapping],
        learned: list[PathMapping],
        libs: list[Library],
        provider: MediaServerProvider,
    ) -> tuple[str, Where]:
        """``path`` as the server sees it, and how that's known: the user's mapping, the
        files both know, the folder names, or "" (as it is: same machine, or not found)."""
        mine = to_remote(path, mappings)
        if found := place(libs, mine):
            return found[1], "mapping" if mine != path else ""
        there = to_remote(path, learned)
        if there != path and (found := place(libs, there)):
            return found[1], "files"
        guesses = guess_mappings(path, libs)
        if len(guesses) > 1:  # several equally good: the one the server has
            guesses = [m for m in guesses if await provider.exists(to_remote(path, [m]))]
        if len(guesses) == 1:
            there = to_remote(path, guesses)
            found = place(libs, there)
            return (found[1] if found else there), "names"
        return mine, ""

    async def _known(
        self,
        row: MediaServer,
        provider: MediaServerProvider,
        libs: list[Library],
        *,
        fresh: bool = False,
    ) -> list[PathMapping]:
        """Where the server sees each library folder, from files both know (cached)."""
        hit = self._learned.get(row.id)
        if hit and not fresh and time.monotonic() - hit[0] < LEARN_SECONDS:
            return hit[1]
        theirs: list[str] = []
        for lib in libs:
            try:
                theirs += await provider.files(lib, SAMPLE)
            except MediaServerError:
                continue
        learned = learn_mappings(await self._local_files(), theirs) if theirs else []
        self._learned[row.id] = (time.monotonic(), learned)
        return learned

    async def _local_files(self) -> list[tuple[str, str]]:
        from fetchbox.modules.library.models import MediaFile
        from fetchbox.modules.storage.models import Destination

        async with self.db.sessionmaker() as s:
            rows = await s.execute(
                select(Destination.path, MediaFile.relative_path)
                .join(Destination, Destination.id == MediaFile.destination_id)
                .order_by(MediaFile.id.desc())
                .limit(LOCAL_FILES)
            )
            return [(str(a), str(b)) for a, b in rows.all()]


def folder_of(path: str) -> str:
    return str(PurePath(path).parent)
