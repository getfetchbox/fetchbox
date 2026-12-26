"""The same person in movies and in Music, matched only by id, everything linked: a film
person's music on their page (MusicBrainz's link to their Wikidata item, else Wikidata's
MusicBrainz id), a row a kind (most played songs, albums, soundtracks, EPs, singles, live,
compilations), what's in the library first; a musician's own page (on TMDB too: their person
page is theirs); a Music artist's movies and shows; a band's members, a solo artist and the
bands they're in. Nothing found, or a service down: nothing shown, never a guess."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from fetchbox.modules.trending.explore import PersonInfo, PersonOut
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.musicbrainz import MusicBrainzClient, MusicBrainzError, band_people
from fetchbox.providers.metadata.tmdb import TmdbProvider, TmdbSettings
from tests.conftest import Running

ZIMMER = "e6de1f3b-6484-491c-88dd-6d619f142abc"
OTHER = "11111111-2222-3333-4444-555555555555"
BAND = "a74b1b7f-71a5-4011-9441-d0b5e4122711"
THOM = "8ed2e0b3-aa4c-4e13-bec3-dc7393ed4d6b"
JONNY = "0bdb0ba0-4f0d-4ae4-bc4d-40e5e8a6c8a9"
SYD = "4fbb1d8a-1e6c-4c3d-9f42-0f2c2c6d1b6e"
QID = "Q76364"
DEEZER = 1234


def group(n: int, title: str, when: str | None, *secondary: str, primary: str = "Album") -> dict:
    return {"id": f"00000000-0000-0000-0000-{n:012d}", "title": title, "primary-type": primary,
            "secondary-types": list(secondary), "first-release-date": when or ""}  # fmt: skip


GROUPS = [
    group(1, "Old Score", "1995-01-01", "Soundtrack"),
    group(2, "New Score", "2024-03-01", "Soundtrack"),
    group(3, "Own Album", "2020-01-01"),
    group(4, "Live at Prague", "2017-01-01", "Live"),
    group(5, "Best Of", "2019-01-01", "Compilation"),
    group(6, "Undated Score", None, "Soundtrack"),  # (no date: a promo, often: last of the scores)
    group(7, "New Score!", "2024-02-01", "Soundtrack"),  # (the same, written another way: once)
    group(8, "A Single", "2023-01-01", primary="Single"),
    group(9, "An EP", "2022-01-01", primary="EP"),
    group(10, "Remixed", "2021-01-01", "Remix"),  # (remixes, demos, interviews: not listed)
    group(11, "Second Album", "2023-06-01"),
]
VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"
ED, POST = "b8a7c51f-362c-4dcb-a259-bc6e0095f0a6", "b1e26560-60e5-4236-bbdb-9aa5a8d5ee19"


def credit(*people: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"name": n, "joinphrase": " & ", "artist": {"id": i, "name": n}} for i, n in people]


# who each is credited to (the feats, the duets): Ed on two, Post on one, Various Artists
CREDITS = {
    8: credit((ZIMMER, "Hans Zimmer"), (ED, "Ed Sheeran")),
    9: credit((ZIMMER, "Hans Zimmer"), (ED, "Ed Sheeran"), (POST, "Post Malone")),
    5: credit((VARIOUS, "Various Artists"), (ZIMMER, "Hans Zimmer")),
}


def member(
    mbid: str, name: str, *, begin: str | None = None, end: str | None = None,
    ended: bool = False, direction: str = "backward", attrs: list[str] | None = None,
) -> dict:  # fmt: skip
    return {"type": "member of band", "direction": direction, "begin": begin, "end": end,
            "ended": ended, "attributes": attrs or [],
            "artist": {"id": mbid, "name": name}}  # fmt: skip


class Fakes:
    """MusicBrainz, Wikidata and Deezer, answering as told; every request seen."""

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.url_rels: dict[str, list[str]] = {QID: [ZIMMER]}  # Wikidata item -> artists
        self.claims: dict[tuple[str, str], list[str]] = {}
        # an artist: their name, type and relations
        self.artists: dict[str, dict[str, Any]] = {
            ZIMMER: {"name": "Hans Zimmer", "type": "Person", "relations": [
                {"type": "wikidata", "url": {"resource": f"https://www.wikidata.org/wiki/{QID}"}},
                {"type": "free streaming",
                 "url": {"resource": f"https://www.deezer.com/artist/{DEEZER}"}}]},
        }  # fmt: skip
        self.deezer_owner: dict[int, list[str]] = {DEEZER: [ZIMMER]}
        self.top: list[dict[str, Any]] = [
            {"title": "Time", "title_short": "Time", "artist": {"name": "Hans Zimmer"},
             "album": {"title": "Inception", "cover_medium": "https://dz/inception.jpg"}},
            {"title": "Time (Live)", "title_short": "Time", "title_version": "(Live)",
             "artist": {"name": "Hans Zimmer"}, "album": {"title": "Live"}},  # (live: not)
            {"title": "Cornfield Chase", "artist": {"name": "Hans Zimmer"},
             "album": {"title": "Interstellar"}},
        ]  # fmt: skip
        self.down = False

    def mb(self) -> httpx.MockTransport:
        def handle(req: httpx.Request) -> httpx.Response:
            p = req.url.path.removeprefix("/ws/2")
            self.seen.append(f"mb {p}")
            if self.down:
                return httpx.Response(500)
            if p == "/url":
                pages = req.url.params.get_list("resource")
                if len(pages) == 1 and "wikidata" in pages[0]:
                    qid = pages[0].rsplit("/", 1)[-1]
                    if qid not in self.url_rels:
                        return httpx.Response(404)
                    rels = [{"type": "wikidata", "artist": {"id": a, "name": "x"}}
                            for a in self.url_rels[qid]]  # fmt: skip
                    return httpx.Response(200, json={"resource": "x", "relations": rels})
                urls = [{"resource": u, "relations": [{"artist": {"id": a}} for a in
                         self.deezer_owner.get(int(u.rsplit("/", 1)[-1]), [])]}
                        for u in pages]  # fmt: skip
                return httpx.Response(200, json={"urls": urls})
            if p == "/release-group":
                assert "type" not in req.url.params  # (every kind: a row each)
                # (credits, not links: MusicBrainz refuses both at once)
                assert req.url.params["inc"] == "artist-credits"
                groups = [{**g, "artist-credit": CREDITS.get(n + 1, [])}
                          for n, g in enumerate(GROUPS)]  # fmt: skip
                return httpx.Response(200, json={"release-groups": groups,
                                                 "release-group-count": len(GROUPS)})  # fmt: skip
            if p.startswith("/artist/"):
                mbid = p.rsplit("/", 1)[-1]
                assert req.url.params["inc"] == "url-rels artist-rels"
                a = self.artists.get(mbid)
                if a is None:
                    return httpx.Response(404)
                return httpx.Response(200, json={"id": mbid, **a})
            return httpx.Response(404)

        return httpx.MockTransport(handle)

    def wiki(self) -> httpx.MockTransport:
        def handle(req: httpx.Request) -> httpx.Response:
            q = req.url.params
            self.seen.append(f"wiki {q['entity']} {q['property']}")
            assert q["action"] == "wbgetclaims" and "Fetchbox" in req.headers["user-agent"]
            values = self.claims.get((q["entity"], q["property"]), [])
            claims = [{"rank": "normal", "mainsnak": {"datavalue": {"value": v}}} for v in values]
            return httpx.Response(200, json={"claims": {q["property"]: claims}})

        return httpx.MockTransport(handle)

    def deezer(self) -> httpx.MockTransport:
        def handle(req: httpx.Request) -> httpx.Response:
            self.seen.append(f"deezer {req.url.path}")
            if req.url.path == f"/artist/{DEEZER}/top":
                return httpx.Response(200, json={"data": self.top})
            return httpx.Response(200, json={"error": {"message": "no"}})

        return httpx.MockTransport(handle)


def setup(server: Running, *, wikidata: str | None = QID, fail: bool = False) -> Fakes:
    f = Fakes()
    music = server.app.state.music
    music.transport, music.interval = f.mb(), 0
    music.deezer_transport = f.deezer()
    pm = server.app.state.person_music
    pm.wiki_transport = f.wiki()
    pm._kept.clear()
    music._links.clear()

    async def person(pid: int) -> PersonOut:
        if fail:
            raise MetadataError("unavailable", "TMDB unreachable")
        info = PersonInfo(tmdb_id=pid, name="Hans Zimmer", wikidata_id=wikidata)
        return PersonOut(source="tmdb", person=info)

    server.app.state.explore.person = person
    return f


def rows(body: dict[str, Any]) -> dict[str, list[str]]:
    return {r["key"]: [i["name"] for i in r["items"]] for r in body["rows"]}


async def test_a_composers_music_a_row_a_kind(c: httpx.AsyncClient, server: Running) -> None:
    f = setup(server)
    r = await c.get("/trending/explore/person/947/music")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    assert body["artist"]["mbid"] == ZIMMER and body["artist"]["in_library"] is None
    assert body["artist"]["name"] == "Hans Zimmer"
    # most played songs first; soundtracks before albums (more of them: a composer's)
    assert [r["key"] for r in body["rows"]] == [
        "music_songs", "music_soundtracks", "music_albums", "music_eps", "music_singles",
        "music_live", "music_compilations"]  # fmt: skip
    got = rows(body)
    assert got["music_soundtracks"] == ["New Score", "Old Score", "Undated Score"]
    assert got["music_albums"] == ["Second Album", "Own Album"]
    assert got["music_eps"] == ["An EP"] and got["music_singles"] == ["A Single"]
    assert got["music_live"] == ["Live at Prague"] and got["music_compilations"] == ["Best Of"]
    assert "Remixed" not in [n for names in got.values() for n in names]
    assert got["music_songs"] == ["Time", "Cornfield Chase"]
    song = body["rows"][0]["items"][0]
    assert song["song"] == {"name": "Time", "artist": "Hans Zimmer", "isrc": None}
    assert song["poster_url"] == "https://dz/inception.jpg" and song["byline"] == "Inception"
    one = body["rows"][1]["items"][0]
    assert one["album"]["mbid"] == GROUPS[1]["id"] and one["year"] == 2024
    assert one["poster_url"] == (
        f"https://coverartarchive.org/release-group/{GROUPS[1]['id']}/front-250"
    )
    assert one["title_id"] is None and one["byline"] == "Hans Zimmer"
    # kept: asked once
    asked = len(f.seen)
    assert (await c.get("/trending/explore/person/947/music")).json() == body
    assert len(f.seen) == asked


async def test_songs_only_from_their_own_deezer_artist(
    c: httpx.AsyncClient, server: Running
) -> None:
    """A Deezer page MusicBrainz links to two artists (two of a name): no songs from it."""
    f = setup(server)
    f.deezer_owner = {DEEZER: [ZIMMER, OTHER]}
    body = (await c.get("/trending/explore/person/947/music")).json()
    assert "music_songs" not in rows(body) and "music_albums" in rows(body)
    assert not any(s.startswith("deezer") for s in f.seen)


async def test_found_through_wikidata_when_musicbrainz_has_no_link(
    c: httpx.AsyncClient, server: Running
) -> None:
    f = setup(server)
    f.url_rels = {}
    f.claims[(QID, "P434")] = [ZIMMER]
    body = (await c.get("/trending/explore/person/947/music")).json()
    assert body["artist"]["mbid"] == ZIMMER and len(body["rows"]) == 7
    assert f"wiki {QID} P434" in f.seen


async def test_never_a_guess(c: httpx.AsyncClient, server: Running) -> None:
    """No Wikidata item, none linked, more than one, not an id: no artist, no rows."""
    empty = {"artist": None, "rows": []}
    setup(server, wikidata=None)
    assert (await c.get("/trending/explore/person/1/music")).json() == empty
    f = setup(server)
    f.url_rels = {}
    assert (await c.get("/trending/explore/person/2/music")).json() == empty
    f = setup(server)
    f.url_rels = {QID: [ZIMMER, OTHER]}  # (two artists: which? neither)
    f.claims[(QID, "P434")] = [ZIMMER, OTHER]
    assert (await c.get("/trending/explore/person/3/music")).json() == empty
    f = setup(server)
    f.url_rels = {}
    f.claims[(QID, "P434")] = ["not an id"]
    assert (await c.get("/trending/explore/person/4/music")).json() == empty
    # TMDB down: nothing (the page itself says so)
    setup(server, fail=True)
    assert (await c.get("/trending/explore/person/5/music")).json() == empty
    assert (await c.get("/trending/explore/person/0/music")).status_code == 422


async def test_musicbrainz_down_asked_again_soon(c: httpx.AsyncClient, server: Running) -> None:
    f = setup(server)
    f.down = True
    assert (await c.get("/trending/explore/person/947/music")).json()["artist"] is None
    f.down = False
    body = (await c.get("/trending/explore/person/947/music")).json()
    assert body["artist"]["mbid"] == ZIMMER  # (not kept for hours: asked again)


async def test_in_your_music_what_you_have_first(c: httpx.AsyncClient, server: Running) -> None:
    setup(server)
    music = server.app.state.music
    mine = SimpleNamespace(id="t-zim", mbid=ZIMMER, name="Hans Zimmer", sort_name="Zimmer, Hans")

    def album(n: int, name: str, when: date | None, kind: str, secondary: list[str],
              state: str, monitored: bool = True) -> Any:  # fmt: skip
        a = SimpleNamespace(mbid=f"m{n}", name=name, release_date=when, kind=kind,
                            secondary_types=secondary)  # fmt: skip
        return (a, SimpleNamespace(state=state, monitored=monitored), [])

    library = [
        album(1, "Wanted Album", date(2023, 1, 1), "album", [], "missing"),
        album(2, "Had Score", date(2010, 1, 1), "other", ["Soundtrack"], "acquired"),
        album(3, "Had Live", date(2012, 1, 1), "live", ["Live"], "acquired"),
        album(5, "Wanted Score", date(2021, 1, 1), "other", ["Soundtrack"], "missing"),
        album(6, "Unwanted Album", date(2024, 1, 1), "album", [], "missing", monitored=False),
        album(7, "Had Album", date(2001, 1, 1), "album", [], "acquired"),
        album(8, "A Single", date(2024, 1, 1), "single", [], "missing"),
        album(9, "A Remix", date(2024, 1, 1), "other", ["Remix"], "acquired"),  # (not listed)
    ]

    async def artists() -> list[Any]:
        return [SimpleNamespace(id="t-x", mbid=OTHER, name="x", sort_name="x"), mine]

    async def albums(title_id: str) -> list[Any]:
        assert title_id == "t-zim"
        return library

    music.artists, music.albums = artists, albums
    body = (await c.get("/trending/explore/person/947/music")).json()
    assert body["artist"]["in_library"] == "t-zim" and body["artist"]["sort_name"] == "Zimmer, Hans"
    got = rows(body)
    # what you have first, then what's wanted, then the rest; newest first in each
    assert got["music_albums"] == ["Had Album", "Wanted Album", "Unwanted Album"]
    assert got["music_soundtracks"] == ["Had Score", "Wanted Score"]
    assert got["music_live"] == ["Had Live"] and got["music_singles"] == ["A Single"]
    assert "A Remix" not in [n for names in got.values() for n in names]
    assert {i["title_id"] for r in body["rows"] for i in r["items"]} == {"t-zim"}


async def test_a_musicians_own_page(c: httpx.AsyncClient, server: Running) -> None:
    """Not on TMDB: their music here; on TMDB: their person page is theirs (no rows); one
    MusicBrainz doesn't know: 404; MusicBrainz down: no artist (the page says so)."""
    f = setup(server)
    discovery = server.app.state.explore.discovery
    old = discovery.provider
    try:
        r = await c.get(f"/trending/explore/artist/{ZIMMER}")  # (no TMDB key: none)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["artist"]["name"] == "Hans Zimmer" and body["person_tmdb_id"] is None
        assert rows(body)["music_soundtracks"][0] == "New Score"
        discovery.provider = lambda: Tmdb({QID: (947, "Hans Zimmer")})
        server.app.state.person_music._kept.clear()
        body = (await c.get(f"/trending/explore/artist/{ZIMMER}")).json()
        assert body["person_tmdb_id"] == 947 and body["rows"] == []
        assert (await c.get(f"/trending/explore/artist/{OTHER}")).status_code == 404
        assert (await c.get("/trending/explore/artist/nope")).status_code == 422
        server.app.state.music._links.clear()
        f.down = True
        body = (await c.get(f"/trending/explore/artist/{THOM}")).json()
        assert body["artist"] is None and body["rows"] == []
    finally:
        discovery.provider = old


class Tmdb(TmdbProvider):
    def __init__(self, people: dict[str, tuple[int, str]]) -> None:
        super().__init__(TmdbSettings(api_key="k"))  # type: ignore[arg-type]
        self.people = people

    async def person_by_wikidata(self, qid: str) -> tuple[int, str] | None:
        return self.people.get(qid)


async def test_a_music_artists_movies_and_shows(c: httpx.AsyncClient, server: Running) -> None:
    f = setup(server)
    discovery = server.app.state.explore.discovery
    old = discovery.provider
    try:
        # no TMDB key: none
        r = await c.get(f"/trending/explore/artist/{ZIMMER}/person")
        assert r.status_code == 200 and r.json() == {"tmdb_id": None, "name": ""}
        discovery.provider = lambda: Tmdb({QID: (947, "Hans Zimmer")})
        server.app.state.person_music._kept.clear()
        r = await c.get(f"/trending/explore/artist/{ZIMMER}/person")
        assert r.json() == {"tmdb_id": 947, "name": "Hans Zimmer"}
        # TMDB without them: Wikidata's TMDB id
        discovery.provider = lambda: Tmdb({})
        server.app.state.person_music._kept.clear()
        f.claims[(QID, "P4985")] = ["947"]
        assert (await c.get(f"/trending/explore/artist/{ZIMMER}/person")).json()["tmdb_id"] == 947
        # no Wikidata item linked (or no such artist): none
        f.artists[OTHER] = {"name": "Other", "type": "Person", "relations": []}
        assert (await c.get(f"/trending/explore/artist/{OTHER}/person")).json()["tmdb_id"] is None
        assert (await c.get("/trending/explore/artist/nope/person")).status_code == 422
    finally:
        discovery.provider = old


async def test_a_bands_members_and_a_solo_artists_bands(
    c: httpx.AsyncClient, server: Running
) -> None:
    f = setup(server)
    f.artists[BAND] = {"name": "Radiohead", "type": "Group", "relations": [
        member(THOM, "Thom Yorke", attrs=["lead vocals"]),
        member(THOM, "Thom Yorke", attrs=["guitar"]),  # (once per instrument: once)
        member(JONNY, "Jonny Greenwood", begin="1985"),
        member(SYD, "Syd Old", begin="1985", end="1990-04", ended=True),
        {"type": "artist rename", "direction": "backward", "artist": {"id": OTHER, "name": "x"}},
    ]}  # fmt: skip
    f.artists[THOM] = {"name": "Thom Yorke", "type": "Person", "relations": [
        member(BAND, "Radiohead", direction="forward"),
        member(OTHER, "On a Friday", end="1991", ended=True, direction="forward"),
        {"type": "is person", "direction": "forward", "artist": {"id": JONNY, "name": "alias"}},
    ]}  # fmt: skip
    f.artists[OTHER] = {"name": "Solo Singer", "type": "Person", "relations": []}
    f.artists[JONNY] = {"name": "An Orchestra", "type": "Orchestra", "relations": []}

    async def artists() -> list[Any]:
        return [SimpleNamespace(id="t-thom", mbid=THOM, name="Thom Yorke", sort_name="Yorke")]

    server.app.state.music.artists = artists
    body = (await c.get("/music/members", params={"artist": BAND})).json()
    assert body["kind"] == "members"
    # still in it first (the earliest to join first, those with no year after), then who left
    assert [(p["name"], p["current"], p["begin_year"], p["end_year"]) for p in body["people"]] == [
        ("Jonny Greenwood", True, 1985, None), ("Thom Yorke", True, None, None),
        ("Syd Old", False, 1985, 1990)]  # fmt: skip
    assert [p["in_library"] for p in body["people"]] == [None, "t-thom", None]
    assert not any(p["self"] for p in body["people"])
    # a solo artist: themselves first (even alone), then the bands they're in
    body = (await c.get("/music/members", params={"artist": THOM})).json()
    assert body["kind"] == "solo"
    assert [(p["name"], p["self"], p["current"]) for p in body["people"]] == [
        ("Thom Yorke", True, True), ("Radiohead", False, True),
        ("On a Friday", False, False)]  # fmt: skip
    assert body["people"][0]["in_library"] == "t-thom"
    body = (await c.get("/music/members", params={"artist": OTHER})).json()
    assert body["kind"] == "solo" and [p["name"] for p in body["people"]] == ["Solo Singer"]
    # not a person, no members, no bands: none
    body = (await c.get("/music/members", params={"artist": JONNY})).json()
    assert body == {"kind": "", "people": []}
    # MusicBrainz down, or no such artist: none (the page shows no row)
    server.app.state.music._links.clear()
    f.down = True
    assert (await c.get("/music/members", params={"artist": BAND})).json()["people"] == []
    assert (await c.get("/music/members", params={"artist": "nope"})).status_code == 422


def test_band_people_merges_and_orders() -> None:
    e = {"relations": [
        member("a", "Left And Back", begin="1990", end="1995", ended=True),
        member("a", "Left And Back", begin="2005"),  # (rejoined: still in it, from 1990)
        member("b", "Founder", begin="1980"),
        member("c", "Gone", begin="1980", end="1982", ended=True),
        member("d", "Gone Later", begin="1981", end="1999", ended=True),
        member("e", "", begin="1980"),  # (no name: not listed)
        {"type": "member of band", "direction": "backward", "artist": None},
    ]}  # fmt: skip
    got = band_people(e, "backward")
    assert [(p.mbid, p.current, p.begin_year, p.end_year) for p in got] == [
        ("b", True, 1980, None), ("a", True, 1990, None),
        ("c", False, 1980, 1982), ("d", False, 1981, 1999)]  # fmt: skip
    assert band_people(e, "forward") == []


async def test_musicbrainz_and_tmdb_by_wikidata() -> None:
    """The clients' own: MusicBrainz's one artist for an item (none, or two: None)."""
    f = Fakes()
    mb = MusicBrainzClient(transport=f.mb(), interval=0)
    try:
        assert await mb.artist_by_wikidata(QID) == ZIMMER
        assert await mb.artist_by_wikidata("Q1") is None
        assert await mb.artist_by_wikidata("not-a-qid") is None
        f.url_rels[QID] = [ZIMMER, ZIMMER]  # (the same one twice: them)
        assert await mb.artist_by_wikidata(QID) == ZIMMER
        f.url_rels[QID] = [ZIMMER, OTHER]
        assert await mb.artist_by_wikidata(QID) is None
    finally:
        await mb.aclose()


async def test_who_they_worked_with(c: httpx.AsyncClient, server: Running) -> None:
    """Everyone else credited on what they're credited on, the most often first (then the
    latest); not themselves, not Various Artists; in the library: their title."""
    setup(server)

    async def artists() -> list[Any]:
        return [SimpleNamespace(id="t-ed", mbid=ED, name="Ed Sheeran", sort_name="Sheeran")]

    server.app.state.music.artists = artists
    r = await c.get(f"/trending/explore/artist/{ZIMMER}/worked-with")
    assert r.status_code == 200, r.text
    assert r.json()["people"] == [
        {"mbid": ED, "name": "Ed Sheeran", "releases": 2, "in_library": "t-ed"},
        {"mbid": POST, "name": "Post Malone", "releases": 1, "in_library": None},
    ]
    # the same read as their page's music (kept: asked once)
    f = setup(server)
    server.app.state.music.artists = artists
    await c.get(f"/trending/explore/artist/{ZIMMER}/worked-with")
    await c.get(f"/trending/explore/artist/{ZIMMER}")
    assert sum(1 for x in f.seen if x == "mb /release-group") == 1
    # MusicBrainz down: none
    f = setup(server)
    f.down = True
    assert (await c.get(f"/trending/explore/artist/{ZIMMER}/worked-with")).json() == {"people": []}
    assert (await c.get("/trending/explore/artist/nope/worked-with")).status_code == 422


async def test_a_long_list_refused_part_way_shows_what_was_read() -> None:
    """MusicBrainz refusing a later page (busy): the pages read so far, and not all; the
    first refused: an error, as before."""
    pages: list[int] = []

    def handle(req: httpx.Request) -> httpx.Response:
        offset = int(req.url.params["offset"])
        pages.append(offset)
        if offset >= 100:
            return httpx.Response(503, json={"error": "busy"})
        groups = [group(n, f"G{n}", "2020-01-01") for n in range(100)]
        groups[0]["artist-credit"] = credit((ZIMMER, "Hans Zimmer"), (ED, "Ed Sheeran"))
        return httpx.Response(200, json={"release-groups": groups, "release-group-count": 250})

    mb = MusicBrainzClient(transport=httpx.MockTransport(handle), interval=0)
    try:
        got, whole = await mb.albums_some(ZIMMER, pages=5, credits=True)
        assert len(got) == 100 and not whole
        assert got[0].credits == [(ZIMMER, "Hans Zimmer"), (ED, "Ed Sheeran")]
        # the plain list: all or an error, as before
        with pytest.raises(MusicBrainzError, match="busy"):
            await mb.albums(ZIMMER)
    finally:
        await mb.aclose()


def test_a_collaboration_is_a_band_of_a_few() -> None:
    """A duo's project (The Throne): its collaborators as its members; someone's projects
    among their bands."""
    from fetchbox.providers.metadata.musicbrainz import credited

    e = {"relations": [
        {"type": "collaboration", "direction": "backward", "artist": {"id": "j", "name": "Jay-Z"}},
        {"type": "collaboration", "direction": "backward", "artist": {"id": "k", "name": "Kanye"}},
        {"type": "collaboration", "direction": "forward", "artist": {"id": "p", "name": "Proj"}},
    ]}  # fmt: skip
    assert [p.name for p in band_people(e, "backward")] == ["Jay-Z", "Kanye"]
    assert [p.name for p in band_people(e, "forward")] == ["Proj"]
    g = {"artist-credit": [
        {"artist": {"id": "a", "name": "A"}}, "junk", {"artist": {"id": "a", "name": "A"}},
        {"artist": {"id": "b", "name": "B"}}, {"artist": {"name": "no id"}},
    ]}  # fmt: skip
    assert credited(g) == [("a", "A"), ("b", "B")]
