"""Deezer's public search: songs, albums and artists ranked by how popular they are, with
covers and artist photos. No key; only the words searched for are sent.

MusicBrainz (what Fetchbox files music by) doesn't rank by popularity: "Song 2" there
lists compilations and an artist called Song 2 before Blur. So searching is Deezer's, and
a pick is then found on MusicBrainz (a song by its ISRC, the recording's code).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx

API = "https://api.deezer.com"
TIMEOUT = httpx.Timeout(15.0, connect=8.0)
SONG_POOL = 50  # songs asked for: a song's studio album is often only further down
SONG_ALBUMS = 8  # albums of the songs called what was searched for, at most


class DeezerError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Song:
    title: str  # without its version ("2012 Remaster")
    artist: str
    album: str
    isrc: str | None
    cover: str | None
    seconds: int | None


@dataclass(frozen=True)
class Record:
    title: str
    artist: str
    kind: str  # album, ep, single, compile
    tracks: int | None
    cover: str | None


@dataclass(frozen=True)
class ChartAlbum:
    title: str  # as Deezer names it ("Twenty One (Deluxe Edition)")
    artist: str
    kind: str  # album, ep, single, compile
    cover: str | None  # 500 px
    big: str | None  # 1000 px
    artist_id: int = 0  # (Deezer's; 0: not said)
    id: int = 0  # the album's own (Deezer's; 0: not said)


@dataclass(frozen=True)
class Genre:
    id: int
    name: str
    picture: str | None


@dataclass(frozen=True)
class Artist:
    name: str
    picture: str | None
    fans: int | None
    id: int = 0
    big: str | None = None  # (its picture large)


_VERSION = re.compile(
    r"\s*[\(\[][^)\]]*(remaster|deluxe|edition|expanded|anniversary|bonus)[^)\]]*[\)\]]",
    re.I,
)


# a song's other takes, by its version ("Tomb Raider Mix / Remastered 2024", "Live From
# Milan"): not the song as released (a remaster alone is)
_OTHER_TAKE = re.compile(
    r"\b(live|mix|remix|acoustic|demo|karaoke|instrumental|session|cover)\b", re.I
)


def plain(title: str) -> str:
    """A title without "(2012 Remaster)", "[Deluxe Edition]" and the like."""
    return _VERSION.sub("", title).strip() or title


def _key(*parts: str) -> str:
    return "|".join(re.sub(r"[^a-z0-9]+", "", p.casefold()) for p in parts)


def _picture(d: dict[str, Any], field: str) -> str | None:
    url = d.get(field)
    # Deezer's stand-in for "no picture": an image path with no id in it (".../artist//250x250",
    # ".../artist//1000x1000-...")
    ok = isinstance(url, str) and url.startswith("https://") and "//" not in url[8:]
    return url if ok else None


def _id(x: Any) -> int:
    """A Deezer object's id (0: none)."""
    v = x.get("id") if isinstance(x, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def _artist(x: dict[str, Any]) -> Artist:
    n = x.get("nb_fan")
    return Artist(name=str(x.get("name") or ""), picture=_picture(x, "picture_medium"),
                  fans=n if isinstance(n, int) else None,
                  id=x["id"] if isinstance(x.get("id"), int) else 0,
                  big=_picture(x, "picture_xl") or _picture(x, "picture_big"))  # fmt: skip


def _songs(rows: list[dict[str, Any]], most: int) -> list[Song]:
    """Songs as released (not a live take, a karaoke one), one of each (a remaster: the
    same song), in the order given."""
    out: list[Song] = []
    seen: set[str] = set()
    for x in rows:
        artist = str((x.get("artist") or {}).get("name") or "")
        title = plain(str(x.get("title_short") or x.get("title") or ""))
        version = str(x.get("title_version") or "")
        if not artist or not title or re.search(r"live|karaoke|instrumental", version, re.I):
            continue
        k = _key(artist, title)
        if k in seen:
            continue
        seen.add(k)
        album = x.get("album") or {}
        out.append(Song(
            title=title, artist=artist, album=plain(str(album.get("title") or "")),
            isrc=x.get("isrc") or None, cover=_picture(album, "cover_medium"),
            seconds=int(x["duration"]) if x.get("duration") else None,
        ))  # fmt: skip
        if len(out) >= most:
            break
    return out


class Deezer:
    # tests: a fake Deezer for every client, so none reaches the internet
    default_transport: ClassVar[httpx.AsyncBaseTransport | None] = None

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            base_url=API, timeout=TIMEOUT, transport=transport or self.default_transport,
            # names as the artists write them: asked for no language, Deezer names them in
            # the country's (from Japan, ABBA is "アバ" in its charts)
            headers={"Accept-Language": "en"},
        )  # fmt: skip

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _search(self, what: str, query: str, limit: int) -> list[dict[str, Any]]:
        return await self._list(f"/search/{what}", {"q": query, "limit": limit})

    async def _one(self, path: str) -> dict[str, Any]:
        """One thing (an artist by its id)."""
        try:
            r = await self._http.get(path)
        except httpx.HTTPError as exc:
            raise DeezerError(f"Deezer unreachable: {type(exc).__name__}") from None
        if r.status_code >= 400:
            raise DeezerError(f"Deezer returned HTTP {r.status_code}")
        try:
            body = r.json()
        except ValueError:
            raise DeezerError("Deezer sent something unexpected") from None
        if not isinstance(body, dict) or body.get("error"):
            raise DeezerError("Deezer doesn't have it")
        return body

    async def _list(
        self, path: str, params: dict[str, Any], language: str | None = None
    ) -> list[dict[str, Any]]:
        try:
            headers = {"Accept-Language": language} if language else None
            r = await self._http.get(path, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise DeezerError(f"Deezer unreachable: {type(exc).__name__}") from None
        if r.status_code >= 400:
            raise DeezerError(f"Deezer returned HTTP {r.status_code}")
        try:
            body = r.json()
        except ValueError:
            raise DeezerError("Deezer sent something unexpected") from None
        if isinstance(body, dict) and body.get("error"):
            raise DeezerError(f"Deezer: {(body['error'] or {}).get('message') or 'error'}")
        rows = body.get("data") if isinstance(body, dict) else None
        return [x for x in rows or [] if isinstance(x, dict)]

    async def search(
        self, query: str, *, songs: int = 8, records: int = 12, artists: int = 6
    ) -> tuple[list[Song], list[Record], list[Artist]]:
        """Songs, albums (and singles, EPs) and artists for ``query``, most popular first;
        one of each (a remaster, a deluxe edition: the same song or album) kept. Albums: the
        ones a song called ``query`` is on, the most played song's first (its studio copies':
        "elevation" finds U2's All That You Can't Leave Behind, which Deezer's album search,
        by album title, never does), then those called ``query``, then the rest."""
        t, a, r = await asyncio.gather(
            self._search("track", query, max(songs * 3, SONG_POOL)),
            self._search("album", query, 16),
            self._search("artist", query, artists),
        )
        out_songs = _songs(t, songs)
        named: list[Record] = []  # (called what was searched for)
        rest: list[Record] = []
        found: dict[str, Record] = {}  # (the album search's, by artist and title)
        seen: set[str] = set()
        q = _key(query)
        for x in a:
            artist = str((x.get("artist") or {}).get("name") or "")
            title = plain(str(x.get("title") or ""))
            k = _key(artist, title)
            if not artist or not title or k in seen:
                continue
            seen.add(k)
            rec = Record(title=title, artist=artist, kind=str(x.get("record_type") or "album"),
                         tracks=x.get("nb_tracks"), cover=_picture(x, "cover_medium"))  # fmt: skip
            (named if _key(title) == q else rest).append(rec)
            found[k] = rec
        # the albums a song called it is on: each song's together (U2's Elevation: U218
        # Singles and All That You Can't Leave Behind), the most played song's first (the
        # original's, ahead of its covers: Queen's A Night at the Opera for "bohemian
        # rhapsody", not a dozen cover singles)
        by_song: dict[str, list[Record]] = {}
        played: dict[str, int] = {}
        for x in t:
            artist = str((x.get("artist") or {}).get("name") or "")
            title = plain(str(x.get("title_short") or x.get("title") or ""))
            version = str(x.get("title_version") or "")
            album = x.get("album") or {}
            name = plain(str(album.get("title") or ""))
            # the song as released (a remaster too), not a live take, a mix, a karaoke one
            # (its subtitle aside: "Running Up That Hill (A Deal With God)" for "running up
            # that hill")
            bare = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", "", title).strip()
            if (
                not artist
                or not name
                or _OTHER_TAKE.search(version)
                or q not in (_key(title), _key(bare))
            ):
                continue
            k = _key(artist, name)
            group = by_song.setdefault(_key(artist), [])
            # (the album search found it too: its own record, kind and all, moved up here)
            if k in found:
                if found[k] not in group:
                    group.append(found[k])
            elif k not in seen:  # (another copy's album: once)
                seen.add(k)
                # (a song's track says nothing of its album's kind: one called the song is
                # its single)
                kind = "single" if _key(name) == q else "album"
                group.append(Record(title=name, artist=artist, kind=kind, tracks=None,
                                    cover=_picture(album, "cover_medium")))  # fmt: skip
            rank = x.get("rank")
            if isinstance(rank, int):
                played[_key(artist)] = played.get(_key(artist), 0) + rank
        # (how much it's played on all the albums it's on: a known song is on several and
        # played on each, Queen's, Blur's, U2's, ahead of a cover played once, or a cover
        # band's on many compilations played little; each song's three albums at most)
        order = sorted(by_song, key=lambda a: -played.get(a, 0))
        on = [x for a in order for x in by_song[a][:3]][:SONG_ALBUMS]
        ons = {id(x) for x in on}
        out_records = (on + [x for x in named + rest if id(x) not in ons])[:records]
        return out_songs, out_records, [_artist(x) for x in r if x.get("name")]

    async def top_songs(self, artist: int, limit: int = 20) -> list[Song]:
        """An artist's most played songs (their Deezer id), most played first."""
        return _songs(await self._list(f"/artist/{int(artist)}/top", {"limit": limit * 2}), limit)

    async def artists(self, query: str, limit: int = 25) -> list[Artist]:
        """Artists for ``query``, most popular first."""
        return [_artist(x) for x in await self._search("artist", query, limit) if x.get("name")]

    async def chart_albums(
        self, genre: int = 0, limit: int = 40, start: int = 0
    ) -> list[ChartAlbum]:
        """The albums most played on Deezer now (in the country the request comes from), in
        a genre (0: all), from the ``start``th."""
        params = {"limit": limit, **({"index": start} if start else {})}
        rows = await self._list(f"/chart/{int(genre)}/albums", params)
        out = []
        for x in rows:
            artist = str((x.get("artist") or {}).get("name") or "")
            title = str(x.get("title") or "")
            if artist and title:
                aid = (x.get("artist") or {}).get("id")
                out.append(ChartAlbum(title=title, artist=artist,
                                      kind=str(x.get("record_type") or "album"),
                                      cover=_picture(x, "cover_big"),
                                      big=_picture(x, "cover_xl"),
                                      artist_id=aid if isinstance(aid, int) else 0,
                                      id=_id(x)))  # fmt: skip
        return out

    async def radio_artists(self, genre: int, radios: int = 4) -> list[tuple[int, str]]:
        """The artists a genre's radios play (Deezer's own, chosen for the genre; not a
        country's chart): each (id, name), each radio's in turn."""
        found = await self._list(f"/genre/{int(genre)}/radios", {})
        plays = await asyncio.gather(*(
            self._list(f"/radio/{int(r['id'])}/tracks", {"limit": 100})
            for r in found[:radios] if isinstance(r.get("id"), int)
        ), return_exceptions=True)  # fmt: skip
        lists = [[(int(a["id"]), str(a["name"])) for t in p
                  if isinstance(a := t.get("artist") or {}, dict)
                  and isinstance(a.get("id"), int) and a.get("name")]
                 for p in plays if isinstance(p, list)]  # fmt: skip
        turns = range(max((len(x) for x in lists), default=0))
        return list(dict.fromkeys(x[n] for n in turns for x in lists if n < len(x)))

    async def genre_artists(self, genre: int) -> list[tuple[int, str]]:
        """Popular artists (id, name), the most popular first. (Asked for a genre's, Deezer
        gives the same list for every genre: their albums need their genre checked.)"""
        rows = await self._list(f"/genre/{int(genre)}/artists", {})
        return [(int(x["id"]), str(x["name"])) for x in rows
                if isinstance(x.get("id"), int) and x.get("name")]  # fmt: skip

    async def artist_albums(self, artist: int, limit: int = 20) -> list[ChartAlbum]:
        """The albums of an artist's most played songs, the most played first (each once)."""
        rows = await self._list(f"/artist/{int(artist)}/top", {"limit": limit})
        out: dict[str, ChartAlbum] = {}
        for x in rows:
            al = x.get("album") or {}
            artist_name = str((x.get("artist") or {}).get("name") or "")
            title = str(al.get("title") or "")
            if artist_name and title:
                out.setdefault(_key(artist_name, plain(title)), ChartAlbum(
                    title=title, artist=artist_name, kind="album",
                    cover=_picture(al, "cover_big"), big=_picture(al, "cover_xl"),
                    artist_id=_id(x.get("artist") or {}), id=_id(al)))  # fmt: skip
        return list(out.values())

    async def albums_in(
        self, artist: int, name: str, genres: set[int], limit: int = 6, *, mostly: bool = False
    ) -> list[ChartAlbum]:
        """An artist's albums Deezer files under one of ``genres``, the most liked first
        (each once): one request. ``mostly``: none unless most of the artist's (by their
        fans) are (a pop singer with one single filed under rap: none)."""
        everything = await self._list(f"/artist/{int(artist)}/albums", {"limit": 100})
        rows = [x for x in everything if x.get("genre_id") in genres and x.get("title")]
        if mostly:
            fans = [int(x.get("fans") or 0) for x in everything]
            mine = sum(int(x.get("fans") or 0) for x in rows)
            if not rows or mine * 2 < sum(fans):
                return []
        rows.sort(key=lambda x: -int(x.get("fans") or 0))
        out: dict[str, ChartAlbum] = {}
        for x in rows:
            title = str(x["title"])
            out.setdefault(_key(name, plain(title)), ChartAlbum(
                title=title, artist=name, kind=str(x.get("record_type") or "album"),
                cover=_picture(x, "cover_big"), big=_picture(x, "cover_xl"),
                artist_id=int(artist), id=_id(x)))  # fmt: skip
            if len(out) >= limit:
                break
        return list(out.values())

    async def related_to(self, artist: int, limit: int = 20) -> list[tuple[int, str, str | None]]:
        """Artists like this Deezer artist, each (id, name, picture), the most alike first."""
        rows = await self._list(f"/artist/{int(artist)}/related", {"limit": limit})
        return [(int(x["id"]), str(x["name"]), _picture(x, "picture_big")) for x in rows
                if x.get("name") and isinstance(x.get("id"), int)]  # fmt: skip

    async def fans_of(self, ids: list[int]) -> int | None:
        """Of these Deezer artists, the most listened to; None when none answers."""
        best: tuple[int, int] | None = None
        for i in ids:
            try:
                x = await self._one(f"/artist/{int(i)}")
            except DeezerError:
                continue
            n = int(x.get("nb_fan") or 0)
            if best is None or n > best[0]:
                best = (n, int(i))
        return best[1] if best else None

    async def related_artists(self, name: str, limit: int = 20) -> list[tuple[str, str | None]]:
        """Artists like ``name`` (Deezer's: found by its name, its "related"), each (name,
        picture), the most alike first; none when Deezer doesn't know it."""
        want = plain(name).casefold()
        rows = await self._search("artist", name, 5)
        found = [x for x in rows if isinstance(x.get("id"), int)
                 and plain(str(x.get("name") or "")).casefold() == want]  # fmt: skip
        if not found:
            return []
        rows = await self._list(f"/artist/{int(found[0]['id'])}/related", {"limit": limit})
        return [(str(x["name"]), _picture(x, "picture_big")) for x in rows if x.get("name")]

    async def genres(self, language: str = "en") -> list[Genre]:
        """Deezer's genres, with their pictures (not "All"), named in ``language`` where
        Deezer has it (else in English)."""
        rows = await self._list("/genre", {}, language)
        return [Genre(id=int(x["id"]), name=str(x.get("name") or ""),
                      picture=_picture(x, "picture_xl") or _picture(x, "picture_big"))
                for x in rows
                if isinstance(x.get("id"), int) and x["id"] and x.get("name")]  # fmt: skip

    async def linked_photo(self, ids: list[int], *, big: bool = True) -> str | None:
        """The photo of the Deezer artist MusicBrainz links them to, by its id (never one
        found by name: a namesake's could be taken); of several, the one most listened to.
        None when none has one."""
        best: tuple[int, str] | None = None
        for i in ids[:5]:
            try:
                d = await self._one(f"/artist/{int(i)}")
            except DeezerError:
                continue
            pic = (_picture(d, "picture_xl") or _picture(d, "picture_big")) if big else (
                _picture(d, "picture_medium"))  # fmt: skip
            n = d.get("nb_fan")
            fans = n if isinstance(n, int) else 0
            if pic and (best is None or fans > best[0]):
                best = (fans, pic)
        return best[1] if best else None
