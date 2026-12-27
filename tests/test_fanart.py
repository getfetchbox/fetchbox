"""fanart.tv's music artwork (artist backgrounds, photos, albums' disc images), by
MusicBrainz id: only with the user's own personal key (Settings > Posters & info), sent
with Fetchbox's project key (a release carries it); without both, fanart.tv is never
asked and music looks as it always has. It adds to the pictures from elsewhere."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from fetchbox.built_in import fanart_project_key
from fetchbox.providers.metadata.fanart import NONE, parse
from tests.conftest import Running
from tests.test_music_about import PHOTO, _fakes, _profile
from tests.test_musicbrainz import ARTIST, DUMMY

PROJECT = "projectkey0123456789abcdef012345"
PERSONAL = "personalkey0123456789abcdef01234"
BG = "https://assets.fanart.tv/fanart/portishead-bg-best.jpg"
BG2 = "https://assets.fanart.tv/fanart/portishead-bg-other.jpg"
THUMB = "https://assets.fanart.tv/fanart/portishead-thumb.jpg"
DISC = "https://assets.fanart.tv/fanart/dummy-disc1.png"
DISC2 = "https://assets.fanart.tv/fanart/dummy-disc2.png"
COVER = "https://assets.fanart.tv/fanart/dummy-cover.jpg"


def artwork() -> dict[str, Any]:
    return {
        "name": "Portishead", "mbid_id": ARTIST,
        "artistbackground": [
            {"id": "1", "url": BG2, "likes": "1"},
            {"id": "2", "url": BG, "likes": "7"},
            {"id": "3", "url": "http://insecure.example/x.jpg", "likes": "99"},
        ],
        "artistthumb": [{"id": "4", "url": THUMB, "likes": "2"}],
        "hdmusiclogo": [{"id": "5", "url": "https://assets.fanart.tv/fanart/logo.png"}],
        "albums": {
            DUMMY: {
                "albumcover": [{"id": "6", "url": COVER, "likes": "0"}],
                "cdart": [{"id": "7", "url": DISC2, "disc": "2", "likes": "9"},
                          {"id": "8", "url": DISC, "disc": "1", "likes": "1"}],
            },
            "not-an-id": {"cdart": [{"url": DISC}]},
        },
    }  # fmt: skip


class FakeFanart:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        if self.status != 200:
            return httpx.Response(self.status, json={"status": "error"})
        if req.url.path == f"/v3/music/{ARTIST}":
            return httpx.Response(200, json=artwork())
        return httpx.Response(404, json={"status": "error", "error message": "Not found"})


def _fanart(server: Running, status: int = 200) -> FakeFanart:
    fake = FakeFanart(status)
    music = server.app.state.music
    music.fanart_transport = fake.transport
    music._art.clear()
    return fake


async def _personal(c: httpx.AsyncClient, key: str | None) -> None:
    r = await c.patch("/system/config", json={"fanart": {"personal_key": key}})
    assert r.status_code == 200, r.text


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCHBOX_FANART_PROJECT_KEY", PROJECT)


def test_the_best_liked_first_and_the_first_disc() -> None:
    art = parse(artwork())
    assert art.backgrounds == [BG, BG2]  # (most liked first; never one not over https)
    assert art.photos == [THUMB]
    assert set(art.albums) == {DUMMY}  # (an album only by its MusicBrainz id)
    assert art.albums[DUMMY].disc == DISC  # (disc 1, though disc 2's is liked more)
    assert art.albums[DUMMY].cover == COVER
    assert parse(None) == parse([]) == parse({}) == NONE


def test_the_project_key_is_built_into_releases_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FETCHBOX_FANART_PROJECT_KEY", raising=False)
    assert fanart_project_key() is None  # (run from the source code: none)
    monkeypatch.setenv("FETCHBOX_FANART_PROJECT_KEY", f" {PROJECT}\n")
    assert fanart_project_key() == PROJECT
    monkeypatch.setenv("FETCHBOX_FANART_PROJECT_KEY", "")
    assert fanart_project_key() is None


async def test_without_a_personal_key_fanart_is_never_asked(
    c: httpx.AsyncClient, server: Running, project: None
) -> None:
    fake = _fanart(server)
    assert (await c.get("/music/fanart")).json() == {"built_in": True, "on": False}
    got = (await c.get("/music/art", params={"artist": ARTIST})).json()
    assert got["on"] is False and got["background"] is None and got["albums"] == {}
    bg = await c.get("/music/backgrounds", params={"artists": ARTIST, "deezer": "8"})
    assert bg.json() == {"backgrounds": {}}
    assert fake.requests == []


async def test_without_the_project_key_a_personal_key_does_nothing(
    c: httpx.AsyncClient, server: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FETCHBOX_FANART_PROJECT_KEY", raising=False)
    fake = _fanart(server)
    await _personal(c, PERSONAL)
    assert (await c.get("/music/fanart")).json() == {"built_in": False, "on": False}
    got = (await c.get("/music/art", params={"artist": ARTIST})).json()
    assert got["on"] is False
    assert fake.requests == []


async def test_with_a_personal_key_the_artwork_both_keys_sent(
    c: httpx.AsyncClient, server: Running, project: None
) -> None:
    fake = _fanart(server)
    await _personal(c, f"  {PERSONAL}\n")  # (a pasted key's spaces left out)
    assert (await c.get("/music/fanart")).json() == {"built_in": True, "on": True}
    got = (await c.get("/music/art", params={"artist": ARTIST})).json()
    assert got["on"] is True
    assert got["background"] == BG and got["backgrounds"] == [BG, BG2]
    assert got["photo"] == THUMB
    assert got["albums"] == {DUMMY: {"cover": COVER, "disc": DISC}}
    (req,) = fake.requests
    assert req.url.host == "webservice.fanart.tv"
    assert req.url.params["api_key"] == PROJECT and req.url.params["client_key"] == PERSONAL
    assert req.headers["user-agent"].startswith("Fetchbox")
    # kept: asked once
    await c.get("/music/art", params={"artist": ARTIST})
    assert len(fake.requests) == 1
    # the key is a secret: read back masked
    cfg = (await c.get("/system/config")).json()["config"]
    assert cfg["fanart"]["personal_key"] == "********"
    # removed: never asked again
    await _personal(c, None)
    assert (await c.get("/music/art", params={"artist": ARTIST})).json()["on"] is False
    assert (await c.get("/music/fanart")).json()["on"] is False


async def test_none_there_or_fanart_down_nothing_and_asked_again_later(
    c: httpx.AsyncClient, server: Running, project: None
) -> None:
    await _personal(c, PERSONAL)
    fake = _fanart(server)
    other = "00000000-0000-0000-0000-0000000000ff"
    got = (await c.get("/music/art", params={"artist": other})).json()
    assert got["on"] is True and got["background"] is None and got["albums"] == {}
    music = server.app.state.music
    assert music._art[other][1] == 24 * 3600.0  # (none there: a day)
    for status in (500, 401):
        fake = _fanart(server, status)
        got = (await c.get("/music/art", params={"artist": ARTIST})).json()
        assert got["on"] is True and got["background"] is None
        assert music._art[ARTIST][1] == 300.0  # (not answering, or the key refused: minutes)
    assert len(fake.requests) == 1


async def test_explores_banner_by_id_never_by_name(
    c: httpx.AsyncClient, server: Running, project: None
) -> None:
    """The banner's artists: by MusicBrainz id, or a Deezer artist through the MusicBrainz
    artist MusicBrainz links that page to (8: the band); a page it links to no one (7, a
    namesake's) gets nothing."""
    _fakes(server)
    await _personal(c, PERSONAL)
    _fanart(server)
    got = await c.get("/music/backgrounds", params={"deezer": "8,7"})
    assert got.json() == {"backgrounds": {"dz:8": BG}}
    got = await c.get("/music/backgrounds", params={"artists": ARTIST})
    assert got.json() == {"backgrounds": {f"mb:{ARTIST}": BG}}
    for bad in ({"artists": "x"}, {"deezer": "abc"}, {"deezer": ",".join(["1"] * 11)}):
        assert (await c.get("/music/backgrounds", params=bad)).status_code == 422


async def test_a_photo_from_fanart_only_when_there_is_none_from_elsewhere(
    c: httpx.AsyncClient, server: Running, project: None
) -> None:
    await _personal(c, PERSONAL)
    _fakes(server)
    _fanart(server)
    got = (await c.get("/music/artist-photo", params={"artist": ARTIST, "big": True})).json()
    assert got["photo"] == PHOTO  # (Deezer's, as before: fanart.tv adds, never replaces)
    _fakes(server, deezer=False, commons=False)
    got = (await c.get("/music/artist-photo", params={"artist": ARTIST, "big": True})).json()
    assert got["photo"] == THUMB


async def test_change_picture_offers_fanarts_photos_after_the_others(
    c: httpx.AsyncClient, server: Running, project: None
) -> None:
    """An artist's Change picture: fanart.tv's photos of them (labelled so) after Deezer's
    and Commons', before the album covers; only with the user's key; never a wide one."""
    _fakes(server)
    _fanart(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    await server.app.state.music.describe(tid)
    labels = [o["label"] for o in (await c.get(f"/titles/{tid}/pictures")).json()["options"]]
    assert "fanart.tv" not in labels  # (no personal key: never asked)
    await _personal(c, PERSONAL)
    options = (await c.get(f"/titles/{tid}/pictures")).json()["options"]
    labels = [o["label"] for o in options]
    assert labels[:3] == ["Deezer", "Wikimedia Commons", "fanart.tv"]
    assert options[2]["url"] == THUMB
    assert {"Dummy", "Third"} <= set(labels[3:])
    assert BG not in [o["url"] for o in options]
