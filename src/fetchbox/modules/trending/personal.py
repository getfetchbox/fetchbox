"""Explore's rows for you, beside everyone's: more like what you watched lately, and what's
missing from the film series and shows you have.

"Because you watched": a few picked at random from your media server's Continue Watching
and the titles watched last (Plex, Jellyfin, Emby: a friend's own account; an admin's:
anyone's on the servers), each show once; picked again each day, so the rows stay put
while you browse. Made up with the titles added to the library last ("Because you have");
TMDB's recommendations for each (a TMDB key's only), without what's in the library or in a
row above.

Music's the same way: "Because you listened to", artists picked from what was played last
(or the artists added last), each row the albums of Deezer's artists like them (each
artist's most played), without the artists in the library.

"Complete it": the films missing from the series of the movies you have (TMDB's
collections; without a key, Wikidata's series), or the sequels, prequels and spin-offs of
the shows you have (Wikidata's); out already, the series you have most of first. Looked up
in the background (title by title, each kept a day), so the page never waits for it: it
shows once read.

The media servers' history and the recommendations are waited on a moment at most; a
slow one is shown next time."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

import structlog

from fetchbox.providers.metadata.deezer import Deezer, plain
from fetchbox.providers.metadata.tmdb import TmdbProvider

if TYPE_CHECKING:
    from fetchbox.modules.discovery.related import Related
    from fetchbox.modules.discovery.service import DiscoveryService
    from fetchbox.modules.integrations.service import IntegrationsService
    from fetchbox.modules.media.service import MediaService
    from fetchbox.modules.trending.explore import ExploreItem, ExploreRow
    from fetchbox.modules.trending.shelves import ShelfItem, ShelfRow

log = structlog.get_logger(__name__)
Video = Literal["movie", "series"]
WATCHED_KEEP = 900.0  # s: a person's history, read again after
RECS_KEEP = 6 * 3600.0  # a title's recommendations
COMPLETE_KEEP = 24 * 3600.0  # the gaps, looked for again after (or when the library changes)
FAILED_KEEP = 300.0  # something that couldn't be read: asked again after
WAIT = 3.0  # s: the most the page waits on the history or the recommendations
SEEDS = 3  # "because" rows at most
POOL = 25  # the titles watched last (from each server) the rows are picked from
SCAN = 400  # the library's titles looked at for gaps, the latest added first
AT_ONCE = 4  # titles' series looked up at a time
LIKE = 15  # artists in a music row at most (Deezer's like the one picked)
NOT_AN_ARTIST = {"various artists", "various", "soundtrack", "unknown artist"}


@dataclass(frozen=True)
class Who:
    """Whose history: a person's own account on their media server (Plex: their name; the
    others: their id), anyone's on the servers (``everyone``: an admin), or no one's."""

    media_kind: str | None = None
    user_id: str | None = None
    user_name: str | None = None
    everyone: bool = False

    def key(self) -> tuple[str, ...]:
        return (self.media_kind or "", self.user_id or "", self.user_name or "",
                "all" if self.everyone else "")  # fmt: skip

    @property
    def any(self) -> bool:
        return self.everyone or bool(self.media_kind and (self.user_id or self.user_name))


def _tid(t: Any) -> int:
    return int(t.tmdb_id or 0)


class Personal:
    def __init__(
        self,
        discovery: DiscoveryService,
        media: MediaService,
        related: Related | None,
        integrations: IntegrationsService | None,
    ) -> None:
        self.discovery = discovery
        self.media = media
        self.related = related
        self.integrations = integrations
        self._kept: dict[tuple[Any, ...], tuple[float, Any]] = {}
        self._tasks: dict[tuple[Any, ...], asyncio.Task[Any]] = {}
        # the gaps found, by type: when, for which library (its TMDB ids), and the titles
        self._gaps: dict[str, tuple[float, frozenset[int], list[ExploreItem]]] = {}  # (_source)
        self.today: Callable[[], date] = date.today  # tests: a fixed day

    async def stop(self) -> None:
        for t in list(self._tasks.values()):
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    def _start(self, key: tuple[Any, ...], make: Callable[[], Awaitable[Any]]) -> asyncio.Task[Any]:
        task = self._tasks.get(key)
        if task is None or task.done():
            task = asyncio.create_task(self._fill(key, make), name=f"explore-{key[0]}")
            self._tasks[key] = task
        return task

    async def _fill(self, key: tuple[Any, ...], make: Callable[[], Awaitable[Any]]) -> Any:
        try:
            value = await make()
        except Exception as exc:  # (a source down: none this time, asked again in a while)
            log.info("explore.personal_failed", what=key[0], error=repr(exc))
            self._kept[key] = (time.monotonic() - self._keep(key) + FAILED_KEEP, None)
            return None
        self._kept[key] = (time.monotonic(), value)
        return value

    @staticmethod
    def _keep(key: tuple[Any, ...]) -> float:
        return WATCHED_KEEP if key[0] == "watched" else RECS_KEEP

    async def _cached(self, key: tuple[Any, ...], make: Callable[[], Awaitable[Any]]) -> Any:
        """Kept, else read (waited on WAIT seconds at most: then None, kept when it comes);
        an old one is given while it's read again."""
        hit = self._kept.get(key)
        if hit is not None and time.monotonic() - hit[0] < self._keep(key):
            return hit[1]
        task = self._start(key, make)
        if hit is not None:
            return hit[1]
        try:
            async with asyncio.timeout(WAIT):
                return await asyncio.shield(task)
        except TimeoutError:
            return None

    # ---- the rows -----------------------------------------------------------------------------

    async def rows(self, kind: Video, who: Who) -> list[ExploreRow]:
        titles = [t for t in await self.media.all_titles() if t.kind == kind and t.tmdb_id]
        # what you have: in the library or on your media server (Plex: not missing either)
        owned = {_tid(t) for t in titles} | await self._on_server(kind)
        from fetchbox.modules.trending.explore import MIN_ROW, ExploreRow

        # (the gaps keep theirs: the "because" rows go without them)
        gaps = self._complete(kind, titles, owned)
        if len(gaps) < MIN_ROW:
            gaps = []
        because = await self._because(kind, who, titles, owned | {i.tmdb_id for i in gaps})
        return [*because, *([ExploreRow(key="complete", items=gaps)] if gaps else [])]

    async def _on_server(self, kind: Video) -> set[int]:
        """The TMDB ids of what the media servers have (kept by the integrations; a slow
        server isn't waited on past WAIT: none this time)."""
        integrations = self.integrations
        if integrations is None or not hasattr(integrations, "have"):
            return set()
        task = self._start(("server", kind), lambda: integrations.have(kind))
        try:
            async with asyncio.timeout(WAIT):
                got = await asyncio.shield(task)
        except TimeoutError:
            return set()
        ids = got[1] if got else set()
        return {int(i[7:]) for i in ids if i.startswith("tmdb://") and i[7:].isdigit()}

    async def _because(
        self, kind: Video, who: Who, titles: list[Any], skip: set[int]
    ) -> list[ExploreRow]:
        """Up to SEEDS rows: each without what's in the library, the gaps' row (``skip``)
        or a row above."""
        from fetchbox.modules.trending.explore import MIN_ROW, Explore, ExploreRow

        tmdb = self.discovery.provider()
        if not isinstance(tmdb, TmdbProvider):
            return []
        watched: list[tuple[int, str]] = []
        if who.any and self.integrations is not None:

            def history() -> Awaitable[list[tuple[int, str]]]:
                return self._watched(kind, who, titles)

            watched = await self._cached(("watched", kind, *who.key()), history) or []
        seeds = [(i, n, True) for i, n in self._pick(kind, who, watched)]
        for t in sorted(titles, key=lambda t: t.added_at, reverse=True):
            if len(seeds) >= SEEDS:
                break
            if all(_tid(t) != s[0] for s in seeds):
                seeds.append((_tid(t), t.name, False))
        seeds = seeds[:SEEDS]
        what = "movie" if kind == "movie" else "tv"

        def recs(i: int) -> Callable[[], Awaitable[list[ExploreItem]]]:
            return lambda: Explore._tmdb_list(tmdb, kind, f"/{what}/{i}/recommendations")

        lists = await asyncio.gather(
            *(self._cached(("recs", kind, i), recs(i)) for i, _, _ in seeds)
        )
        rows: list[ExploreRow] = []
        shown = set(skip)
        for (seed, name, was_watched), items in zip(seeds, lists, strict=True):
            # (each once: a page lists an item once, or it can't be shown at all)
            firsts = {x.tmdb_id: x for x in reversed(items or [])}  # (the first of each)
            mine = [x.model_copy() for x in items or [] if firsts[x.tmdb_id] is x
                    and x.tmdb_id not in shown | {seed}]  # fmt: skip
            if len(mine) < MIN_ROW:
                continue
            shown |= {x.tmdb_id for x in mine}
            rows.append(ExploreRow(key="because", because=name, watched=was_watched, items=mine))
        return rows

    def _pick[T: tuple[Any, str]](self, kind: str, who: Who, watched: list[T]) -> list[T]:
        """SEEDS of them at random, the same all day (a title watched meanwhile takes a
        place only if it would have been picked)."""
        day = f"{self.today().isoformat()}:{kind}:{'|'.join(who.key())}"

        def rank(w: T) -> bytes:
            return hashlib.sha256(f"{day}:{w[0]}".encode()).digest()

        return sorted(watched, key=rank)[:SEEDS]

    async def _watched(self, kind: Video, who: Who, titles: list[Any]) -> list[tuple[int, str]]:
        """The movies or shows on Continue Watching and watched lately (TMDB id, name), each
        once: by the library's own ids when it has them (its name), else the server's TMDB
        id."""
        assert self.integrations is not None
        got = await self.integrations.recently_watched(
            kind, media_kind=None if who.everyone else who.media_kind,
            user_id=None if who.everyone else who.user_id,
            user_name=None if who.everyone else who.user_name, limit=POOL, resume=True,
        )  # fmt: skip
        mine: dict[str, tuple[int, str]] = {}
        for t in titles:
            mine[f"tmdb://{t.tmdb_id}"] = (_tid(t), t.name)
            if getattr(t, "imdb_id", None):
                mine[f"imdb://{str(t.imdb_id).lower()}"] = (_tid(t), t.name)
            if getattr(t, "tvdb_id", None):
                mine[f"tvdb://{t.tvdb_id}"] = (_tid(t), t.name)
        out: list[tuple[int, str]] = []
        for w in got:
            hit = next((mine[g] for g in w.guids if g in mine), None)
            if hit is None:
                ids = [g[7:] for g in w.guids if g.startswith("tmdb://") and g[7:].isdigit()]
                hit = (int(ids[0]), w.name) if ids and w.name else None
            if hit and all(hit[0] != o[0] for o in out):
                out.append(hit)
        return out

    # ---- music's ------------------------------------------------------------------------------

    async def music_rows(self, who: Who) -> list[ShelfRow]:
        """Up to SEEDS "because" rows: artists picked from what this person played last
        (made up with the artists added last), each the albums of Deezer's artists like
        them; without the artists in the library or in a row above."""
        from fetchbox.modules.trending.shelves import MIN_ROW, ShelfRow

        titles = [t for t in await self.media.all_titles() if t.kind == "music"]
        heard: list[tuple[str, str]] = []
        if who.any and self.integrations is not None:

            def history() -> Awaitable[list[tuple[str, str]]]:
                return self._listened(who)

            heard = await self._cached(("watched", "music", *who.key()), history) or []
        seeds = [(n, True) for _, n in self._pick("music", who, heard)]
        for t in sorted(titles, key=lambda t: t.added_at, reverse=True):
            if len(seeds) >= SEEDS:
                break
            if all(t.name.casefold() != s[0].casefold() for s in seeds):
                seeds.append((t.name, False))

        def like(name: str) -> Callable[[], Awaitable[list[ShelfItem]]]:
            return lambda: self._like(name)

        lists = await asyncio.gather(
            *(self._cached(("recs", "music", n.casefold()), like(n)) for n, _ in seeds)
        )
        shown = {t.name.casefold() for t in titles}
        rows: list[ShelfRow] = []
        for (name, played), items in zip(seeds, lists, strict=True):
            skip = shown | {name.casefold()}
            # (each album once: Deezer's lists can have one twice, and a row can't show that)
            firsts = {x.key: x for x in reversed(items or [])}  # (the first of each)
            mine = [x.model_copy(deep=True) for x in items or [] if firsts[x.key] is x
                    and x.byline.casefold() not in skip]  # fmt: skip
            if len(mine) < MIN_ROW:
                continue
            shown |= {x.byline.casefold() for x in mine}
            rows.append(ShelfRow(key="because", because=name, watched=played, items=mine))
        return rows

    async def _listened(self, who: Who) -> list[tuple[str, str]]:
        """The artists played last (name casefolded, name), each once."""
        assert self.integrations is not None
        got = await self.integrations.recently_watched(
            "music", media_kind=None if who.everyone else who.media_kind,
            user_id=None if who.everyone else who.user_id,
            user_name=None if who.everyone else who.user_name, limit=POOL,
        )  # fmt: skip
        out: dict[str, str] = {}
        for w in got:
            k = w.name.casefold().strip()
            if k and k not in NOT_AN_ARTIST:
                out.setdefault(k, w.name)
        return list(out.items())

    async def _like(self, name: str) -> list[ShelfItem]:
        """Albums of the artists like ``name`` (Deezer's: found by its name), each artist's
        most played; none when Deezer doesn't know them."""
        from fetchbox.modules.trending.shelves import Shelves

        dz = Deezer()
        try:
            want = plain(name).casefold()
            found = [a for a in await dz.artists(name, 5)
                     if a.id and plain(a.name).casefold() == want]  # fmt: skip
            if not found:
                return []
            alike = await dz.related_to(found[0].id, LIKE)
            gate = asyncio.Semaphore(AT_ONCE)

            async def best(artist: int) -> ShelfItem | None:
                async with gate:
                    with contextlib.suppress(Exception):
                        albums = await dz.artist_albums(artist, 5)
                        top = next((a for a in albums if a.cover), None)
                        return Shelves._deezer_item(top) if top else None
                return None

            got = await asyncio.gather(*(best(i) for i, _, _ in alike))
        finally:
            await dz.aclose()
        return [i for i in got if i is not None]

    def _complete(self, kind: Video, titles: list[Any], owned: set[int]) -> list[ExploreItem]:
        """The gaps found (none yet: looked for in the background, shown once found)."""
        if self.related is None:
            return []
        hit = self._gaps.get(self._source(kind))
        fresh = hit is not None and time.monotonic() - hit[0] < COMPLETE_KEEP
        if not fresh or hit is None or hit[1] != frozenset(owned):
            self._start(("complete", self._source(kind)),
                        lambda: self._find_gaps(kind, titles, owned))  # fmt: skip
        return [i.model_copy() for i in (hit[2] if hit else []) if i.tmdb_id not in owned]

    def _source(self, kind: Video) -> str:
        """The type and where its series come from (a TMDB key added: looked for again)."""
        return f"{kind}:{'tmdb' if isinstance(self.discovery.provider(), TmdbProvider) else 'open'}"

    async def warm(self, kind: Video) -> None:
        """Look for the gaps now (at start, in the background)."""
        titles = [t for t in await self.media.all_titles() if t.kind == kind and t.tmdb_id]
        self._complete(kind, titles, {_tid(t) for t in titles})

    async def _find_gaps(self, kind: Video, titles: list[Any], owned: set[int]) -> None:
        from fetchbox.modules.trending.explore import ROW_ITEMS, ExploreItem

        assert self.related is not None
        related = self.related
        latest = sorted(titles, key=lambda t: t.added_at, reverse=True)[:SCAN]
        gate = asyncio.Semaphore(AT_ONCE)

        async def one(t: Any) -> tuple[Any, list[Any]]:
            async with gate:
                try:
                    _, parts = await related.series_of(kind, _tid(t))
                except Exception as exc:
                    log.debug("explore.series_unknown", tmdb_id=t.tmdb_id, error=repr(exc))
                    return t, []
            return t, parts

        today = self.today()

        def out(p: Any) -> bool:
            if p.released is not None:
                return bool(p.released <= today)
            return p.year is not None and p.year < today.year

        found: list[tuple[int, float, list[Any]]] = []  # how many you have, added, missing
        seen: set[frozenset[int]] = set()
        for t, parts in await asyncio.gather(*(one(t) for t in latest)):
            ids = frozenset({p.tmdb_id for p in parts} | {_tid(t)})
            if len(ids) < 2 or ids in seen:  # (the same series again, from another of it)
                continue
            seen.add(ids)
            missing = [p for p in parts if p.tmdb_id not in owned and out(p)]  # (a poster or not)
            if missing:
                found.append((len(ids & owned), t.added_at.timestamp(), missing))
        found.sort(key=lambda f: (-f[0], -f[1]))
        items: list[ExploreItem] = []
        for _, _, missing in found:
            for p in missing:
                if all(p.tmdb_id != i.tmdb_id for i in items):
                    items.append(ExploreItem(**p.model_dump(include=set(ExploreItem.model_fields))))
        self._gaps[self._source(kind)] = (time.monotonic(), frozenset(owned), items[:ROW_ITEMS])
