"""Metadata lookup through the configured provider (TMDB), with a small TTL cache."""

from __future__ import annotations

import asyncio
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Awaitable
from typing import Any

import httpx
import structlog

from fetchbox.core.errors import ProblemError
from fetchbox.core.providers import HealthStatus
from fetchbox.modules.system.config import ConfigService, SystemConfig
from fetchbox.providers.metadata import (
    SOURCE_LANGUAGES,
    LocalText,
    MediaKind,
    MetadataError,
    MetadataProvider,
    MovieDetail,
    PersonHit,
    SeriesDetail,
    TitleSummary,
    episode_name,
    summary_of,
)
from fetchbox.providers.metadata.episodes import EpisodeHit, EpisodeSearch
from fetchbox.providers.metadata.open import OpenProvider
from fetchbox.providers.metadata.tmdb import TmdbProvider, TmdbSettings
from fetchbox.providers.metadata.tvdb import TvdbClient, TvdbError

DETAIL_TTL = 3600.0
log = structlog.get_logger(__name__)
SEARCH_TTL = 300.0
MAX_PEOPLE = 8  # (Add's row of faces)
# TMDB's popularity for someone shown by part of their name: "nolan" finds Christopher Nolan,
# "dune" or "matrix" no one (people named so, but hardly known); a whole name always does
WELL_KNOWN = 1.0


def _words(text: str) -> list[str]:
    """Lowercase words without accents: "Ren\u00e9e" -> "renee"."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in plain if not unicodedata.combining(c)).replace("-", " ").split()


def _whole(name: str, words: list[str]) -> bool:
    """Someone's whole name typed, first and last at least ("kelly reichardt"; not just
    "greta", which a hardly known Greta's whole name is too)."""
    return len(words) > 1 and sorted(_words(name)) == sorted(words)


def _has_words(name: str, words: list[str]) -> bool:
    """Each word searched for starts a word of the name: "villen" finds Denis Villeneuve;
    someone TMDB matched by another name they're known by is left out."""
    have = _words(name)
    return all(any(h.startswith(w) for h in have) for w in words)


CACHE_SIZE = 512
FIX_URL = "/settings/metadata#tmdb"


class _TTLCache:
    def __init__(self, size: int) -> None:
        self.size = size
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()

    def get(self, key: Any) -> Any | None:
        hit = self._data.get(key)
        if hit is None or hit[0] < time.monotonic():
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return hit[1]

    def put(self, key: Any, value: Any, ttl: float) -> None:
        self._data[key] = (time.monotonic() + ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self.size:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()


def problem(exc: MetadataError) -> ProblemError:
    status, title = {
        "not_found": (404, "Not Found"),
        "rate_limited": (503, "Service Unavailable"),
        "auth": (502, "Bad Gateway"),
        "unavailable": (502, "Bad Gateway"),
    }[exc.kind]
    return ProblemError(status, title, exc.message, slug=f"metadata-{exc.kind.replace('_', '-')}")


async def _or_none[T](work: Awaitable[T]) -> T | None:
    """What ``work`` gives, None when the source fails (MetadataError)."""
    try:
        return await work
    except MetadataError:
        return None


class DiscoveryService:
    def __init__(self, config: ConfigService) -> None:
        self.config = config
        self._transport: httpx.AsyncBaseTransport | None = None  # tests inject a mock
        self._provider: MetadataProvider | None = None
        self._tvdb: TvdbClient | None = None
        self._local: dict[str, TmdbProvider] = {}  # TMDB in another language, by language
        self._cache = _TTLCache(CACHE_SIZE)
        config.on_change(self._reset)

    @property
    def transport(self) -> httpx.AsyncBaseTransport | None:
        return self._transport

    @transport.setter
    def transport(self, value: httpx.AsyncBaseTransport | None) -> None:
        """A new transport (tests): the clients made with the old one are dropped, and what
        they found, so the next request goes through the new one."""
        self._transport = value
        self._provider = None
        self._tvdb = None
        self._local = {}
        self._cache.clear()

    async def _reset(self, _cfg: SystemConfig) -> None:
        await self.aclose()
        self._cache.clear()  # language may have changed

    async def aclose(self) -> None:
        if self._provider is not None:
            await self._provider.aclose()
            self._provider = None
        if self._tvdb is not None:
            await self._tvdb.aclose()
            self._tvdb = None
        for p in self._local.values():
            await p.aclose()
        self._local = {}

    def tvdb(self) -> TvdbClient | None:
        """The TVDB client when a TVDB key is set (optional), else None."""
        cfg = self.config.current.tvdb
        if cfg.api_key is None:
            return None
        if self._tvdb is None:
            self._tvdb = TvdbClient(
                cfg.api_key.get_secret_value(),
                cfg.pin.get_secret_value() if cfg.pin else None,
                transport=self.transport,
            )
        return self._tvdb

    async def absolute_numbers(self, tvdb_id: int | None) -> dict[tuple[int, int], int]:
        """Absolute episode numbers from TVDB; empty without a key, an id, or on errors
        (logged: a refresh never fails over this)."""
        client = self.tvdb()
        if client is None or not tvdb_id:
            return {}
        key = ("absolute", tvdb_id)
        if (hit := self._cache.get(key)) is not None:
            return dict(hit)
        try:
            out = await client.absolute_numbers(tvdb_id)
        except TvdbError as exc:
            log.warning("tvdb.failed", tvdb_id=tvdb_id, error=exc.message)
            return {}
        self._cache.put(key, out, DETAIL_TTL)
        return out

    @property
    def configured(self) -> bool:
        """Movies and shows can be looked up: always (TMDB with a key, else key-free)."""
        return True

    @property
    def tmdb_key(self) -> bool:
        """A TMDB key is set: TMDB, the fuller experience (else TVmaze and Wikidata)."""
        return self.config.current.tmdb.api_key is not None

    def provider(self) -> MetadataProvider:
        if self._provider is None:
            tmdb = self.config.current.tmdb
            if tmdb.api_key is None:  # the default: no key needed
                self._provider = OpenProvider(transport=self.transport)
            else:
                settings = TmdbSettings(
                    api_key=tmdb.api_key, language=tmdb.language, include_adult=tmdb.include_adult
                )
                self._provider = TmdbProvider(settings, transport=self.transport)
        return self._provider

    async def search(self, q: str, kind: MediaKind, year: int | None) -> list[TitleSummary]:
        key = ("search", kind, q.strip().lower(), year)
        if (hit := self._cache.get(key)) is not None:
            return list(hit)
        try:
            out = await self.provider().search(q, kind, year)
        except MetadataError as exc:
            raise problem(exc) from None
        self._cache.put(key, out, SEARCH_TTL)
        return out

    async def about(self, q: str, kind: MediaKind) -> tuple[list[str], list[TitleSummary]]:
        """Movies or shows about a subject ("food": Chef, The Menu, ...): TMDB's subject
        keywords that are those words, or have them as a whole word ("food truck"), and the
        titles tagged with any of them, most popular first; (the subjects used, the titles).
        None without a TMDB key, for words that aren't a subject, or when TMDB fails (the
        name search is the one that matters)."""
        provider = self.provider()
        words = _words(q)
        if not isinstance(provider, TmdbProvider) or not words:
            return [], []
        key = ("about", kind, " ".join(words))
        if (hit := self._cache.get(key)) is not None:
            return list(hit[0]), list(hit[1])
        try:
            whole = " ".join(words)
            picked = pick_subjects(whole, await provider.keywords(whole))
            names = [n for _, n in picked]
            each = [w for w in words if w not in FILLER]
            if len(each) > 1 and not any(n.casefold() == whole for n in names):
                titles, names = await self._several(provider, kind, each)
            else:
                titles = await provider.about(kind, [i for i, _ in picked]) if picked else []
        except MetadataError as exc:
            log.warning("about_search.failed", error=exc.message)
            return [], []
        out = (names, titles)
        self._cache.put(key, out, SEARCH_TTL)
        return list(out[0]), list(out[1])

    async def _several(
        self, provider: TmdbProvider, kind: MediaKind, words: list[str]
    ) -> tuple[list[TitleSummary], list[str]]:
        """Titles for several words ("romantic chocolate", "food or cooking"): a word that's
        a genre is that genre ("romantic": Romance), the others their subjects. Those with
        every word first (Romance films tagged chocolate: Chocolat), then those with any;
        (the titles, the genres and subjects used)."""
        genres = {**await provider.genres(kind), **await provider.genres_en(kind)}
        genre_ids: list[int] = []
        groups: list[list[tuple[int, str]]] = []
        names: list[str] = []
        for w in words:
            g = genre_of(w, genres)
            if g is not None:
                if g not in genre_ids:
                    genre_ids.append(g)
                    names.append(genres[g])
                continue
            group = pick_subjects(w, await provider.keywords(w))[:PER_WORD]
            if group:
                groups.append(group)
                names += [n for _, n in group if n not in names]
        if not groups and not genre_ids:
            return [], []
        out: list[TitleSummary] = []
        if len(groups) + (1 if genre_ids else 0) > 1:  # every word: one subject of each
            out = await provider.about(kind, [g[0][0] for g in groups], all_of=True,
                                       genre_ids=genre_ids)  # fmt: skip
        anyof = [i for g in groups for i, _ in g]
        if anyof:  # then any of them (in the genres, when some words were genres)
            more = await provider.about(kind, anyof, genre_ids=genre_ids)
            if not more and genre_ids:
                more = await provider.about(kind, anyof)
            out += [t for t in more if t.tmdb_id not in {o.tmdb_id for o in out}]
        return out, names[:MAX_SUBJECTS_ALL]

    async def episodes(self, q: str) -> list[tuple[EpisodeHit, TitleSummary]]:
        """TV episodes by name (Wikidata's: "Ozymandias", Breaking Bad's S5 E14), each with
        its show as a search result would give it (to add it for just that episode); up to
        5. None when Wikidata fails (the shows' search is the one that matters), and a show
        that can't be read is left out."""
        key = ("episodes", q.strip().lower())
        if (hit := self._cache.get(key)) is not None:
            return list(hit)
        finder = EpisodeSearch(transport=self.transport)
        try:
            found = await finder.search(q)
        except MetadataError:
            return []
        finally:
            await finder.aclose()
        shows = await asyncio.gather(
            *(self.series_quick(t) for t in dict.fromkeys(h.tmdb_id for h in found)),
            return_exceptions=True,
        )
        # (a show that can't be read: its episodes left out)
        by_id = {s.tmdb_id: summary_of(s) for s in shows if isinstance(s, SeriesDetail)}
        out = [(h, by_id[h.tmdb_id]) for h in found if h.tmdb_id in by_id]
        self._cache.put(key, out, SEARCH_TTL)
        return out

    async def people(self, q: str) -> list[PersonHit]:
        """People whose name has the words searched for, for Add's search: actors,
        directors, writers known for something (the well known, or anyone whose whole name
        it is). None without a TMDB key, or when TMDB fails (the titles' search is the one
        that matters: it says so itself)."""
        provider = self.provider()
        words = _words(q)
        if not isinstance(provider, TmdbProvider) or not words:
            return []
        key = ("people", " ".join(words))
        if (hit := self._cache.get(key)) is not None:
            return list(hit)
        try:
            found = await provider.search_people(q)
        except MetadataError as exc:
            log.warning("people_search.failed", error=exc.message)
            return []
        out = [
            p
            for p in found
            if p.known_titles
            and _has_words(p.name, words)
            and (p.popularity >= WELL_KNOWN or _whole(p.name, words))
        ]
        out = out[:MAX_PEOPLE]
        self._cache.put(key, out, SEARCH_TTL)
        return out

    async def movie(self, tmdb_id: int, *, fresh: bool = False) -> MovieDetail:
        key = ("movie", tmdb_id)
        if not fresh and (hit := self._cache.get(key)) is not None:
            return hit  # type: ignore[no-any-return]
        try:
            out = await self.provider().get_movie(str(tmdb_id))
        except MetadataError as exc:
            raise problem(exc) from None
        self._cache.put(key, out, DETAIL_TTL)
        return out

    async def series(self, tmdb_id: int, *, fresh: bool = False) -> SeriesDetail:
        key = ("series", tmdb_id)
        if not fresh and (hit := self._cache.get(key)) is not None:
            return hit  # type: ignore[no-any-return]
        try:
            out = await self.provider().get_series(str(tmdb_id))
        except MetadataError as exc:
            raise problem(exc) from None
        self._cache.put(key, out, DETAIL_TTL)
        return out

    async def series_quick(self, tmdb_id: int) -> SeriesDetail:
        """The show without its episodes, from one request where its source can (TMDB);
        else as ``series``."""
        provider = self.provider()
        if not isinstance(provider, TmdbProvider):
            return await self.series(tmdb_id)
        try:
            return await provider.get_series(str(tmdb_id), episodes=False)
        except MetadataError as exc:
            raise problem(exc) from None

    # ---- for people reading Fetchbox in another language (display only) ------------------

    def local_provider(self, lang: str | None) -> TmdbProvider | None:
        """TMDB asked in ``lang`` (with a key; none for English or a language it can't)."""
        tmdb = self.config.current.tmdb
        if not lang or lang not in SOURCE_LANGUAGES or tmdb.api_key is None:
            return None
        if lang not in self._local:
            self._local[lang] = TmdbProvider(TmdbSettings(
                api_key=tmdb.api_key, language=SOURCE_LANGUAGES[lang].tmdb,
                include_adult=tmdb.include_adult,
            ), transport=self.transport)  # fmt: skip
        return self._local[lang]

    async def local_summaries(
        self, lang: str, wanted: list[tuple[MediaKind, int]]
    ) -> dict[str, LocalText]:
        """Titles' names, overviews and posters in ``lang`` ("movie:603" -> them), for
        search results and trending; none without a TMDB key, or where nothing is."""
        local = self.local_provider(lang)
        if local is None:
            return {}
        gate = asyncio.Semaphore(6)

        async def one(kind: MediaKind, tmdb_id: int) -> tuple[str, LocalText | None]:
            key = ("local", lang, kind, tmdb_id)
            if (hit := self._cache.get(key)) is None:
                async with gate:
                    try:
                        hit = await local.local_text(kind, tmdb_id, lang, episodes=False)
                    except MetadataError:
                        return f"{kind}:{tmdb_id}", None
                self._cache.put(key, hit, DETAIL_TTL)
            return f"{kind}:{tmdb_id}", hit

        found = await asyncio.gather(*(one(k, i) for k, i in dict.fromkeys(wanted)))
        return {key: t for key, t in found
                if t is not None and (t.name or t.overview or t.poster_url)}  # fmt: skip

    async def local_detail(
        self, kind: MediaKind, tmdb_id: int, lang: str
    ) -> MovieDetail | SeriesDetail:
        """A title's details for showing to someone reading in ``lang``: the English ones,
        with what TMDB has in that language in their place (name, overview, tagline,
        genres, poster, cast's characters and names, trailer, seasons' and episodes'
        names)."""
        local = self.local_provider(lang)
        key = ("local-detail", lang, kind, tmdb_id)
        if local is not None and (hit := self._cache.get(key)) is not None:
            return hit  # type: ignore[no-any-return]
        english: Awaitable[MovieDetail | SeriesDetail] = (
            self.movie(tmdb_id) if kind == "movie" else self.series(tmdb_id)
        )
        if local is None:
            return await english
        theirs_detail: Awaitable[MovieDetail | SeriesDetail] = (
            local.get_movie(str(tmdb_id)) if kind == "movie" else local.get_series(str(tmdb_id))
        )
        # the English and that language's at once (each its own requests to TMDB); English
        # only, should that language's fail
        en, text, other = await asyncio.gather(
            english,
            _or_none(local.local_text(kind, tmdb_id, lang, episodes=False)),
            _or_none(theirs_detail),
        )  # fmt: skip
        if text is None or other is None:
            return en
        theirs = {c.tmdb_id: c for c in other.cast if c.tmdb_id}
        # people's names: as TMDB's cast in that language writes them, else as they're
        # also known (TMDB's person page), else as they are
        named = {i: c.name for i, c in theirs.items() if local.written_in(lang, c.name)}
        rest = [c.tmdb_id for c in en.cast if c.tmdb_id and c.tmdb_id not in named]
        for i, n in zip(rest, await asyncio.gather(*(local.person_name(i, lang) for i in rest)),
                        strict=True):  # fmt: skip
            if n:
                named[i] = n
        cast = [
            c.model_copy(update={
                "name": named.get(c.tmdb_id or 0) or c.name,
                "character": (theirs[c.tmdb_id].character if c.tmdb_id in theirs else None)
                or c.character,
            })
            for c in en.cast
        ]  # fmt: skip
        update: dict[str, Any] = {
            "name": text.name or en.name,
            "overview": text.overview or en.overview,
            "tagline": text.tagline or en.tagline,
            "genres": text.genres or en.genres,
            "poster_url": text.poster_url or en.poster_url,
            "cast": cast,
            # trailers in that language, else the English ones (each season's the same)
            "trailer_url": other.trailer_url or en.trailer_url,
            "trailers": other.trailers or en.trailers,
        }
        if isinstance(en, SeriesDetail) and isinstance(other, SeriesDetail):
            seasons = {s.number: s for s in other.seasons}
            update["seasons"] = [
                s.model_copy(update={
                    "name": (seasons[s.number].name if s.number in seasons else None) or s.name,
                    "trailers": (seasons[s.number].trailers if s.number in seasons else [])
                    or s.trailers,
                    "episodes": [
                        e.model_copy(update={"name": episode_name(next((x.name for x in
                            seasons[s.number].episodes if x.number == e.number), None)
                            if s.number in seasons else None) or e.name})
                        for e in s.episodes
                    ],
                })
                for s in en.seasons
            ]  # fmt: skip
        out = en.model_copy(update=update)
        self._cache.put(key, out, DETAIL_TTL)
        return out

    async def health(self) -> HealthStatus:
        res = await self.provider().test()
        if not res.ok:
            return HealthStatus(status="error", message=res.message)
        if not self.tmdb_key:
            return HealthStatus(status="ok", message=f"{res.message}; a TMDB key adds posters "
                                "for every movie, backdrops and release dates by kind")  # fmt: skip
        return HealthStatus(status="ok", message=res.message)


MAX_SUBJECTS = 6
MAX_SUBJECTS_ALL = 9  # several words' subjects together
PER_WORD = 3  # each word's best few, so every word is heard
# Words that join or frame subjects, not subjects themselves ("food or cooking movies")
FILLER = frozenset({"or", "and", "&", "the", "a", "an", "of", "about", "with", "related",
                    "movie", "movies", "film", "films", "show", "shows", "tv", "series",
                    "music", "album", "albums", "songs"})  # fmt: skip


def pick_subjects(q: str, found: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Of TMDB's keywords for the words, the subjects they mean: the words themselves (or
    with an s), then those that have them as a whole word, shortest first ("food", "food
    truck", "fast food"); up to six. None when no keyword is the words or holds them."""
    want = q.casefold().strip()
    forms = {want, want + "s", want.removesuffix("s")}
    exact = [(i, n) for i, n in found if n.casefold() in forms]
    holding = [(i, n) for i, n in found
               if (i, n) not in exact and len(n.split()) <= 3
               and f" {want} " in f" {n.casefold()} "]  # fmt: skip
    holding.sort(key=lambda x: len(x[1]))
    return (exact + holding)[:MAX_SUBJECTS]


def genre_of(word: str, genres: dict[int, str]) -> int | None:
    """The genre a word is ("romantic": Romance, "scifi" no, "science": Science Fiction):
    its name, or one sharing its first five letters with the word; None otherwise."""
    w = word.casefold()
    for gid, name in genres.items():
        first = name.casefold().split()[0] if name else ""
        if not first:
            continue
        if w == first or (len(w) >= 5 and len(first) >= 5 and w[:5] == first[:5]):
            return gid
    return None
