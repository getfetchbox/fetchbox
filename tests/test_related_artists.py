"""Artists like an artist: by the Deezer page MusicBrainz links to them alone (never a
namesake's, as by name), the most listened of several; each one's own MusicBrainz artist
where MusicBrainz links its page to one, marked in the library by it, not by name."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from tests.conftest import Running

BAND = "8f6bd1e4-fbe1-4f50-aa9b-94c450ec0f11"
LIKE = "10adbe5e-a2c0-4bf3-8249-2b4cbf6e6ca8"  # an artist like it, in the library
SHARER = "00000000-0000-0000-0000-00000000000a"  # a namesake sharing a Deezer page


def mb(*, url_down: bool = False, deezer: bool = True) -> httpx.MockTransport:
    def handle(req: httpx.Request) -> httpx.Response:
        p = req.url.path.removeprefix("/ws/2")
        if p == f"/artist/{BAND}":
            rels = [{"type": "free streaming", "url": {"resource": f"https://www.deezer.com/artist/{i}"}}
                    for i in (8, 9)] if deezer else []  # fmt: skip
            return httpx.Response(200, json={"id": BAND, "name": "Band", "relations": rels})
        if p == "/url":
            if url_down:
                return httpx.Response(503, headers={"Retry-After": "0"})
            owners = {"8": [BAND], "9": [BAND], "20": [LIKE], "21": [LIKE, SHARER]}
            urls = [{"resource": u, "relations": [{"artist": {"id": a}} for a in owners[k]]}
                    for u in req.url.params.get_list("resource")
                    if (k := u.rsplit("/", 1)[-1]) in owners]  # fmt: skip
            return httpx.Response(200, json={"urls": urls})
        return httpx.Response(404)

    return httpx.MockTransport(handle)


def deezer(asked: list[str]) -> httpx.MockTransport:
    def handle(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.path)
        p = req.url.path
        if p in ("/artist/8", "/artist/9"):
            fans = 900 if p[-1] == "9" else 5
            return httpx.Response(200, json={"id": int(p[-1]), "nb_fan": fans})
        if p == "/artist/9/related":
            return httpx.Response(200, json={"data": [
                {"id": 20, "name": "Like Them", "picture_big": "https://dz/20.jpg"},
                {"id": 21, "name": "Shared Name"},
                {"id": 22, "name": "Unlinked"}]})  # fmt: skip
        if p == "/search/artist":  # by name: the namesake (more popular), its own "related"
            return httpx.Response(200, json={"data": [{"id": 7, "name": "Band"}]})
        if p == "/artist/7/related":
            return httpx.Response(200, json={"data": [{"id": 70, "name": "Namesake's Friend"}]})
        return httpx.Response(404)

    return httpx.MockTransport(handle)


@pytest.fixture
def setup(server: Running, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []
    related, music = server.app.state.related, server.app.state.music
    music.transport, music.interval = mb(), 0
    related.deezer_transport = music.deezer_transport = deezer(asked)

    def listenbrainz(req: httpx.Request) -> httpx.Response:  # (similar artists, by id)
        asked.append(f"lb:{req.url.params['artist_mbids']}")
        return httpx.Response(200, json=[
            {"artist_mbid": BAND, "name": "Band"},  # (itself: left out)
            {"artist_mbid": LIKE, "name": "Like Them", "score": 9}])  # fmt: skip

    related.listenbrainz_transport = httpx.MockTransport(listenbrainz)
    music._links.clear()
    library = [SimpleNamespace(id="t-like", kind="music", mbid=LIKE, name="Like Them (2)"),
               SimpleNamespace(id="t-shared", kind="music", mbid="someone-else",
                               name="Shared Name")]  # fmt: skip

    async def titles() -> list[Any]:
        return library

    monkeypatch.setattr(related.media, "all_titles", titles)
    return asked


async def test_by_the_page_musicbrainz_links(c: httpx.AsyncClient, setup: list[str]) -> None:
    r = await c.get("/discovery/related-artists", params={"name": "Band", "mbid": BAND})
    got = r.json()
    assert [(a["name"], a["mbid"], a["title_id"]) for a in got] == [
        ("Like Them", LIKE, "t-like"),  # (marked by its id, though named otherwise here)
        ("Shared Name", None, None),  # (a page two artists share: neither; not by name)
        ("Unlinked", None, None),
    ]
    assert "/artist/9/related" in setup  # (the most listened of its two pages)
    assert "/search/artist" not in setup  # (never by name)
    # by name (no id): as before
    old = (await c.get("/discovery/related-artists", params={"name": "Band"})).json()
    assert [a["name"] for a in old] == ["Namesake's Friend"]


async def test_no_page_of_its_own_listenbrainzs(
    c: httpx.AsyncClient, server: Running, setup: list[str]
) -> None:
    """No Deezer page MusicBrainz links to it alone (none, or one shared: both Nirvanas'):
    ListenBrainz's similar artists, by its id; never Deezer's by name."""
    server.app.state.music.transport = mb(deezer=False)
    r = await c.get("/discovery/related-artists", params={"name": "Band", "mbid": BAND})
    assert [(a["name"], a["mbid"], a["title_id"]) for a in r.json()] == [
        ("Like Them", LIKE, "t-like")
    ]
    assert f"lb:{BAND}" in setup and "/search/artist" not in setup


async def test_whose_unknown_marked_by_name(c: httpx.AsyncClient, server: Running,
                                            setup: list[str]) -> None:  # fmt: skip
    """MusicBrainz busy when asked whose each is: its own page still known (asked first,
    kept), the row shown, marked by name as before, and not kept (asked again next time)."""
    music = server.app.state.music
    own = await music.own_deezer(BAND, await music.links(BAND))
    assert own == [8, 9]
    music.transport = mb(url_down=True)

    async def kept_own(mbid: str, links: Any) -> list[int]:
        return own

    server.app.state.related.music = SimpleNamespace(
        links=music.links, own_deezer=kept_own, client=music.client
    )
    r = await c.get("/discovery/related-artists", params={"name": "Band", "mbid": BAND})
    got = {a["name"]: a["title_id"] for a in r.json()}
    assert got == {"Like Them": None, "Shared Name": "t-shared", "Unlinked": None}
    assert BAND not in server.app.state.related._by_id
