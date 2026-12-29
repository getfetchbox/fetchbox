"""Albums' covers kept by Fetchbox: the Cover Art Archive's fetched once (its redirects
followed) and served from the data folder after, kept by the browser too; one the archive
has none of remembered a while; never anything but a picture; anyone signed in."""

from __future__ import annotations

import asyncio

import httpx

from tests.conftest import Running
from tests.test_requests import requester

ALBUM = "48140466-cff6-3222-bd55-63c27e43190d"
NONE = "00000000-0000-0000-0000-000000000001"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def archive(asked: list[str], *, body: bytes = JPEG, slow: float = 0) -> httpx.MockTransport:
    """The archive: ALBUM's cover by its two redirects (archive.org, then its server)."""

    async def handle(req: httpx.Request) -> httpx.Response:
        asked.append(str(req.url))
        if req.url.host == "coverartarchive.org":
            if ALBUM in req.url.path:
                return httpx.Response(
                    307, headers={"Location": "https://archive.org/download/x.jpg"}
                )
            return httpx.Response(404)
        if req.url.host == "archive.org":
            return httpx.Response(302, headers={"Location": "https://ia1.us.archive.org/x.jpg"})
        await asyncio.sleep(slow)
        return httpx.Response(200, content=body, headers={"Content-Type": "image/jpeg"})

    return httpx.MockTransport(handle)


async def test_a_cover_is_fetched_once_then_kept(c: httpx.AsyncClient, server: Running) -> None:
    asked: list[str] = []
    server.app.state.covers.transport = archive(asked)
    r = await c.get(f"/covers/{ALBUM}/250")
    assert r.status_code == 200 and r.content == JPEG
    assert r.headers["content-type"] == "image/jpeg"
    assert "max-age" in r.headers["cache-control"]
    assert asked[0] == f"https://coverartarchive.org/release-group/{ALBUM}/front-250"
    assert len(asked) == 3  # (its two redirects followed)
    # kept: from the data folder, nothing more asked of the archive
    again = await c.get(f"/covers/{ALBUM}/250")
    assert again.content == JPEG and len(asked) == 3
    # another size: its own
    assert (await c.get(f"/covers/{ALBUM}/500")).status_code == 200 and len(asked) == 6


async def test_no_cover_is_remembered(c: httpx.AsyncClient, server: Running) -> None:
    asked: list[str] = []
    server.app.state.covers.transport = archive(asked)
    assert (await c.get(f"/covers/{NONE}/250")).status_code == 404
    assert (await c.get(f"/covers/{NONE}/250")).status_code == 404
    assert len(asked) == 1  # (not asked again on every visit)


async def test_only_pictures_and_never_half_one(c: httpx.AsyncClient, server: Running) -> None:
    asked: list[str] = []
    covers = server.app.state.covers
    covers.transport = archive(asked, body=b"<html>verifying your browser</html>")
    assert (await c.get(f"/covers/{ALBUM}/250")).status_code == 404
    assert not list(covers.folder.glob(f"{ALBUM}*"))  # (not kept: asked again next time)
    covers.transport = archive(asked)
    assert (await c.get(f"/covers/{ALBUM}/250")).status_code == 200
    assert not list(covers.folder.glob("*.part"))
    # the archive unreachable: none now, asked again next time
    covers.transport = httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x")))
    assert (await c.get(f"/covers/{ALBUM}/500")).status_code == 404
    covers.transport = archive(asked)
    assert (await c.get(f"/covers/{ALBUM}/500")).status_code == 200


async def test_asked_for_at_once_fetched_once(c: httpx.AsyncClient, server: Running) -> None:
    asked: list[str] = []
    server.app.state.covers.transport = archive(asked, slow=0.3)
    got = await asyncio.gather(*[c.get(f"/covers/{ALBUM}/250") for _ in range(5)])
    assert all(r.status_code == 200 and r.content == JPEG for r in got)
    assert len(asked) == 3


async def test_bad_requests(c: httpx.AsyncClient, server: Running) -> None:
    for path in (f"/covers/{ALBUM}/300", "/covers/not-an-id/250", f"/covers/{ALBUM.upper()}/250"):
        assert (await c.get(path)).status_code == 422, path


async def test_anyone_signed_in(c: httpx.AsyncClient, server: Running) -> None:
    async def plex() -> tuple[str, str]:  # (requests need a media server)
        return ("plex", "Plex")

    server.app.state.integrations.media_server = plex
    asked: list[str] = []
    server.app.state.covers.transport = archive(asked)
    async with requester(server, c) as (ui, _):
        assert (await ui.get(f"/covers/{ALBUM}/250")).status_code == 200
    async with server.client("") as anon:
        assert (await anon.get(f"/covers/{ALBUM}/250")).status_code == 401


async def test_an_added_artists_covers_are_fetched_meanwhile(
    c: httpx.AsyncClient, server: Running
) -> None:
    from tests.test_music_about import _fakes, _profile
    from tests.test_musicbrainz import ARTIST

    asked: list[str] = []
    covers = server.app.state.covers
    covers.transport = archive(asked)
    _fakes(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    assert r.status_code == 201, r.text
    for _ in range(50):
        if covers._file(ALBUM, 250).is_file():
            break
        await asyncio.sleep(0.05)
    assert covers._file(ALBUM, 250).is_file()  # (Dummy: before anyone opens the page)
    mine = [u for u in asked if ALBUM in u]
    assert (await c.get(f"/covers/{ALBUM}/250")).status_code == 200
    assert [u for u in asked if ALBUM in u] == mine  # (from the copy)


async def test_a_chosen_picture_comes_from_fetchboxs_copy(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Change picture: Fetchbox keeps a copy (fetched as it's chosen) and the page shows
    that, at once; outside apps still get the picture's own address. A new choice, a new
    copy's address; none chosen, none; one that can't be fetched: 404 (the page falls back
    to its own address)."""
    from tests.test_music_about import _fakes, _profile
    from tests.test_musicbrainz import ARTIST

    asked: list[str] = []
    mine = "https://pictures.example.com/portishead.jpg"

    def handle(req: httpx.Request) -> httpx.Response:
        asked.append(str(req.url))
        if str(req.url) == mine:
            return httpx.Response(200, content=JPEG)
        return httpx.Response(404)

    pictures = server.app.state.pictures
    pictures.transport = httpx.MockTransport(handle)
    _fakes(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    tid = r.json()["id"]
    assert r.json()["picture_copy"] is None
    assert (await c.get(f"/titles/{tid}/picture")).status_code == 404  # (none chosen)
    t = (await c.put(f"/titles/{tid}/picture", json={"url": mine})).json()
    assert t["poster_url"] == mine
    copy = t["picture_copy"]
    assert copy.startswith(f"/api/v1/titles/{tid}/picture?v=")
    got = await c.get(copy.removeprefix("/api/v1"))
    assert got.status_code == 200 and got.content == JPEG
    assert "immutable" in got.headers["cache-control"]
    n = len(asked)
    assert (await c.get(copy.removeprefix("/api/v1"))).status_code == 200 and len(asked) == n
    assert asked.count(mine) == 1  # (fetched once: as it was chosen, or as first shown)
    # another choice: another address for its copy; one that can't be fetched: 404
    other = "https://pictures.example.com/gone.jpg"
    t2 = (await c.put(f"/titles/{tid}/picture", json={"url": other})).json()
    assert t2["picture_copy"] != copy
    assert (await c.get(t2["picture_copy"].removeprefix("/api/v1"))).status_code == 404
    # automatic again: no copy
    t3 = (await c.put(f"/titles/{tid}/picture", json={"url": None})).json()
    assert t3["picture_copy"] is None


async def test_a_chosen_background_comes_from_fetchboxs_copy(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Change background: the wide picture behind a title's page, chosen as its picture is
    (Fetchbox's copy, its own address too), its poster left alone; kept through a refresh
    of its details; none again: its sources'. Offered: its other pictures too."""
    from tests.test_music_about import _fakes, _profile
    from tests.test_musicbrainz import ARTIST

    wide = "https://pictures.example.com/portishead-wide.jpg"

    def handle(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=JPEG) if str(req.url) == wide else httpx.Response(404)

    server.app.state.pictures.transport = httpx.MockTransport(handle)
    _fakes(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    tid = r.json()["id"]
    assert r.json()["background_copy"] is None and r.json()["background_url"] is None
    assert (await c.get(f"/titles/{tid}/background")).status_code == 404
    offered = (await c.get(f"/titles/{tid}/backgrounds")).json()
    assert offered["chosen"] is False
    assert all(o["url"] for o in offered["options"])
    t = (await c.put(f"/titles/{tid}/background", json={"url": wide})).json()
    assert t["background_url"] == wide
    assert t["picture_copy"] is None
    copy = t["background_copy"]
    assert copy.startswith(f"/api/v1/titles/{tid}/background?v=")
    got = await c.get(copy.removeprefix("/api/v1"))
    assert got.status_code == 200 and got.content == JPEG
    offered = (await c.get(f"/titles/{tid}/backgrounds")).json()
    assert offered["chosen"] is True and offered["current"] == wide
    from fetchbox.modules.media.service import _keep_poster

    kept = _keep_poster({"background_choice": wide}, {})  # (its details read again)
    assert kept["background_choice"] == wide
    t2 = (await c.put(f"/titles/{tid}/background", json={"url": None})).json()
    assert t2["background_copy"] is None and t2["background_url"] is None
    bad = await c.put(f"/titles/{tid}/background", json={"url": "ftp://x"})
    assert bad.status_code == 422
