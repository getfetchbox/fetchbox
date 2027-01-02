"""MusicBrainz: artists, their albums (release groups), editions (releases) and tracks.
Cover art comes from the Cover Art Archive by release-group id.

MusicBrainz asks every client for at most one request a second, from all of an app's
requests together, and a User-Agent naming the app and how to reach its maintainers;
it answers 503 when a client goes faster. One lock spaces every request here, and a 503
is retried after a pause. No key is needed.
"""

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import unquote

import httpx

import fetchbox

BASE = "https://musicbrainz.org/ws/2"
COVERS = "https://coverartarchive.org/release-group"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
INTERVAL = 1.05  # seconds between requests (their limit: 1 a second)
RETRIES = 4


def user_agent() -> str:
    return f"Fetchbox/{fetchbox.__version__} ( https://github.com/getfetchbox/fetchbox )"


def cover_url(release_group_id: str, size: int = 250) -> str:
    """The front cover (Cover Art Archive redirects to the image; 250, 500 or 1200)."""
    return f"{COVERS}/{release_group_id}/front-{size}"


def wikidata_of(e: dict[str, Any]) -> str | None:
    """The Wikidata item an artist or album links to (asked for with ``inc=url-rels``)."""
    for r in e.get("relations") or []:
        url = str((r.get("url") or {}).get("resource") or "")
        if r.get("type") == "wikidata" and (m := re.search(r"/(Q\d+)$", url)):
            return m.group(1)
    return None


def commons_image(e: dict[str, Any]) -> str | None:
    """An artist's picture on Wikimedia Commons, as MusicBrainz links it: the file's name."""
    for r in e.get("relations") or []:
        url = str((r.get("url") or {}).get("resource") or "")
        m = re.search(r"commons\.wikimedia\.org/wiki/File:(.+)$", url)
        if r.get("type") == "image" and m:
            return unquote(m.group(1)).replace("_", " ")
    return None


def deezer_artists(e: dict[str, Any]) -> list[int]:
    """The Deezer artists MusicBrainz links an artist to (by id: its own say, so never a
    namesake's)."""
    ids = []
    for r in e.get("relations") or []:
        url = str((r.get("url") or {}).get("resource") or "")
        if m := re.search(r"deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?artist/(\d+)", url):
            ids.append(int(m.group(1)))
    return list(dict.fromkeys(ids))


_CHANNEL = r"https?://(?:www\.|m\.)?youtube\.com/(?:channel/|user/|c/|@)[^/?#\s]+/?$"


def youtube_channel(e: dict[str, Any]) -> str | None:
    """The YouTube channel MusicBrainz links an artist to (their own, by MusicBrainz's say),
    or None."""
    for r in e.get("relations") or []:
        url = str((r.get("url") or {}).get("resource") or "")
        if re.match(_CHANNEL, url):
            return url.replace("http://", "https://", 1).replace("//m.", "//www.", 1)
    return None


@dataclass
class BandPerson:
    """A band's member, or a band someone is in (MusicBrainz's "member of band")."""

    mbid: str
    name: str
    current: bool  # still in it (or MusicBrainz doesn't say they left)
    begin_year: int | None = None
    end_year: int | None = None  # (left: when, where known)


def _year(raw: Any) -> int | None:
    return d.year if isinstance(raw, str) and (d := _date(raw)) else None


def credited(g: dict[str, Any]) -> list[tuple[str, str]]:
    """Everyone a release group credits (asked for with ``inc=artist-credits``), in order,
    each once: (their id, their name)."""
    out: dict[str, str] = {}
    for c in g.get("artist-credit") or []:
        a = c.get("artist") if isinstance(c, dict) else None
        if isinstance(a, dict) and a.get("id") and a.get("name"):
            out.setdefault(str(a["id"]), str(a["name"]))
    return list(out.items())


# credited on many albums, by no one: Various Artists, [unknown], [anonymous], [no artist]
NOT_AN_ARTIST = frozenset({
    "89ad4ac3-39f7-470e-963a-56509c546377", "125ec42a-7229-4250-afc5-e057484327fe",
    "f731ccc4-e22a-43af-a747-64213329e088", "33cf029c-63b0-41a0-9855-be2a3665fb3b",
})  # fmt: skip


def credited_names(g: dict[str, Any]) -> list[tuple[str, str]]:
    """Every name a release group's credits give each one (see AlbumResult.credit_names)."""
    out: dict[tuple[str, str], None] = {}
    for c in g.get("artist-credit") or []:
        a = c.get("artist") if isinstance(c, dict) else None
        if not (isinstance(a, dict) and a.get("id")):
            continue
        for name in (c.get("name"), a.get("name"), a.get("sort-name")):
            if name:
                out.setdefault((str(a["id"]), str(name)), None)
    return list(out)


BAND_RELATIONS = ("member of band", "collaboration")  # (a duo's project: The Throne)


def band_people(e: dict[str, Any], direction: str) -> list[BandPerson]:
    """An artist's "member of band" (and "collaboration": a project of a few) relations one
    way (asked for with ``inc=artist-rels``): "backward", a band's members; "forward", the
    bands someone is in. One person once
    (MusicBrainz lists them once per instrument, and again for each time they joined):
    still in it if any says so, from the first year to the last. Still in it first, then
    those who left; the earliest to join first."""
    got: dict[str, BandPerson] = {}
    order: list[str] = []
    for r in e.get("relations") or []:
        a = r.get("artist")
        if r.get("type") not in BAND_RELATIONS or r.get("direction") != direction:
            continue
        if not isinstance(a, dict) or not a.get("id") or not a.get("name"):
            continue
        current = not r.get("ended")
        begin, end = _year(r.get("begin")), _year(r.get("end"))
        had = got.get(a["id"])
        if had is None:
            got[a["id"]] = BandPerson(str(a["id"]), str(a["name"]), current, begin, end)
            order.append(a["id"])
            continue
        had.current = had.current or current
        if begin is not None:
            had.begin_year = begin if had.begin_year is None else min(had.begin_year, begin)
        if end is not None:
            had.end_year = end if had.end_year is None else max(had.end_year, end)
    people = [got[i] for i in order]
    for p in people:
        if p.current:
            p.end_year = None
    first = {p.mbid: n for n, p in enumerate(people)}
    return sorted(people, key=lambda p: (not p.current, p.begin_year is None,
                                         p.begin_year or 0, first[p.mbid]))  # fmt: skip


@dataclass
class ArtistLinks:
    """What MusicBrainz links an artist to: their Wikidata item, picture on Wikimedia
    Commons, Deezer artists and YouTube channel; a band's members, the bands someone is in."""

    wikidata: str | None = None
    commons: str | None = None
    deezer: list[int] = field(default_factory=list)
    youtube: str | None = None  # their YouTube channel
    members: list[BandPerson] = field(default_factory=list)
    groups: list[BandPerson] = field(default_factory=list)
    name: str = ""  # their own
    type: str | None = None  # Person (a solo artist), Group, Orchestra, ...


BUSY = "MusicBrainz is busy right now: try again in a minute"
MAX_WAIT = 10.0  # seconds waited between tries at most, whatever it asks


def _retry_after(r: httpx.Response, default: float) -> float:
    """How long MusicBrainz asks to wait (its Retry-After), within reason."""
    try:
        return min(max(float(r.headers.get("Retry-After", "")), default), MAX_WAIT)
    except ValueError:
        return default


class MusicBrainzError(Exception):
    def __init__(self, message: str, *, missing: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.missing = missing  # it answered: it has no such thing (else busy, down, ...)


def _date(raw: str | None) -> date | None:
    """MusicBrainz dates are YYYY, YYYY-MM or YYYY-MM-DD."""
    if not raw:
        return None
    parts = ([*raw.split("-"), "1", "1"])[:3]
    try:
        return date(int(parts[0]), int(parts[1]) or 1, int(parts[2]) or 1)
    except ValueError:
        return None


@dataclass
class ArtistResult:
    id: str
    name: str
    sort_name: str
    type: str | None
    country: str | None
    disambiguation: str
    begin_year: int | None
    score: int = 100


@dataclass
class AlbumResult:
    """A release group: "the album", whatever its editions."""

    id: str
    title: str
    primary_type: str | None  # Album, Single, EP, Broadcast, Other
    secondary_types: list[str]  # Compilation, Live, Remix, Soundtrack, ...
    release_date: date | None
    disambiguation: str = ""
    wikidata: str | None = None  # its Wikidata item ("Q1146914"): its Wikipedia article
    # everyone credited on it, (id, name) (asked for: albums(credits=True)): the feats, duets
    credits: list[tuple[str, str]] = field(default_factory=list)
    # every name each is credited by, (id, name): as credited ("Dmitri Shostakovich"), their
    # own (Дмитрий Дмитриевич Шостакович), their sort name ("Shostakovich, Dmitri")
    credit_names: list[tuple[str, str]] = field(default_factory=list)

    @property
    def kind(self) -> str:
        """album / ep / single / live / compilation / other: what monitoring filters on."""
        sec = {s.lower() for s in self.secondary_types}
        if "live" in sec:
            return "live"
        if "compilation" in sec:
            return "compilation"
        if sec:
            return "other"  # remix, soundtrack, demo, interview, mixtape, ...
        return {"album": "album", "ep": "ep", "single": "single"}.get(
            (self.primary_type or "").lower(), "other"
        )


@dataclass
class TrackResult:
    disc: int
    number: int  # position on its disc
    title: str
    length_ms: int | None
    recording_id: str


@dataclass
class EditionResult:
    """A release: one edition of an album (country, date, format, track list)."""

    id: str
    title: str
    date: date | None
    country: str | None
    status: str | None
    formats: list[str]
    tracks: list[TrackResult] = field(default_factory=list)

    @property
    def track_count(self) -> int:
        return len(self.tracks)

    @property
    def length_ms(self) -> int:
        return sum(t.length_ms or 0 for t in self.tracks)

    @property
    def discs(self) -> int:
        return max((t.disc for t in self.tracks), default=1)


class MusicBrainzClient:
    _lock = asyncio.Lock()  # every client in the process: their limit is per app
    _last = 0.0

    def __init__(
        self, *, transport: httpx.AsyncBaseTransport | None = None, interval: float = INTERVAL
    ) -> None:
        self.interval = interval
        self._http = httpx.AsyncClient(
            base_url=BASE,
            timeout=TIMEOUT,
            transport=transport,
            follow_redirects=True,
            headers={"Accept": "application/json", "User-Agent": user_agent()},
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, **params: Any) -> dict[str, Any]:
        params["fmt"] = "json"
        for attempt in range(RETRIES):
            # their limit is on how often requests start, so one starts at most every
            # interval; a slow answer (its search can take seconds) holds up none after it
            async with MusicBrainzClient._lock:
                start = max(time.monotonic(), MusicBrainzClient._last + self.interval)
                MusicBrainzClient._last = start
            if (wait := start - time.monotonic()) > 0:
                await asyncio.sleep(wait)
            try:
                r = await self._http.get(path, params=params)
            except httpx.HTTPError as exc:
                raise MusicBrainzError(f"MusicBrainz unreachable: {type(exc).__name__}") from None
            if r.status_code == 503:  # too fast, or its servers busy: back off, as asked
                if attempt == RETRIES - 1:
                    break
                await asyncio.sleep(_retry_after(r, self.interval * (2**attempt)))
                continue
            if r.status_code == 404:
                raise MusicBrainzError("MusicBrainz doesn't know this", missing=True)
            if r.status_code >= 400:
                raise MusicBrainzError(f"MusicBrainz returned HTTP {r.status_code}")
            try:
                data: dict[str, Any] = r.json()
            except ValueError:
                # a page instead (MetaBrainz's "verifying your browser", now and then):
                # backed off and asked again, as when it's busy
                if attempt == RETRIES - 1:
                    raise MusicBrainzError("MusicBrainz sent an unexpected reply") from None
                await asyncio.sleep(self.interval * (2**attempt))
                continue
            return data
        raise MusicBrainzError(BUSY)

    # ---- artists ------------------------------------------------------------------------------

    @staticmethod
    def _artist(a: dict[str, Any]) -> ArtistResult:
        begin = _date((a.get("life-span") or {}).get("begin"))
        return ArtistResult(
            id=a["id"],
            name=a.get("name") or "?",
            sort_name=a.get("sort-name") or a.get("name") or "?",
            type=a.get("type"),
            country=a.get("country"),
            disambiguation=a.get("disambiguation") or "",
            begin_year=begin.year if begin else None,
            score=int(a.get("score") or 100),
        )

    async def search_artists(self, query: str, limit: int = 10) -> list[ArtistResult]:
        d = await self._get("/artist", query=query, limit=limit)
        return [self._artist(a) for a in d.get("artists") or []]

    async def albums_tagged(self, tag: str, limit: int = 24) -> list[dict[str, Any]]:
        """Albums people tagged with a subject ("christmas", "sea shanty"), the most tagged
        first: mbid, title, artist, artist_mbid, kind, year."""
        d = await self._get(
            "/release-group", query=f"tag:{_q(tag)} AND primarytype:album", limit=limit
        )
        out = []
        for g in d.get("release-groups") or []:
            credit = (g.get("artist-credit") or [{}])[0]
            artist = credit.get("artist") or {}
            day = str(g.get("first-release-date") or "")
            secondary = [str(x).lower() for x in g.get("secondary-types") or []]
            out.append({
                "mbid": g.get("id"), "title": str(g.get("title") or ""),
                "artist": str(credit.get("name") or artist.get("name") or ""),
                "artist_mbid": artist.get("id"),
                "kind": "compile" if "compilation" in secondary else "album",
                "year": int(day[:4]) if day[:4].isdigit() else None,
            })  # fmt: skip
        return [a for a in out if a["mbid"] and a["title"] and a["artist"]]

    async def search_albums(
        self, album: str, *, artist_id: str | None = None, limit: int = 25
    ) -> list[AlbumResult]:
        """Albums (release groups) whose names have these words, the likeliest first, each
        with everyone credited on it; ``artist_id``: only that artist's."""
        words = " ".join(w for w in re.split(r"[^\w']+", album) if w)
        if not words:
            return []
        query = f"releasegroup:({words})" + (f" AND arid:{artist_id}" if artist_id else "")
        d = await self._get("/release-group", query=query, limit=limit)
        return [_group(g) for g in d.get("release-groups") or [] if g.get("id")]

    async def artist_by_alias(self, name: str) -> ArtistResult | None:
        """The one artist MusicBrainz lists ``name`` as a name of: their own, or one of their
        other names (ABBA's Japanese アバ); None when none, or more than one (no guessing)."""
        quoted = '"' + name.replace("\\", " ").replace('"', " ").strip() + '"'
        d = await self._get("/artist", query=f"alias:{quoted} OR artist:{quoted}", limit=10)

        def same(a: str) -> bool:
            return unicodedata.normalize("NFKC", a).casefold().strip() == want

        want = unicodedata.normalize("NFKC", name).casefold().strip()
        hits = [a for a in d.get("artists") or [] if a.get("id") and (
            same(str(a.get("name") or ""))
            or any(same(str(x.get("name") or "")) for x in a.get("aliases") or []))]  # fmt: skip
        return self._artist(hits[0]) if len(hits) == 1 else None

    async def artist(self, artist_id: str) -> ArtistResult:
        return self._artist(await self._get(f"/artist/{artist_id}"))

    async def artist_links(self, artist_id: str) -> ArtistLinks:
        """The artist's Wikidata item, picture on Wikimedia Commons and Deezer artists,
        where linked; a band's members, the bands someone is in (the same request)."""
        d = await self._get(f"/artist/{artist_id}", inc="url-rels artist-rels")
        return ArtistLinks(wikidata_of(d), commons_image(d), deezer_artists(d), youtube_channel(d),
                           band_people(d, "backward"), band_people(d, "forward"),
                           str(d.get("name") or ""), d.get("type") or None)  # fmt: skip

    async def artist_by_wikidata(self, qid: str) -> str | None:
        """The one artist MusicBrainz links to this Wikidata item (its own link, by id: never
        a namesake), or None: none, or more than one."""
        if not re.fullmatch(r"Q\d+", qid):
            return None
        try:
            d = await self._get("/url", resource=f"https://www.wikidata.org/wiki/{qid}",
                                inc="artist-rels")  # fmt: skip
        except MusicBrainzError as exc:
            if exc.missing:
                return None
            raise
        ids = {str(a["id"]) for r in d.get("relations") or []
               if isinstance(a := r.get("artist"), dict) and a.get("id")}  # fmt: skip
        return ids.pop() if len(ids) == 1 else None

    async def deezer_owners(self, ids: list[int]) -> dict[int, list[str]]:
        """The MusicBrainz artists each Deezer artist is linked to, by MusicBrainz (its
        Deezer page: the same link artist_links reads), all in one request (100 at most);
        one linked to none is left out."""
        if not ids:
            return {}
        pages = [f"https://www.deezer.com/artist/{int(i)}" for i in dict.fromkeys(ids)][:100]
        try:
            d = await self._get("/url", resource=pages, inc="artist-rels")
        except MusicBrainzError as exc:
            if exc.missing:  # (none of them known)
                return {}
            raise
        out: dict[int, list[str]] = {}
        for u in (d.get("urls") or []) if "urls" in d else [d]:
            m = re.search(r"/artist/(\d+)$", str(u.get("resource") or ""))
            people = [str(r["artist"]["id"]) for r in u.get("relations") or []
                      if isinstance(r.get("artist"), dict) and r["artist"].get("id")]  # fmt: skip
            if m and people:
                out[int(m.group(1))] = people
        return out

    async def album_wikidata(self, album_id: str) -> str | None:
        """An album's (release group's) Wikidata item, where linked."""
        return wikidata_of(await self._get(f"/release-group/{album_id}", inc="url-rels"))

    # ---- albums -------------------------------------------------------------------------------

    async def find_album(
        self, artist: str, album: str, *, min_score: int = 90
    ) -> tuple[ArtistResult, AlbumResult] | None:
        """The album (release group) called ``album`` by an artist called ``artist``, and
        that artist: the best match MusicBrainz is sure of, else None."""

        def q(text: str) -> str:
            return '"' + text.replace("\\", " ").replace('"', " ").strip() + '"'

        d = await self._get(
            "/release-group", query=f"releasegroup:{q(album)} AND artist:{q(artist)}", limit=10
        )
        sure = [
            g for g in d.get("release-groups") or []
            if int(g.get("score") or 0) >= min_score
            and any(c.get("artist") for c in g.get("artist-credit") or [])
        ]  # fmt: skip

        # Several equally sure (The Joshua Tree: the 1987 album and a 2006 interview disc,
        # both 100): the one its name is: the same name first, then a studio album over an
        # EP, a single, a live one, a compilation, an interview; then the earliest
        def rank(g: dict[str, Any]) -> tuple[int, int, int, int, str]:
            same = _same(g.get("title") or "", album)
            primary = {"album": 0, "ep": 1, "single": 2}.get(
                (g.get("primary-type") or "").lower(), 3
            )
            return (0 if same else 1, 0 if not g.get("secondary-types") else 1, primary,
                    -int(g.get("score") or 0), g.get("first-release-date") or "9999")  # fmt: skip

        for g in sorted(sure, key=rank)[:1]:
            credit = [c.get("artist") for c in g.get("artist-credit") or [] if c.get("artist")]
            a = credit[0]
            return (
                ArtistResult(
                    id=a["id"],
                    name=a.get("name") or "?",
                    sort_name=a.get("sort-name") or a.get("name") or "?",
                    type=a.get("type"),
                    country=a.get("country"),
                    disambiguation=a.get("disambiguation") or "",
                    begin_year=None,
                ),
                AlbumResult(
                    id=g["id"],
                    title=g.get("title") or "?",
                    primary_type=g.get("primary-type"),
                    secondary_types=list(g.get("secondary-types") or []),
                    release_date=_date(g.get("first-release-date")),
                    disambiguation=g.get("disambiguation") or "",
                ),
            )
        return None

    async def albums(
        self,
        artist_id: str,
        *,
        types: str | None = None,
        pages: int | None = None,
        credits: bool = False,
    ) -> list[AlbumResult]:
        """Every release group of the artist (paged: 100 a request); ``types``: only those
        (MusicBrainz's filter: "album|ep"); ``pages``: at most so many requests; ``credits``:
        with everyone credited on each (the same requests; their Wikidata items then not)."""
        got, _ = await self._albums(artist_id, types=types, pages=pages, credits=credits)
        return got

    async def albums_some(
        self, artist_id: str, *, pages: int, credits: bool = False
    ) -> tuple[list[AlbumResult], bool]:
        """As albums(), but MusicBrainz refusing a later page (busy: a long list, read fast)
        gives the pages read so far, and False (not all of them); the first refused: raises."""
        return await self._albums(artist_id, pages=pages, credits=credits, some=True)

    async def _albums(
        self,
        artist_id: str,
        *,
        types: str | None = None,
        pages: int | None = None,
        credits: bool = False,
        some: bool = False,
    ) -> tuple[list[AlbumResult], bool]:
        out: list[AlbumResult] = []
        offset = 0
        asked = 0
        more: dict[str, Any] = {"type": types} if types else {}
        while True:
            try:
                d = await self._get(
                    "/release-group", artist=artist_id, limit=100, offset=offset,
                    # (credits instead of links: MusicBrainz refuses both at once, "busy")
                    inc="artist-credits" if credits else "url-rels", **more,
                )  # fmt: skip
            except MusicBrainzError:
                if some and out:
                    return out, False
                raise
            asked += 1
            groups = d.get("release-groups") or []
            out += [_group(g) for g in groups]
            offset += len(groups)
            if not groups or offset >= int(d.get("release-group-count") or 0):
                return out, True
            if pages is not None and asked >= pages:
                return out, True

    async def editions(self, album_id: str) -> list[EditionResult]:
        """The album's official releases with their track lists."""
        out: list[EditionResult] = []
        offset = 0
        while True:
            d = await self._get(
                "/release",
                **{"release-group": album_id},
                inc="media recordings",
                status="official",
                limit=100,
                offset=offset,
            )
            releases = d.get("releases") or []
            for r in releases:
                tracks = [
                    TrackResult(
                        disc=int(m.get("position") or i),
                        number=int(t.get("position") or n),
                        title=t.get("title") or (t.get("recording") or {}).get("title") or "?",
                        length_ms=t.get("length") or (t.get("recording") or {}).get("length"),
                        recording_id=(t.get("recording") or {}).get("id") or "",
                    )
                    for i, m in enumerate(r.get("media") or [], 1)
                    for n, t in enumerate(m.get("tracks") or [], 1)
                ]
                out.append(
                    EditionResult(
                        id=r["id"],
                        title=r.get("title") or "?",
                        date=_date(r.get("date")),
                        country=r.get("country"),
                        status=r.get("status"),
                        formats=[m.get("format") or "?" for m in r.get("media") or []],
                        tracks=tracks,
                    )
                )
            offset += len(releases)
            if not releases or offset >= int(d.get("release-count") or 0):
                return out


@dataclass
class SongPick:
    """A song found on MusicBrainz, and the release it comes from: its single when it had
    one, else the album it first came out on."""

    recording_id: str
    title: str
    artist: ArtistResult
    album: AlbumResult


def _same(a: str, b: str) -> bool:
    def k(x: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", x.casefold())

    return k(a) == k(b)


def _group(g: dict[str, Any]) -> AlbumResult:
    return AlbumResult(
        id=g["id"],
        title=g.get("title") or "?",
        primary_type=g.get("primary-type"),
        secondary_types=list(g.get("secondary-types") or []),
        release_date=_date(g.get("first-release-date")),
        disambiguation=g.get("disambiguation") or "",
        wikidata=wikidata_of(g),
        credits=credited(g),
        credit_names=credited_names(g),
    )


def _q(text: str) -> str:
    return '"' + text.replace("\\", " ").replace('"', " ").strip() + '"'


async def find_song(
    mb: MusicBrainzClient, title: str, artist: str, isrc: str | None = None
) -> SongPick | None:
    """The song ``title`` by ``artist`` (its ISRC, when known, says which recording), and
    the release to download it from: its single (one the song itself is on, not a remix's),
    else the earliest studio album it's on, else an EP, else whatever release has it."""
    rec: dict[str, Any] | None = None
    if isrc:
        try:
            d = await mb._get(f"/isrc/{isrc}", inc="artists")
            rec = next(iter(d.get("recordings") or []), None)
        except MusicBrainzError:
            rec = None
    if rec is None:
        d = await mb._get("/recording", query=f"recording:{_q(title)} AND artist:{_q(artist)}",
                          limit=10)  # fmt: skip
        rec = next((r for r in d.get("recordings") or [] if int(r.get("score") or 0) >= 90
                    and _same(r.get("title") or "", title)), None)  # fmt: skip
    if rec is None:
        return None
    credit = [c.get("artist") for c in rec.get("artist-credit") or [] if c.get("artist")]
    if not credit:
        return None
    a = credit[0]
    who = ArtistResult(id=a["id"], name=a.get("name") or artist,
                       sort_name=a.get("sort-name") or a.get("name") or artist,
                       type=a.get("type"), country=a.get("country"),
                       disambiguation=a.get("disambiguation") or "", begin_year=None)  # fmt: skip
    name = rec.get("title") or title
    # what it came out on (its releases, each with its release group): its single only when
    # the song is on it. A single called the song can carry only remixes of it (U2's
    # Elevation: the Tomb Raider mix and others, never the album's take), and a download
    # of that one has no file of the song wanted.
    d = await mb._get(f"/recording/{rec['id']}", inc="releases release-groups")
    groups: dict[str, tuple[AlbumResult, bool]] = {}
    for r in d.get("releases") or []:
        g = r.get("release-group") or {}
        if not g.get("id"):
            continue
        single = (g.get("primary-type") or "").lower() == "single"
        if single and not g.get("secondary-types") and _same(g.get("title") or "", name):
            return SongPick(rec["id"], name, who, _group(g))
        if g["id"] not in groups or r.get("status") == "Official":
            groups[g["id"]] = (_group(g), r.get("status") == "Official")
    order = {"album": 0, "ep": 1, "single": 2}

    def rank(x: tuple[AlbumResult, bool]) -> tuple[int, int, date]:
        al, official = x
        return (order.get(al.kind, 3), 0 if official else 1, al.release_date or date.max)

    if not groups:
        return None
    best = min(groups.values(), key=rank)[0]
    return SongPick(rec["id"], name, who, best)


def pick_edition(editions: list[EditionResult]) -> EditionResult | None:
    """The edition to want by default: the most common track count among digital/CD
    releases (the "standard" album), earliest first."""
    if not editions:
        return None
    digital = [e for e in editions if any(f in ("CD", "Digital Media") for f in e.formats)]
    pool = digital or editions
    counts: dict[int, int] = {}
    for e in pool:
        counts[e.track_count] = counts.get(e.track_count, 0) + 1
    common = max(counts, key=lambda c: (counts[c], -c))
    same = [e for e in pool if e.track_count == common]
    return min(same, key=lambda e: (e.date or date.max, e.id))
