"""Artists' and albums' words and pictures: Wikipedia's summaries (by the Wikidata items
MusicBrainz links them to), the artist's photo (only from what MusicBrainz links them to:
their Deezer artist, else Wikimedia Commons'; never a photo found by name), never an
album's cover unless added for that album; and a picture chosen for any title (Change
picture)."""

from __future__ import annotations

import asyncio
import copy
import time
from typing import Any

import httpx
from sqlalchemy.orm.exc import StaleDataError

from fetchbox.providers.metadata.deezer import Deezer
from fetchbox.providers.metadata.musicbrainz import (
    MusicBrainzClient,
    commons_image,
    cover_url,
    wikidata_of,
)
from fetchbox.providers.metadata.wiki import Wiki
from tests.conftest import Running
from tests.test_musicbrainz import ARTIST, DUMMY, _load, fake_mb

THIRD = "163339ab-813b-3d29-bba8-e1d5acf63cab"
PHOTO = "https://cdn-images.dzcdn.net/images/artist/abc123/1000x1000-000000-80-0-0.jpg"
SMALL = "https://cdn-images.dzcdn.net/images/artist/abc123/250x250-000000-80-0-0.jpg"
NAMESAKE = "https://cdn-images.dzcdn.net/images/artist/zzz/1000x1000.jpg"
OLDER = "https://cdn-images.dzcdn.net/images/artist/old/1000x1000.jpg"


def _rel(kind: str, url: str) -> dict[str, Any]:
    return {"type": kind, "url": {"resource": url}}


SHARER = "00000000-0000-0000-0000-00000000000a"  # a namesake MusicBrainz links Deezer's 8 to too


def mb_with_links(
    seen: list[httpx.Request] | None = None, *, deezer: bool = True, commons: bool = True,
    shared: bool = False,
) -> httpx.MockTransport:  # fmt: skip
    """Recorded Portishead, with the links MusicBrainz has: the band's Wikidata item,
    Commons photo and Deezer artists (8, and an older page of theirs, 9), and Dummy's
    Wikidata item."""
    base = fake_mb()

    def handle(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        p = req.url.path.removeprefix("/ws/2")
        links = req.url.params.get("inc") in ("url-rels", "url-rels artist-rels")
        if links and p == f"/artist/{ARTIST}":
            d = copy.deepcopy(_load("artist"))
            d["relations"] = [  # type: ignore[index]
                _rel("wikidata", "https://www.wikidata.org/wiki/Q191352"),
                *([_rel("image", "https://commons.wikimedia.org/wiki/File:Portishead_live_2008.jpg")]
                  if commons else []),
                _rel("official homepage", "https://portishead.co.uk/"),
                *([_rel("free streaming", "https://www.deezer.com/artist/9"),
                   _rel("free streaming", "https://www.deezer.com/en/artist/8")] if deezer else []),
            ]  # fmt: skip
            return httpx.Response(200, json=d)
        if links and p == "/release-group" and req.url.params.get("artist"):
            d = copy.deepcopy(_load("rgs"))
            for g in d["release-groups"]:  # type: ignore[index]
                if g["id"] == DUMMY:
                    g["relations"] = [_rel("wikidata", "https://www.wikidata.org/wiki/Q1236517")]
            return httpx.Response(200, json=d)
        if p == "/url":  # which artists MusicBrainz links Deezer's pages to (8, 9: the band)
            pages = req.url.params.get_list("resource")
            linked = [u for u in pages if deezer and u.rsplit("/", 1)[-1] in ("8", "9")]
            if not linked and len(pages) == 1:
                return httpx.Response(404, json={"error": "Not Found"})

            def owners(u: str) -> list[dict[str, Any]]:
                ids = [ARTIST, SHARER] if shared and u.endswith("/8") else [ARTIST]
                return [{"artist": {"id": i}} for i in ids]

            urls = [{"resource": u, "relations": owners(u)} for u in linked]
            return httpx.Response(200, json=urls[0] if len(pages) == 1 and urls else
                                  {"urls": urls, "url-count": len(urls)})  # fmt: skip
        if links and p == f"/release-group/{DUMMY}":
            return httpx.Response(200, json={"id": DUMMY, "relations": [
                _rel("wikidata", "https://www.wikidata.org/wiki/Q1236517")]})  # fmt: skip
        return base.handle_request(req)

    return httpx.MockTransport(handle)


class FakeWiki:
    """Wikidata's items (their articles in English and Japanese) and Wikipedia's intros:
    Dummy's English article is asked for by its old name (a redirect)."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        q = req.url.params
        if req.url.host == "www.wikidata.org" and q.get("action") == "wbgetentities":
            items = {
                "Q191352": {"sitelinks": {"enwiki": {"title": "Portishead (band)"},
                                          "jawiki": {"title": "ポーティスヘッド"}},
                            "claims": {}},
                "Q1236517": {"sitelinks": {"enwiki": {"title": "Dummy (Portishead album)"}},
                             "claims": {}},
            }  # fmt: skip
            want = q["ids"].split("|")
            return httpx.Response(200, json={"entities": {
                i: items.get(i, {"id": i, "missing": ""}) for i in want}})  # fmt: skip
        if req.url.path == "/w/api.php" and q.get("action") == "query":
            titles = q["titles"].split("|")
            if req.url.host == "en.wikipedia.org":
                return httpx.Response(200, json={"query": {
                    "redirects": [{"from": "Dummy (Portishead album)", "to": "Dummy (album)"}],
                    "pages": [
                        {"title": "Portishead (band)",
                         "extract": "Portishead are an English band formed in 1991 in Bristol."},
                        {"title": "Dummy (album)",
                         "extract": "Dummy is the debut studio album by Portishead."},
                    ][: len(titles)],
                }})  # fmt: skip
            if req.url.host == "ja.wikipedia.org":
                page = {
                    "title": "ポーティスヘッド",
                    "extract": "ポーティスヘッドはイギリスのバンド。",
                }
                return httpx.Response(200, json={"query": {"pages": [page]}})
        return httpx.Response(404)


def fake_deezer(albums: list[str] | None = None) -> httpx.MockTransport:
    """Deezer knows the band (8: the most listened to; 9: an older page of theirs) and a
    namesake (7), found first by name, with the band's albums too: only MusicBrainz's link
    tells them apart."""
    rows = {
        7: {"id": 7, "name": "Portishead", "picture_xl": NAMESAKE, "nb_fan": 9_000_000},
        8: {"id": 8, "name": "Portishead", "picture_xl": PHOTO, "picture_medium": SMALL,
            "nb_fan": 900_000},
        9: {"id": 9, "name": "Portishead", "picture_xl": OLDER, "nb_fan": 12},
    }  # fmt: skip

    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/search/artist":
            return httpx.Response(200, json={"data": list(rows.values())})
        if req.url.path.endswith("/albums"):
            return httpx.Response(200, json={"data": [{"title": t} for t in albums or ["Dummy"]]})
        if req.url.path.startswith("/artist/"):
            got = rows.get(int(req.url.path.split("/")[2]))
            return httpx.Response(200, json=got or {"error": {"message": "no data"}})
        return httpx.Response(404)

    return httpx.MockTransport(handle)


# ---- the parts ---------------------------------------------------------------------------------


def test_links_musicbrainz_has() -> None:
    e = {"relations": [
        _rel("image", "https://commons.wikimedia.org/wiki/File:Blur_live_29.07.2013_in_Rome.jpg"),
        _rel("wikidata", "https://www.wikidata.org/wiki/Q485820"),
    ]}  # fmt: skip
    assert wikidata_of(e) == "Q485820"
    assert commons_image(e) == "Blur live 29.07.2013 in Rome.jpg"
    assert wikidata_of({}) is None and commons_image({"relations": []}) is None


async def test_albums_come_with_their_wikidata_items() -> None:
    seen: list[httpx.Request] = []
    mb = MusicBrainzClient(transport=mb_with_links(seen), interval=0)
    albums = {a.id: a for a in await mb.albums(ARTIST)}
    assert albums[DUMMY].wikidata == "Q1236517" and albums[THIRD].wikidata is None
    assert seen[0].url.params["inc"] == "url-rels"  # (in the same requests: none more)
    links = await mb.artist_links(ARTIST)
    assert (links.wikidata, links.commons) == ("Q191352", "Portishead live 2008.jpg")
    assert links.deezer == [9, 8]  # (deezer.com/en/artist/8 too)
    assert await mb.album_wikidata(DUMMY) == "Q1236517"


async def test_wikipedias_summaries_by_language() -> None:
    fake = FakeWiki()
    wiki = Wiki(transport=fake.transport)
    got = await wiki.about(["Q191352", "Q1236517", "Q404"], ["en", "ja", "ru"])
    band, dummy = got["Q191352"], got["Q1236517"]
    assert band.text["en"] == (
        "Portishead are an English band formed in 1991 in Bristol.",
        "https://en.wikipedia.org/wiki/Portishead_%28band%29",
    )
    assert band.text["ja"][0] == "ポーティスヘッドはイギリスのバンド。"
    assert "ru" not in band.text  # no article there: nothing (never another language's)
    # asked by its old name, found under the new one
    assert dummy.text["en"][0] == "Dummy is the debut studio album by Portishead."
    assert "Q404" not in got
    # one request for every item, one per language for every article
    assert sum(r.url.host == "www.wikidata.org" for r in fake.requests) == 1
    assert sum(r.url.host == "en.wikipedia.org" for r in fake.requests) == 1


async def test_a_deezer_photo_only_of_the_artist_musicbrainz_links() -> None:
    dz = Deezer(transport=fake_deezer())
    assert await dz.linked_photo([9, 8]) == PHOTO  # of the two linked, the most listened to
    assert await dz.linked_photo([9, 8], big=False) == SMALL
    assert await dz.linked_photo([9]) == OLDER
    assert await dz.linked_photo([]) is None  # none linked: none (never one by name)
    assert await dz.linked_photo([404]) is None  # (Deezer hasn't it now)


# ---- in the library -------------------------------------------------------------------------


async def _profile(c: httpx.AsyncClient) -> str:
    return next(
        p["id"] for p in (await c.get("/quality-profiles")).json() if p["name"] == "Lossless"
    )


def _fakes(
    server: Running, deezer: bool = True, commons: bool = True, shared: bool = False
) -> FakeWiki:
    music = server.app.state.music
    music._links.clear()
    music._photos.clear()
    music._linkings.clear()
    mb = mb_with_links(deezer=deezer, commons=commons, shared=shared)
    music.transport, music.interval = mb, 0
    music.deezer_transport = fake_deezer()
    wiki = FakeWiki()
    music.wiki_transport = wiki.transport
    return wiki


async def test_an_artist_gets_their_words_and_photo(c: httpx.AsyncClient, server: Running) -> None:
    music = server.app.state.music
    _fakes(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    assert r.status_code == 201, r.text
    artist = r.json()
    # never an album's cover: none yet, or its photo already (the job may have run)
    assert artist["poster_url"] in (None, PHOTO)
    await music.describe(artist["id"])  # (the background job, run now)
    t = (await c.get(f"/titles/{artist['id']}")).json()
    assert t["poster_url"] == PHOTO
    assert t["overview"] == "Portishead are an English band formed in 1991 in Bristol."
    assert t["about"]["ja"]["text"] == "ポーティスヘッドはイギリスのバンド。"
    assert t["about"]["en"]["url"] == "https://en.wikipedia.org/wiki/Portishead_%28band%29"
    albums = {a["name"]: a for a in (await c.get(f"/titles/{artist['id']}/albums")).json()}
    assert albums["Dummy"]["about"]["en"]["text"].startswith("Dummy is the debut")
    assert albums["Third"]["about"] == {}
    # the photos to choose from first, then the album covers
    pics = (await c.get(f"/titles/{artist['id']}/pictures")).json()
    assert pics["current"] == pics["automatic"] == PHOTO and not pics["chosen"]
    labels = [o["label"] for o in pics["options"]]
    assert labels[:2] == ["Deezer", "Wikimedia Commons"]
    assert pics["options"][1]["url"].startswith(
        "https://commons.wikimedia.org/wiki/Special:FilePath/Portishead_live_2008.jpg"
    )
    assert {"Dummy", "Third"} <= set(labels)


async def test_a_new_artists_photo_comes_first(c: httpx.AsyncClient, server: Running) -> None:
    """Added after their search found their photo: their page shows it at once. Fetched
    by the background job: saved before their albums' and Wikipedia's words, so a
    Wikipedia that doesn't answer leaves the photo there all the same."""
    music = server.app.state.music
    _fakes(server)
    await c.get("/music/find", params={"q": "portishead"})  # (found its photo)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    assert r.status_code == 201 and r.json()["poster_url"] == PHOTO
    tid = r.json()["id"]
    # not found before: the job's, though Wikipedia is down
    _fakes(server)
    await music._save_meta(tid, poster_url=None)
    music.wiki_transport = httpx.MockTransport(lambda req: httpx.Response(503))
    await music.describe(tid)
    t = (await c.get(f"/titles/{tid}")).json()
    assert t["poster_url"] == PHOTO


async def test_no_deezer_photo_the_commons_one(c: httpx.AsyncClient, server: Running) -> None:
    _fakes(server, deezer=False)  # (MusicBrainz links no Deezer artist)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    await server.app.state.music.describe(r.json()["id"])
    t = (await c.get(f"/titles/{r.json()['id']}")).json()
    assert "Special:FilePath/Portishead_live_2008.jpg" in t["poster_url"]


async def test_added_for_an_album_still_the_artists_photo(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Added for one album: the artist's page shows the artist; the album's cover is in its
    list of albums."""
    _fakes(server)
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "search": False})  # fmt: skip
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    await server.app.state.music.describe(tid)
    t = (await c.get(f"/titles/{tid}")).json()
    assert t["poster_url"] == PHOTO
    assert t["overview"].startswith("Portishead are")
    [dummy] = [a for a in (await c.get(f"/titles/{tid}/albums")).json() if a["mbid"] == DUMMY]
    assert dummy["cover_url"].startswith(f"https://coverartarchive.org/release-group/{DUMMY}/")


async def test_artists_from_before_photos(c: httpx.AsyncClient, server: Running) -> None:
    """Added before 0.14.0, with an album's cover as the artist's picture (the newest
    studio album's, or the one it was added for): the artist's photo instead."""
    from fetchbox.modules.media.models import Title

    music = server.app.state.music
    _fakes(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    tid = r.json()["id"]

    async def was(poster: str) -> str:
        for _ in range(5):  # (the describe job started by adding it may save it meanwhile)
            try:
                async with music.db.sessionmaker() as s:
                    row = await s.get(Title, tid)
                    assert row is not None
                    meta = dict(row.meta or {})
                    for k in ("picture_from", "described_at", "photos", "about"):
                        meta.pop(k, None)
                    row.meta = {**meta, "poster_url": poster}
                    await s.commit()
                break
            except StaleDataError:
                continue
        await music.describe(tid)
        return str((await c.get(f"/titles/{tid}")).json()["poster_url"])

    assert await was(cover_url(THIRD, 500)) == PHOTO  # the newest studio album: the old default
    assert await was(cover_url(DUMMY, 500)) == PHOTO  # added for Dummy: the artist all the same


async def test_the_add_dialogs_words(c: httpx.AsyncClient, server: Running) -> None:
    _fakes(server)
    r = await c.get("/music/about", params={"artist": ARTIST, "album": DUMMY})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["artist"]["en"]["text"].startswith("Portishead are")
    assert got["album"]["en"]["text"].startswith("Dummy is the debut")
    assert got["photo"] == PHOTO  # (their linked Deezer artist's, as in the library)


async def test_a_lists_photos_only_by_musicbrainz_links(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Search's artists: each one's photo from what MusicBrainz links to them (the Deezer
    artist, else Commons), never the namesake Deezer finds first by name (U2's once was
    another U2's); none when there's no link."""
    music = server.app.state.music
    _fakes(server)
    got = (await c.get("/music/artist-photo", params={"artist": ARTIST})).json()
    assert got == {"photo": SMALL}
    big = await c.get("/music/artist-photo", params={"artist": ARTIST, "big": True})
    assert big.json()["photo"] == PHOTO
    for deezer, commons, want in ((False, True, "Portishead_live_2008.jpg"), (False, False, None)):
        music._links.clear()
        music._photos.clear()
        _fakes(server, deezer=deezer, commons=commons)
        got = (await c.get("/music/artist-photo", params={"artist": ARTIST})).json()
        assert (want in got["photo"]) if want else got["photo"] is None
    assert NAMESAKE not in str(got)
    r = await c.get("/music/artist-photo", params={"artist": "x"})
    assert r.status_code == 422


async def test_a_searchs_photos_at_once(c: httpx.AsyncClient, server: Running) -> None:
    """A search's artists' photos in one go: Deezer's artists for the words, given to the
    MusicBrainz artist MusicBrainz links each to; the namesake Deezer finds first (more
    fans, same name) never; the ones not found here left for /music/artist-photo."""
    music = server.app.state.music
    _fakes(server)
    other = "00000000-0000-0000-0000-000000000009"
    seen: list[httpx.Request] = []
    base = music.transport

    def counted(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return base.handle_request(req)

    music.transport = httpx.MockTransport(counted)
    r = await c.get(
        "/music/artist-photos", params={"q": "portishead", "artists": f"{ARTIST},{other}"}
    )
    assert r.status_code == 200 and r.json() == {"photos": {ARTIST: SMALL}}
    # one MusicBrainz request for them all, every Deezer artist found asked about
    assert [q.url.path for q in seen] == ["/ws/2/url"]
    assert len(seen[0].url.params.get_list("resource")) == 3
    big = await c.get("/music/artist-photos",
                      params={"q": "portishead", "artists": ARTIST, "big": True})  # fmt: skip
    assert big.json()["photos"] == {ARTIST: PHOTO}
    # kept: asked again, nothing more asked of MusicBrainz
    n = len(seen)
    await c.get("/music/artist-photos", params={"q": "portishead", "artists": ARTIST})
    assert len(seen) == n
    # MusicBrainz links none of Deezer's (the namesake only, say): none, never a guess
    music._photos.clear()
    _fakes(server, deezer=False)
    r = await c.get("/music/artist-photos", params={"q": "portishead", "artists": ARTIST})
    assert r.json() == {"photos": {}}
    # MusicBrainz or Deezer down: none (each then asked for alone)
    music._linkings.clear()
    music.transport = httpx.MockTransport(lambda req: httpx.Response(503))
    r = await c.get("/music/artist-photos", params={"q": "portishead", "artists": ARTIST})
    assert r.status_code == 200 and r.json() == {"photos": {}}
    _fakes(server)
    music.deezer_transport = httpx.MockTransport(lambda req: httpx.Response(500))
    r = await c.get("/music/artist-photos", params={"q": "portishead", "artists": ARTIST})
    assert r.json() == {"photos": {}}
    for bad in ("x", ",".join([ARTIST] * 26)):
        r = await c.get("/music/artist-photos", params={"q": "p", "artists": bad})
        assert r.status_code == 422


async def test_a_search_brings_its_artists_photos(c: httpx.AsyncClient, server: Running) -> None:
    """Music's search answers with its artists' photos (looked for while MusicBrainz
    searches, not asked for after): only the Deezer artist MusicBrainz links to each,
    never the namesake Deezer finds first; MusicBrainz unable to say: none, and said so,
    so the list asks for them itself."""
    music = server.app.state.music
    _fakes(server)
    got = (await c.get("/music/find", params={"q": "portishead"})).json()
    assert [(a["mbid"], a["picture"]) for a in got["artists"]] == [(ARTIST, SMALL)]
    assert got["photos"] is True and NAMESAKE not in str(got)
    # kept for the dialog and lists after
    kept = await c.get("/music/artist-photos", params={"q": "x", "artists": ARTIST})
    assert kept.json() == {"photos": {ARTIST: SMALL}}
    # the dialog it opens: the large one at once, nothing asked of MusicBrainz
    music.transport = httpx.MockTransport(lambda req: httpx.Response(503))
    big = await c.get("/music/artist-photo", params={"artist": ARTIST, "big": True})
    assert big.json() == {"photo": PHOTO}
    # linked to none: no photo, and nothing left to ask
    _fakes(server, deezer=False)
    got = (await c.get("/music/find", params={"q": "portishead"})).json()
    assert got["artists"][0]["picture"] is None and got["photos"] is True
    # MusicBrainz can't say whose Deezer pages they are: none, never a guess
    _fakes(server)
    base = music.transport

    def no_url(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/ws/2/url":
            return httpx.Response(503, headers={"Retry-After": "0"})
        return base.handle_request(req)

    music.transport = httpx.MockTransport(no_url)
    got = (await c.get("/music/find", params={"q": "portishead"})).json()
    assert got["artists"][0]["mbid"] == ARTIST and got["artists"][0]["picture"] is None
    assert got["photos"] is False


async def test_photos_slower_than_the_search_follow_it(
    c: httpx.AsyncClient, server: Running
) -> None:
    """The search's answer doesn't wait long for its photos: later than that, it comes
    without them (said so), and the list's request for them waits for the same lookup,
    not another (MusicBrainz asked once)."""
    from fetchbox.modules.media import music as music_module

    music = server.app.state.music
    _fakes(server)
    base = music.transport
    urls: list[httpx.Request] = []

    async def slow_url(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/ws/2/url":
            urls.append(req)
            await asyncio.sleep(music_module.PHOTOS_GRACE + 2.0)
        return base.handle_request(req)

    music.transport = httpx.MockTransport(slow_url)
    t = time.monotonic()
    got = (await c.get("/music/find", params={"q": "portishead"})).json()
    assert time.monotonic() - t < music_module.PHOTOS_GRACE + 1.5  # (not the lookup's 2.5 s)
    assert got["photos"] is False and got["artists"][0]["picture"] is None
    r = await c.get("/music/artist-photos", params={"q": "Portishead ", "artists": ARTIST})
    assert r.json() == {"photos": {ARTIST: SMALL}}
    assert len(urls) == 1


async def test_someone_who_asks_sees_the_photos_too(c: httpx.AsyncClient, server: Running) -> None:
    """Discover's Music (someone who asks for things): the same photos, by its own routes;
    Add's stay an admin's."""
    from tests.test_requests import requester

    async def plex() -> tuple[str, str]:  # (requests need a media server)
        return ("plex", "Plex")

    server.app.state.integrations.media_server = plex
    _fakes(server)
    async with requester(server, c) as (ui, _):
        r = await ui.get("/requests/artist-photos", params={"q": "portishead", "artists": ARTIST})
        assert r.status_code == 200 and r.json() == {"photos": {ARTIST: SMALL}}
        r = await ui.get("/requests/artist-photo", params={"artist": ARTIST, "big": True})
        assert r.status_code == 200 and r.json() == {"photo": PHOTO}
        assert (await ui.get("/music/artist-photo", params={"artist": ARTIST})).status_code == 403


async def test_a_deezer_page_two_artists_share_is_neither_ones(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Deezer sometimes has one page for two artists of a name (both Nirvanas), whose photo
    is only one of them: MusicBrainz links it to both, so it's used for neither: the next
    linked page, or the Commons picture, or their initial."""
    music = server.app.state.music
    _fakes(server, shared=True)
    # the search: the shared page (8) gives no one a photo; 9 is the band's alone
    ask = {"q": "portishead", "artists": f"{ARTIST},{SHARER}", "big": True}
    r = await c.get("/music/artist-photos", params=ask)
    assert r.json() == {"photos": {ARTIST: OLDER}}
    # the dialog and the library: their own page only (9's), never the shared one's
    assert await music.photo(ARTIST) == OLDER
    got = (await c.get("/music/about", params={"artist": ARTIST})).json()
    assert got["photo"] == OLDER and got["artist"]["en"]["text"].startswith("Portishead are")


async def test_no_way_to_tell_whose_deezer_page_it_is_none_of_it(
    c: httpx.AsyncClient, server: Running
) -> None:
    """MusicBrainz can't say whose Deezer pages they are right now (busy): Deezer's photo
    isn't taken on trust; the Commons one, and the words, still come."""
    music = server.app.state.music
    _fakes(server)
    base = music.transport

    def no_url(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/ws/2/url":
            return httpx.Response(503, headers={"Retry-After": "0"})
        return base.handle_request(req)

    music.transport = httpx.MockTransport(no_url)
    got = (await c.get("/music/about", params={"artist": ARTIST})).json()
    assert "Portishead_live_2008.jpg" in got["photo"]
    assert got["artist"]["en"]["text"].startswith("Portishead are")


async def test_musicbrainz_says_whose_deezer_pages_they_are() -> None:
    mb = MusicBrainzClient(transport=mb_with_links(), interval=0)
    assert await mb.deezer_owners([7, 8, 9]) == {8: [ARTIST], 9: [ARTIST]}
    assert await mb.deezer_owners([8]) == {8: [ARTIST]}  # (one alone: answered as itself)
    assert await mb.deezer_owners([7]) == {}  # (none known: a 404)
    assert await mb.deezer_owners([]) == {}


async def test_photos_found_the_old_way_are_found_again(
    c: httpx.AsyncClient, server: Running
) -> None:
    """An artist whose photo was found before 0.21.39 (a Deezer artist of the name with one
    of their albums: possibly a namesake's) is described again, not after 30 days."""
    from fetchbox.modules.media.models import Title

    music = server.app.state.music
    _fakes(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    tid = r.json()["id"]
    await music.describe(tid)
    assert (await music.describe_stale())["artists"] == 0  # (just described: not again)
    for _ in range(5):
        try:
            async with music.db.sessionmaker() as s:
                row = await s.get(Title, tid)
                assert row is not None
                meta = dict(row.meta or {})
                meta.pop("photos_by")
                row.meta = {**meta, "poster_url": NAMESAKE, "photos": {"deezer": NAMESAKE}}
                await s.commit()
            break
        except StaleDataError:
            continue
    assert (await music.describe_stale())["artists"] == 1
    assert (await c.get(f"/titles/{tid}")).json()["poster_url"] == PHOTO


# ---- Change picture (every title) -----------------------------------------------------------


async def test_a_chosen_picture_stays_until_undone(c: httpx.AsyncClient, server: Running) -> None:
    music = server.app.state.music
    _fakes(server)
    r = await c.post("/music/artists", json={"mbid": ARTIST, "profile_id": await _profile(c)})
    tid = r.json()["id"]
    await music.describe(tid)
    mine = "https://example.com/portishead.jpg"
    r = await c.put(f"/titles/{tid}/picture", json={"url": mine})
    assert r.status_code == 200 and r.json()["poster_url"] == mine
    await music.describe(tid)  # its details again: the choice stays
    assert (await c.get(f"/titles/{tid}")).json()["poster_url"] == mine
    pics = (await c.get(f"/titles/{tid}/pictures")).json()
    assert pics["chosen"] and pics["current"] == mine and pics["automatic"] == PHOTO
    # not a web address: refused
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "portishead.jpg"):
        r = await c.put(f"/titles/{tid}/picture", json={"url": bad})
        assert r.status_code == 422, bad
    r = await c.put(f"/titles/{tid}/picture", json={"url": None})  # automatic again
    assert r.status_code == 200 and r.json()["poster_url"] == PHOTO


async def test_a_movies_chosen_picture_survives_a_refresh(
    c: httpx.AsyncClient, server: Running
) -> None:
    from fetchbox.modules.media.service import _keep_poster

    old = {"poster_url": "https://image.tmdb.org/t/p/w500/a.jpg",
           "poster_choice": "https://image.tmdb.org/t/p/w500/b.jpg"}  # fmt: skip
    new = _keep_poster(old, {"poster_url": "https://image.tmdb.org/t/p/w500/c.jpg"})
    assert new == {"poster_url": "https://image.tmdb.org/t/p/w500/c.jpg",
                   "poster_choice": "https://image.tmdb.org/t/p/w500/b.jpg"}  # fmt: skip
    assert _keep_poster({}, {"poster_url": None}) == {"poster_url": None}


async def test_reading_only_needs_read(c: httpx.AsyncClient, server: Running) -> None:
    r = await c.put("/titles/01ARZ3NDEKTSV4RRFFQ69G5FAV/picture", json={"url": None})
    assert r.status_code == 404
    r = await c.get("/titles/01ARZ3NDEKTSV4RRFFQ69G5FAV/pictures")
    assert r.status_code == 404
