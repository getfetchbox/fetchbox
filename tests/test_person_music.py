"""The same person in movies and in Music, matched only by id: a film person's albums on their
page (MusicBrainz's link to their Wikidata item, else Wikidata's MusicBrainz id), what's in the
library first; a Music artist's movies and shows (their Wikidata item, TMDB's person for it,
else Wikidata's TMDB id). Nothing found, or a service down: nothing shown, never a guess."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import httpx

from fetchbox.modules.trending.explore import PersonInfo, PersonOut
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.musicbrainz import MusicBrainzClient
from fetchbox.providers.metadata.tmdb import TmdbProvider, TmdbSettings
from tests.conftest import Running

ZIMMER = "e6de1f3b-6484-491c-88dd-6d619f142abc"
OTHER = "11111111-2222-3333-4444-555555555555"
QID = "Q76364"


def group(n: int, title: str, when: str | None, *secondary: str, primary: str = "Album") -> dict:
    return {"id": f"00000000-0000-0000-0000-{n:012d}", "title": title, "primary-type": primary,
            "secondary-types": list(secondary), "first-release-date": when or ""}  # fmt: skip


GROUPS = [
    group(1, "Old Score", "1995-01-01", "Soundtrack"),
    group(2, "New Score", "2024-03-01", "Soundtrack"),
    group(3, "Own Album", "2020-01-01"),
    group(4, "Live at Prague", "2017-01-01", "Live"),  # (live, compilation: not listed)
    group(5, "Best Of", "2019-01-01", "Compilation"),
    group(6, "Undated Score", None, "Soundtrack"),  # (no date: a promo, often: last of the scores)
    group(7, "New Score!", "2024-02-01", "Soundtrack"),  # (the same, written another way: once)
]


class Fakes:
    """MusicBrainz and Wikidata, answering as told; every request seen."""

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.url_rels: dict[str, list[str]] = {QID: [ZIMMER]}  # Wikidata item -> artists
        self.claims: dict[tuple[str, str], list[str]] = {}
        self.artist_wikidata: dict[str, str] = {ZIMMER: QID}
        self.down = False

    def mb(self) -> httpx.MockTransport:
        def handle(req: httpx.Request) -> httpx.Response:
            p = req.url.path.removeprefix("/ws/2")
            self.seen.append(f"mb {p}")
            if self.down:
                return httpx.Response(500)
            if p == "/url":
                qid = str(req.url.params["resource"]).rsplit("/", 1)[-1]
                if qid not in self.url_rels:
                    return httpx.Response(404)
                rels = [{"type": "wikidata", "artist": {"id": a, "name": "x"}}
                        for a in self.url_rels[qid]]  # fmt: skip
                return httpx.Response(200, json={"resource": "x", "relations": rels})
            if p == "/release-group":
                assert req.url.params["type"] == "album|ep"
                return httpx.Response(200, json={"release-groups": GROUPS,
                                                 "release-group-count": len(GROUPS)})  # fmt: skip
            if p.startswith("/artist/"):
                mbid = p.rsplit("/", 1)[-1]
                rels = []
                if mbid in self.artist_wikidata:
                    url = f"https://www.wikidata.org/wiki/{self.artist_wikidata[mbid]}"
                    rels = [{"type": "wikidata", "url": {"resource": url}}]
                return httpx.Response(200, json={"id": mbid, "name": "x", "relations": rels})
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


def setup(server: Running, *, wikidata: str | None = QID, fail: bool = False) -> Fakes:
    f = Fakes()
    music = server.app.state.music
    music.transport, music.interval = f.mb(), 0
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


async def test_a_composers_albums_soundtracks_first(c: httpx.AsyncClient, server: Running) -> None:
    f = setup(server)
    r = await c.get("/trending/explore/person/947/music")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    assert body["artist"]["mbid"] == ZIMMER and body["artist"]["in_library"] is None
    assert body["artist"]["name"] == "Hans Zimmer"
    assert [i["name"] for i in body["items"]] == [
        "New Score", "Old Score", "Undated Score", "Own Album"]  # fmt: skip
    one = body["items"][0]
    assert one["album"]["mbid"] == GROUPS[1]["id"] and one["year"] == 2024
    assert (
        one["poster_url"]
        == f"https://coverartarchive.org/release-group/{GROUPS[1]['id']}/front-250"
    )
    assert one["title_id"] is None and one["byline"] == "Hans Zimmer"
    # kept: asked once
    asked = len(f.seen)
    assert (await c.get("/trending/explore/person/947/music")).json() == body
    assert len(f.seen) == asked


async def test_found_through_wikidata_when_musicbrainz_has_no_link(
    c: httpx.AsyncClient, server: Running
) -> None:
    f = setup(server)
    f.url_rels = {}
    f.claims[(QID, "P434")] = [ZIMMER]
    body = (await c.get("/trending/explore/person/947/music")).json()
    assert body["artist"]["mbid"] == ZIMMER and len(body["items"]) == 4
    assert f"wiki {QID} P434" in f.seen


async def test_never_a_guess(c: httpx.AsyncClient, server: Running) -> None:
    """No Wikidata item, none linked, more than one, not an id: no artist, no albums."""
    empty = {"artist": None, "items": []}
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

    rows = [
        album(1, "Wanted Album", date(2023, 1, 1), "album", [], "missing"),
        album(2, "Had Score", date(2010, 1, 1), "other", ["Soundtrack"], "acquired"),
        album(3, "Had Live", date(2012, 1, 1), "live", ["Live"], "acquired"),  # (yours: shown)
        album(4, "Live Not Had", date(2015, 1, 1), "live", ["Live"], "missing"),  # (not)
        album(5, "Wanted Score", date(2021, 1, 1), "other", ["Soundtrack"], "missing"),
        album(6, "Unwanted Album", date(2024, 1, 1), "album", [], "missing", monitored=False),
        album(7, "A Single", date(2024, 1, 1), "single", [], "missing"),  # (not)
    ]

    async def artists() -> list[Any]:
        return [SimpleNamespace(id="t-x", mbid=OTHER, name="x", sort_name="x"), mine]

    async def albums(title_id: str) -> list[Any]:
        assert title_id == "t-zim"
        return rows

    music.artists, music.albums = artists, albums
    body = (await c.get("/trending/explore/person/947/music")).json()
    assert body["artist"]["in_library"] == "t-zim" and body["artist"]["sort_name"] == "Zimmer, Hans"
    # what you have (scores first), then what's wanted (scores first), then the rest
    assert [i["name"] for i in body["items"]] == [
        "Had Score", "Had Live", "Wanted Score", "Wanted Album", "Unwanted Album"]  # fmt: skip
    assert {i["title_id"] for i in body["items"]} == {"t-zim"}
    assert body["items"][0]["album"]["mbid"] == "m2"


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
        # no Wikidata item linked: none
        assert (await c.get(f"/trending/explore/artist/{OTHER}/person")).json()["tmdb_id"] is None
        assert (await c.get("/trending/explore/artist/nope/person")).status_code == 422
    finally:
        discovery.provider = old


async def test_musicbrainz_and_tmdb_by_wikidata() -> None:
    """The clients' own: MusicBrainz's one artist for an item (none, or two: None); TMDB's
    person page gives their Wikidata item."""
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
