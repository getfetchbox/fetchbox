"""Music on YouTube: what a music card plays as it's previewed (as a film's trailer), and
the YouTube link on an artist's or album's dialog and page. Free, no key: Wikidata.

- The video: the artist's best-known song (the one most Wikipedias have a page on) that
  Wikidata gives a YouTube video, its official one; an album's: of its songs. One gone
  since is passed over (YouTube's oEmbed says), and one that plays inside other sites comes
  before one that plays only on YouTube. Found by id
  only (the artist's MusicBrainz or Deezer id; the album's MusicBrainz or Deezer id, else its
  name among that artist's own albums), so never a namesake's.
- The link: the artist's YouTube channel (Wikidata's, else MusicBrainz's); the album's
  playlist on YouTube (Wikidata's); else a YouTube search for it, so there's always one.

Each answer is kept in the data folder (found: 30 days; nothing there: 3 days), so it's
looked up once; one that couldn't be asked now (Wikidata or MusicBrainz busy, unreachable)
isn't kept, and ``later`` says so: asked again next time.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import quote_plus

import httpx
import structlog

from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.musicbrainz import MusicBrainzError
from fetchbox.providers.metadata.open import USER_AGENT

if TYPE_CHECKING:
    from fetchbox.modules.media.music import MusicService

log = structlog.get_logger(__name__)
FOUND_KEEP = 30 * 86400.0
NOTHING_KEEP = 3 * 86400.0
_ASK_FAILED = (MetadataError, MusicBrainzError, OSError)
_VIDEO = re.compile(r"^[A-Za-z0-9_-]{11}$")
_CHANNEL = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_PLAYLIST = re.compile(r"^[A-Za-z0-9_-]{10,64}$")

Sparql = Callable[[str], Awaitable[list[dict[str, Any]]]]
OEMBED = "https://www.youtube.com/oembed"
PLAYS, YOUTUBE_ONLY, GONE = "plays", "youtube_only", "gone"


async def video_state(video: str, *, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Whether a video plays inside other sites (PLAYS), only on YouTube itself (its uploader
    turned that off: YOUTUBE_ONLY), or not at all (gone, private: GONE), as YouTube's oEmbed
    says (200, 401, else). Wikidata keeps some that are gone."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0), transport=transport,
                                 headers={"User-Agent": USER_AGENT}) as http:  # fmt: skip
        try:
            r = await http.get(OEMBED, params={
                "format": "json", "url": f"https://www.youtube.com/watch?v={video}"})  # fmt: skip
        except httpx.HTTPError as exc:
            raise MetadataError(
                "unavailable", f"YouTube unreachable: {type(exc).__name__}"
            ) from None
    if r.status_code == 200:
        return PLAYS
    if r.status_code == 401:
        return YOUTUBE_ONLY
    if r.status_code in (400, 403, 404):
        return GONE
    raise MetadataError("unavailable", f"YouTube returned HTTP {r.status_code}")


class _Later(Exception):
    """Couldn't be asked now: not kept, asked again next time."""


def _literal(text: str) -> str:
    """A SPARQL string (JSON's escapes are SPARQL's)."""
    return json.dumps(text, ensure_ascii=True)


@dataclass(frozen=True)
class Music:
    """What's asked about: an artist (by MusicBrainz id and/or Deezer's), or one of their
    albums (by its MusicBrainz or Deezer id, and/or its name)."""

    artist: str = ""  # their name (a search's words)
    artist_mbid: str = ""
    deezer_artist: int = 0
    album: str = ""
    album_mbid: str = ""
    deezer_album: int = 0

    @property
    def is_album(self) -> bool:
        return bool(self.album or self.album_mbid or self.deezer_album)

    def key(self, what: str) -> str:
        who = f"{self.artist_mbid}|{self.deezer_artist}"
        if self.is_album:
            album = f"{self.album_mbid}|{self.deezer_album}|{self.album.casefold()}"
            return f"{what}:album:{who}|{album}"
        return f"{what}:artist:{who}"

    def search(self) -> str:
        words = " ".join(x for x in (self.artist, self.album) if x)
        return "https://www.youtube.com/results?search_query=" + quote_plus(words)

    def _artist_is(self, var: str) -> str:
        """The SPARQL that finds the artist (by their ids), or ""."""
        ways = []
        if self.artist_mbid:
            ways.append(f"{{ {var} wdt:P434 {_literal(self.artist_mbid)} }}")
        if self.deezer_artist:
            ways.append(f"{{ {var} wdt:P2722 {_literal(str(self.deezer_artist))} }}")
        return " UNION ".join(ways)

    def _album_is(self, var: str) -> str:
        """The SPARQL that finds the album (by its ids, else its name among the artist's), or
        ""."""
        ways = []
        if self.album_mbid:
            ways.append(f"{{ {var} wdt:P436 {_literal(self.album_mbid)} }}")
        if self.deezer_album:
            ways.append(f"{{ {var} wdt:P2723 {_literal(str(self.deezer_album))} }}")
        if self.album and (artist := self._artist_is("?by")):
            name = _literal(self.album.casefold())
            same = f'FILTER(LANG(?name) = "en" && LCASE(STR(?name)) = {name})'
            ways.append(f"{{ {artist} {var} wdt:P175 ?by; rdfs:label ?name. {same} }}")
        return " UNION ".join(ways)

    def video_query(self) -> str | None:
        if self.is_album:
            which = self._album_is("?of")
            songs = "{ ?song wdt:P361 ?of } UNION { ?of wdt:P658 ?song }"
        else:
            which = self._artist_is("?of")
            songs = "?song wdt:P175 ?of."
        if not which:
            return None
        return (f"SELECT ?video ?n WHERE {{ {which} {songs} ?song wdt:P1651 ?video. "
                "OPTIONAL { ?song wikibase:sitelinks ?n } } ORDER BY DESC(?n) LIMIT 5")  # fmt: skip

    def page_query(self) -> str | None:
        which = self._album_is("?of") if self.is_album else self._artist_is("?of")
        if not which:
            return None
        prop = "P4300" if self.is_album else "P2397"  # (a YouTube playlist; a channel)
        return f"SELECT ?id WHERE {{ {which} ?of wdt:{prop} ?id. }} LIMIT 5"


@dataclass
class Found:
    video: str | None = None  # a YouTube video id: plays in the card
    page: str | None = None  # its YouTube page (exact) ...
    search: str = ""  # ... else a YouTube search for it
    later: bool = False  # couldn't be asked now: none kept, ask again later


class MusicVideos:
    # tests: YouTube's oEmbed faked for every one, so none reaches the internet
    oembed_transport: ClassVar[httpx.AsyncBaseTransport | None] = None

    def __init__(
        self, folder: Path, music: MusicService, sparql: Sparql | None = None,
        state: Callable[[str], Awaitable[str]] | None = None,
    ) -> None:  # fmt: skip
        self.folder = folder
        self.music = music
        self._sparql = sparql
        self._state = state or (lambda v: video_state(v, transport=self.oembed_transport))
        self._asking: dict[str, asyncio.Task[str | None]] = {}

    async def _rows(self, query: str) -> list[dict[str, Any]]:
        if self._sparql is not None:
            return await self._sparql(query)
        from fetchbox.providers.metadata.open import OpenProvider

        wd = OpenProvider()
        try:
            return await wd._sparql(query)
        finally:
            await wd.aclose()

    # ---- kept answers (a small file each) ---------------------------------------------------

    def _file(self, key: str) -> Path:
        return self.folder / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".json")

    def _kept(self, key: str) -> tuple[bool, str | None]:
        """(kept, its answer)."""
        try:
            d = json.loads(self._file(key).read_text(encoding="utf-8"))
            got, at = d.get("found"), float(d["at"])
        except (OSError, ValueError, KeyError, TypeError):
            return False, None
        if got is not None and not isinstance(got, str):
            return False, None
        if time.time() - at > (FOUND_KEEP if got else NOTHING_KEEP):
            return False, None
        return True, got

    def _keep(self, key: str, found: str | None) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            f = self._file(key)
            part = f.with_suffix(".part")
            part.write_text(json.dumps({"key": key, "found": found, "at": time.time()}),
                            encoding="utf-8")  # fmt: skip
            os.replace(part, f)
        except OSError as exc:
            log.info("youtube.not_kept", error=str(exc))

    async def _once(self, key: str, look: Callable[[], Awaitable[str | None]]) -> str | None:
        """The kept answer, else ``look()`` (one lookup for everyone asking at once), kept;
        _Later when it couldn't be asked."""
        kept, got = self._kept(key)
        if kept:
            return got
        task = self._asking.get(key)
        if task is None:
            task = asyncio.ensure_future(look())
            self._asking[key] = task
            task.add_done_callback(lambda _t: self._asking.pop(key, None))
        try:
            got = await asyncio.shield(task)
        except _ASK_FAILED as exc:
            log.info("youtube.ask_later", key=key, error=str(exc))
            raise _Later from None
        self._keep(key, got)
        return got

    # ---- what's asked ---------------------------------------------------------------------------

    async def video(self, m: Music) -> Found:
        """The video a card plays: the best-known song's official one."""
        try:
            return Found(video=await self._once(m.key("video"), lambda: self._video(m)),
                         search=m.search())  # fmt: skip
        except _Later:
            return Found(search=m.search(), later=True)

    async def page(self, m: Music) -> Found:
        """Its YouTube link: exact where it's known, else a search."""
        try:
            return Found(page=await self._once(m.key("page"), lambda: self._page(m)),
                         search=m.search())  # fmt: skip
        except _Later:
            return Found(search=m.search(), later=True)

    async def _video(self, m: Music) -> str | None:
        q = m.video_query()
        rows = await self._rows(q) if q else []
        found = [v for r in rows if _VIDEO.match(v := str(r.get("video") or ""))]
        # the best-known that plays here; else one that plays on YouTube (its card offers it
        # there, as a film's trailer that can't play here); else none
        only = None
        for v in list(dict.fromkeys(found)):
            state = await self._state(v)
            if state == PLAYS:
                return v
            if state == YOUTUBE_ONLY and only is None:
                only = v
        return only

    async def _page(self, m: Music) -> str | None:
        q = m.page_query()
        rows = await self._rows(q) if q else []
        ids = [str(r.get("id") or "") for r in rows]
        if m.is_album:
            pl = next((i for i in ids if _PLAYLIST.match(i)), None)
            return f"https://www.youtube.com/playlist?list={pl}" if pl else None
        ch = next((i for i in ids if _CHANNEL.match(i)), None)
        if ch:
            return f"https://www.youtube.com/channel/{ch}"
        if not m.artist_mbid:
            return None
        try:
            return (await self.music.links(m.artist_mbid)).youtube
        except MusicBrainzError as exc:
            if exc.missing:  # (not an artist MusicBrainz knows: nothing, not "later")
                return None
            raise
