"""Explore for music (ListenBrainz's most listened, Deezer's charts, genres and moods) and
plugins' kinds (their explore()): kept, the library marked, a tile's titles."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from fetchbox.modules.trending import shelves as sh
from fetchbox.modules.trending.shelves import Shelves
from fetchbox.providers.metadata.deezer import Deezer


def album(g: int, n: int) -> dict[str, Any]:
    return {"id": g * 100 + n, "title": f"Album {g}-{n} (Deluxe Edition)", "record_type": "album",
            "artist": {"id": g * 1000 + 500 + n, "name": f"Artist {g}-{n}"},
            "cover_big": f"https://dz/{g}-{n}/500.jpg",
            "cover_xl": f"https://dz/{g}-{n}/1000.jpg"}  # fmt: skip


class Fakes:
    def __init__(self) -> None:
        self.deezer: list[str] = []
        self.index: list[str | None] = []
        self.lb: list[str] = []
        self.lb_down = False

    def dz(self, r: httpx.Request) -> httpx.Response:
        self.deezer.append(r.url.path)
        self.index.append(r.url.params.get("index"))
        if r.url.path == "/genre":
            return httpx.Response(200, json={"data": [
                {"id": 0, "name": "All", "picture_xl": "https://dz/misc/all.jpg"},
                {"id": 132, "name": "Pop", "picture_xl": "https://dz/misc/pop.jpg"},
                {"id": 464, "name": "Metal",
                 "picture_xl": "https://dz/misc/metal.jpg"}]})  # fmt: skip
        parts = r.url.path.split("/")
        if parts[1] == "genre" and parts[3] == "radios":  # its radios: one, playing 3 artists
            g = int(parts[2])
            return httpx.Response(200, json={"data": [{"id": g * 10}]})
        if parts[1] == "radio":  # (radio g*10: genre g's) its artists: "Radio g-n"
            g = int(parts[2]) // 10
            return httpx.Response(200, json={"data": [
                {"artist": {"id": g * 1000 + 300 + n, "name": f"Radio {g}-{n}"}}
                for n in range(3)]})  # fmt: skip
        if parts[1] == "genre":  # its artists: 10 each
            g = int(parts[2])
            return httpx.Response(200, json={"data": [
                {"id": g * 1000 + n, "name": f"Fan {g}-{n}"} for n in range(10)]})  # fmt: skip
        if parts[1] == "artist":  # their albums: two in their genre, one classical
            a = int(parts[2])
            g = a // 1000
            # (a "Fan" ending in 9: mostly classical, its most liked album filed there)
            fans = [10, 11, 100 if a % 1000 < 500 and a % 10 == 9 else 1]
            rows = [{"id": a * 10 + n, "title": f"LP{n}", "genre_id": 98 if n == 2 else g,
                     "fans": fans[n], "cover_big": f"https://dz/{a}/{n}.jpg"}
                    for n in range(3)]  # fmt: skip
            return httpx.Response(200, json={"data": rows})
        g = int(parts[2])
        return httpx.Response(200, json={"data": [album(g, n) for n in range(6)]})

    def listenbrainz(self, r: httpx.Request) -> httpx.Response:
        self.lb.append(r.url.params["range"])
        if self.lb_down:
            return httpx.Response(503)
        rows = [{"release_group_mbid": f"rg-{n}", "release_group_name": f"LB {n}",
                 "artist_mbids": [f"ar-{n}"], "artist_name": f"LB Artist {n}",
                 "listen_count": 1000 - n} for n in range(6)]  # fmt: skip
        return httpx.Response(200, json={"payload": {"release_groups": rows}})


class Media:
    def __init__(self, titles: list[Any]) -> None:
        self.titles = titles

    async def all_titles(self) -> list[Any]:
        return self.titles


@pytest.fixture
def fakes() -> Fakes:
    f = Fakes()
    Deezer.default_transport = httpx.MockTransport(f.dz)
    return f


def shelves(fakes: Fakes, titles: list[Any] | None = None) -> Shelves:
    s = Shelves(Media(titles or []))  # type: ignore[arg-type]
    s.transport = httpx.MockTransport(fakes.listenbrainz)
    return s


def artist(tid: str, name: str, mbid: str | None = None) -> Any:
    return SimpleNamespace(id=tid, kind="music", mbid=mbid, name=name, meta=None)


async def test_music_rows_genres_and_moods(fakes: Fakes) -> None:
    s = shelves(fakes, [artist("a1", "LB Artist 1", "ar-1"), artist("a2", "artist 0-2")])
    out = await s.get("music")
    assert out.available and out.square and out.credit == "listenbrainz_deezer"
    assert [r.key for r in out.rows] == ["most_listened", "top_albums", "year_listened"]
    assert sorted(set(fakes.lb)) == ["week", "year"]
    week = out.rows[0].items
    assert week[0].album and week[0].album.mbid == "rg-0" and week[0].byline == "LB Artist 0"
    assert week[1].title_id == "a1" and week[1].artist and week[1].artist.in_library == "a1"
    chart = out.rows[1].items
    # Deezer's albums: no MusicBrainz id (found by name when picked), without "(Deluxe Edition)"
    assert chart[0].name == "Album 0-0" and chart[0].album and chart[0].album.mbid == ""
    assert chart[2].title_id == "a2"  # (their artist by name)
    assert out.hero and all(h.backdrop_url and "1000" in h.backdrop_url for h in out.hero)
    assert [(g.ref, g.name) for g in out.genres] == [("genre:132", "Pop"), ("genre:464", "Metal")]
    assert [m.mood for m in out.moods] == list(sh.MUSIC_MOODS)
    assert len({m.picture for m in out.moods}) == len(out.moods)  # (a picture each)
    # a mood: its genres' charts in turn, each album once
    chill = await s.tile("music", "mood:chill")
    assert [i.name for i in chill[:3]] == ["Album 129-0", "Album 169-0", "Album 466-0"]
    assert len(chill) == 18  # (the fake's charts: 6 albums each)
    n = len(fakes.deezer)
    assert len(await s.tile("music", "mood:chill")) == 18 and len(fakes.deezer) == n  # (kept)
    metal = await s.tile("music", "genre:464")
    assert len(metal) == 6 and metal[0].name == "Album 464-0"
    assert await s.tile("music", "mood:nope") == [] and await s.tile("music", "x") == []
    # past its charts' end: more albums of the artists in them (each genre's in turn), then
    # of popular artists; only albums filed under its genres (never a classical one here)
    more = await s.tile("music", "mood:chill", 2)
    assert [i.byline for i in more[:3]] == ["Artist 129-0", "Artist 129-0", "Artist 169-0"]
    assert [i.name for i in more[:2]] == ["LP1", "LP0"]  # (the most liked first)
    assert all(i.name != "LP2" for i in more)  # (never its classical one)
    assert {i.key for i in more}.isdisjoint({i.key for i in chill})
    page3 = await s.tile("music", "mood:chill", 3)
    assert page3 and {i.key for i in page3}.isdisjoint({i.key for i in more})
    # then the artists its genres' radios play (chosen for the genre), then popular ones
    # (Deezer's, the same for every genre): only ones mostly of it
    rest = [i for p in range(3, 12) for i in await s.tile("music", "mood:chill", p)]
    order = list(dict.fromkeys(i.byline.split(" ")[0] for i in rest))
    assert order.index("Radio") < order.index("Fan")
    fans = {i.byline for i in rest if i.byline.startswith("Fan")}
    assert fans and not any(b.endswith("-9") for b in fans)
    assert await s.tile("music", "mood:chill", 9) == []  # (no more artists: the end)


async def test_music_with_listenbrainz_down(fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fetchbox.providers.metadata.listenbrainz.RETRY_WAITS", ())
    fakes.lb_down = True
    out = await shelves(fakes).get("music")
    # (its rows left out; Deezer's still there)
    assert out.available and [r.key for r in out.rows] == ["top_albums"]


async def test_nothing_read_then_kept(fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fetchbox.providers.metadata.listenbrainz.RETRY_WAITS", ())
    fakes.lb_down = True
    Deezer.default_transport = httpx.MockTransport(lambda _r: httpx.Response(503))
    s = shelves(fakes)
    assert not (await s.get("music")).available
    n = len(fakes.lb)
    await s.get("music")
    assert len(fakes.lb) == n  # (not asked again straight away)
    monkeypatch.setattr(sh, "RETRY_EMPTY", -1.0)
    s._kept.clear()
    fakes.lb_down = False
    Deezer.default_transport = httpx.MockTransport(fakes.dz)
    assert (await s.get("music")).available
    monkeypatch.setattr(sh, "KEEP", {"music": 0.0})
    before = len(fakes.lb)
    assert (await s.get("music")).available  # (old: given at once, read again behind it)
    await asyncio.sleep(0.05)
    assert len(fakes.lb) > before
    await s.stop()


async def test_a_kind_without_explore_has_none(fakes: Fakes) -> None:
    s = shelves(fakes)
    assert not (await s.get("comics")).available  # (no plugins: none)
    assert await s.tile("comics", "genre:x") == []


async def test_music_genres_in_the_readers_language(fakes: Fakes) -> None:
    said: list[str | None] = []

    def dz(r: httpx.Request) -> httpx.Response:
        said.append(r.headers.get("accept-language"))
        if r.url.path == "/genre" and r.headers.get("accept-language") == "ru":
            return httpx.Response(200, json={"data": [{"id": 132, "name": "Поп"}]})
        return fakes.dz(r)

    Deezer.default_transport = httpx.MockTransport(dz)
    s = shelves(fakes)
    assert [g.name for g in (await s.get("music")).genres] == ["Pop", "Metal"]
    ru = await s.get("music", "ru")
    assert [g.name for g in ru.genres] == ["Поп", "Metal"]  # (one Deezer hasn't: English)
    n = len(said)
    await s.get("music", "ru")
    assert len(said) == n  # (kept)
