"""Downloadable marks: a title can actually be downloaded when a release of it is in its
type's default quality list's top (a video list's resolution, music's format), passes the
Download rules and has at least Fewest seeders (Usenet: as it is). Known from Trending's
feeds and from one title checked at a time; not known is no mark."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
from typing import Any

import httpx
import pytest

from fetchbox.modules.releases.decision import DecisionContext, Target
from fetchbox.modules.trending import ready as rd
from fetchbox.modules.trending.ready import album_keys, artist_keys, name_key, resolution
from fetchbox.providers.indexers import ReleaseCandidate
from tests.conftest import Running
from tests.fake_torznab import GB, Item
from tests.pipeline import Fakes, _indexer
from tests.test_trending import _mb

DUNE, SEVERANCE = "438631", "95396"


def _dates(fakes: Fakes, cinema: str | None, digital: str | None = None) -> None:
    """Dune's dates on TMDB (in cinemas, out digitally)."""
    rows = [{"type": t, "release_date": f"{d}T00:00:00.000Z"}
            for t, d in ((3, cinema), (4, digital)) if d]  # fmt: skip
    fakes.tmdb.movies[int(DUNE)]["release_dates"] = {"results": [
        {"iso_3166_1": "US", "release_dates": rows}]}  # fmt: skip


@pytest.fixture(autouse=True)
def _dune_is_out(fakes: Fakes) -> None:
    """(a movie's marked once it's out on digital or disc: Dune is, as it really is)"""
    _dates(fakes, "2021-09-15", "2021-10-22")


def _ago(hours: float) -> str:
    return format_datetime(datetime.now(UTC) - timedelta(hours=hours))


def test_names_resolutions_and_keys() -> None:
    assert name_key("Beyoncé") == name_key("beyonce") == "beyonce"
    assert name_key("  AC/DC ") == "ac dc"
    assert resolution("WEBDL-1080p") == "1080p" and resolution("Bluray-2160p") == "2160p"
    assert resolution("SDTV") == resolution("DVD") == "480p" and resolution("FLAC") is None
    assert album_keys("Kendrick Lamar", "GNX", "rg") == ["album:rg", "album:kendrick lamar|gnx"]
    assert artist_keys("Kendrick Lamar") == ["artist:kendrick lamar"]


async def test_movies_from_the_feeds(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    items = [
        Item("Dune.2021.2160p.WEB-DL.DDP5.1.H.265-FLUX", seeders=300, peers=500,
             published=_ago(3)),  # (not the list's resolution: 1080p)
        Item("Dune.2021.1080p.BluRay.x264-GRP", seeders=100, peers=150, published=_ago(30)),
        Item("Dune.2021.1080p.WEB-DL.x264-SMALL", seeders=4, peers=9, published=_ago(2)),
        Item("Amelie.2001.1080p.BluRay.x264-OLD", seeders=5, peers=6, published=_ago(2)),
    ]  # fmt: skip
    await _indexer(c, fakes, "one", items)
    await server.app.state.trending.sync()
    got = (await c.get("/trending/downloadable")).json()
    dune = got["movie"][DUNE]
    assert (dune["quality"], dune["seeders"]) == ("1080p", 100)  # (the most seeded)
    assert got["movie"].keys() == {DUNE}  # (Amélie: not matched to a title, not known)
    # Fewest seeders: none has enough
    assert (await c.patch("/system/config", json={"search": {"min_seeders": 101}})).status_code \
        == 200  # fmt: skip
    fakes.torznab["one"].items[0].peers = 501  # (read again: worked out again)
    await server.app.state.trending.sync()
    assert DUNE not in (await c.get("/trending/downloadable")).json()["movie"]


async def test_a_never_word_and_a_cam_dont_count(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    items = [
        Item("Dune.2021.1080p.HDCAM.x264-CAMMER", seeders=900, peers=990, published=_ago(1)),
        Item("Dune.2021.1080p.WEB-DL.x264-BADGRP", seeders=200, peers=210, published=_ago(1)),
    ]  # fmt: skip
    await _indexer(c, fakes, "one", items)
    rules = (await c.get("/system/config")).json()["config"]["rules"]
    r = await c.patch("/system/config", json={"rules": {**rules, "never": ["BADGRP"]}})
    assert r.status_code == 200, r.text
    await server.app.state.trending.sync()
    assert DUNE not in (await c.get("/trending/downloadable")).json()["movie"]


async def test_a_show_by_its_newest_episode(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    items = [
        Item("Severance.S02E04.1080p.ATVP.WEB-DL.DDP5.1.H.264-NTb", seeders=60, peers=90,
             category=5040, published=_ago(20)),
        Item("Severance.S02E05.720p.ATVP.WEB-DL.DDP5.1.H.264-NTb", seeders=40, peers=90,
             category=5040, published=_ago(1)),
    ]  # fmt: skip
    await _indexer(c, fakes, "one", items)
    trending = server.app.state.trending
    await trending.sync()
    # its newest (S02E05) only in 720p: not yet
    assert SEVERANCE not in (await c.get("/trending/downloadable")).json()["series"]
    fakes.torznab["one"].items.append(Item(
        "Severance.S02E05.1080p.ATVP.WEB-DL.DDP5.1.H.264-FLUX", seeders=30, peers=40,
        category=5040, published=_ago(1)))  # fmt: skip
    await trending.sync()
    sev = (await c.get("/trending/downloadable")).json()["series"][SEVERANCE]
    assert (sev["quality"], sev["episode"], sev["seeders"]) == ("1080p", "S02E05", 30)


async def test_music_an_album_and_an_artist_with_a_new_one(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    items = [
        Item("Kendrick Lamar - GNX (2024) [24Bit-44.1kHz] FLAC", seeders=80, peers=120,
             category=3040, published=_ago(2)),  # (24-bit: not Lossless's top, FLAC)
        Item("Kendrick_Lamar-GNX-WEB-2024-GRP", seeders=20, peers=25, category=3010,
             published=_ago(2)),  # (MP3)
    ]  # fmt: skip
    await _indexer(c, fakes, "one", items)
    music = server.app.state.music
    music.transport, music.interval = _mb(True), 0
    ready = server.app.state.ready
    ready.today = lambda: date(2025, 3, 1)  # (GNX, 2024: out lately)
    trending = server.app.state.trending
    await trending.sync()
    assert (await c.get("/trending/downloadable")).json()["music"] == {}
    fakes.torznab["one"].items.append(Item(
        "Kendrick Lamar - GNX (2024) FLAC", seeders=12, peers=15, category=3040,
        published=_ago(1)))  # fmt: skip
    await trending.sync()
    got = (await c.get("/trending/downloadable")).json()["music"]
    assert got["album:rg-gnx"]["quality"] == "FLAC" and got["album:rg-gnx"]["seeders"] == 12
    assert got["album:kendrick lamar|gnx"] == got["album:rg-gnx"]
    assert got["artist:mbid-kdot"]["album"] == "GNX" == got["artist:kendrick lamar"]["album"]
    # years later: the album still, the artist no more (no new album)
    ready.today = lambda: date(2027, 3, 1)
    fakes.torznab["one"].items[0].peers = 121
    await trending.sync()
    got = (await c.get("/trending/downloadable")).json()["music"]
    assert "album:rg-gnx" in got and "artist:mbid-kdot" not in got


async def test_checking_one_title(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    await _indexer(c, fakes, "one", [
        # (a size its runtime allows: the check knows it, unlike a feed's)
        Item("Dune.2021.1080p.BluRay.x264-GRP", size=12 * GB, seeders=70, peers=80,
             published=_ago(400)),
        Item("Dune.2021.1080p.WEB-DL.x264-TINY", size=GB // 2, seeders=500, peers=600),
    ])  # fmt: skip
    r = await c.get("/trending/downloadable/check", params={"kind": "movie", "tmdb_id": DUNE})
    assert r.status_code == 200 and (r.json()["quality"], r.json()["seeders"]) == ("1080p", 70)
    # known now (not in any feed lately)
    assert (await c.get("/trending/downloadable")).json()["movie"][DUNE]["seeders"] == 70
    # kept: not searched again
    n = len(fakes.torznab["one"].requests)
    await c.get("/trending/downloadable/check", params={"kind": "movie", "tmdb_id": DUNE})
    assert len(fakes.torznab["one"].requests) == n
    # an album, by its artist and name
    fakes.torznab["one"].items = [Item("Kendrick Lamar - GNX (2024) FLAC", seeders=9,
                                       category=3040)]  # fmt: skip
    gnx = {"kind": "music", "artist": "Kendrick Lamar", "album": "GNX"}
    r = await c.get("/trending/downloadable/check", params=gnx)
    assert r.json()["quality"] == "FLAC"
    assert "album:kendrick lamar|gnx" in (await c.get("/trending/downloadable")).json()["music"]
    bad = await c.get("/trending/downloadable/check", params={"kind": "music", "artist": "X"})
    assert bad.status_code == 422


async def test_checked_and_not_downloadable_overrides_the_feed(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    await _indexer(c, fakes, "one", [
        Item("Dune.2021.1080p.BluRay.x264-GRP", seeders=70, peers=80, published=_ago(2)),
    ])  # fmt: skip
    await server.app.state.trending.sync()
    assert DUNE in (await c.get("/trending/downloadable")).json()["movie"]
    fakes.torznab["one"].items = [Item("Dune.2021.1080p.BluRay.x264-GRP", size=12 * GB,
                                       seeders=0, peers=0)]  # fmt: skip
    r = await c.get("/trending/downloadable/check", params={"kind": "movie", "tmdb_id": DUNE})
    assert r.json() is None
    assert DUNE not in (await c.get("/trending/downloadable")).json()["movie"]


async def test_indexers_down_or_none(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    params = {"kind": "movie", "tmdb_id": DUNE}
    assert (await c.get("/trending/downloadable/check", params=params)).json() is None  # (none)
    assert (await c.get("/trending/downloadable")).json() == {"movie": {}, "series": {},
                                                               "music": {}}  # fmt: skip
    await _indexer(c, fakes, "one", [Item("Dune.2021.1080p.BluRay.x264-GRP", size=12 * GB,
                                          seeders=70)])  # fmt: skip
    fakes.torznab["one"].fail = 503
    ready = server.app.state.ready
    ready._checked.clear()
    assert (await c.get("/trending/downloadable/check", params=params)).json() is None
    # couldn't check: asked again in a few minutes (not kept for hours)
    hit = ready._checked[("movie", DUNE)]
    assert hit.failed and rd.CHECK_FAILED_KEEP < rd.CHECK_KEEP
    n = len(fakes.torznab["one"].requests)
    await c.get("/trending/downloadable/check", params=params)
    assert len(fakes.torznab["one"].requests) == n  # (meanwhile: not asked again)
    hit.at -= rd.CHECK_FAILED_KEEP
    await ready.check("movie", tmdb_id=int(DUNE))
    assert ready._checked[("movie", DUNE)].at > hit.at  # (then: asked again)


async def test_a_requester_sees_marks_but_doesnt_check(
    c: httpx.AsyncClient, server: Running
) -> None:
    from fetchbox.modules.auth.scopes import REQUESTER

    r = await c.post("/auth/keys", json={"name": "like a requester", "scopes": sorted(REQUESTER)})
    assert r.status_code == 201, r.text
    async with server.client(r.json()["key"]) as them:
        assert (await them.get("/trending/downloadable")).status_code == 200
        r = await them.get("/trending/downloadable/check",
                           params={"kind": "movie", "tmdb_id": DUNE})  # fmt: skip
        assert r.status_code == 403


def _ctx(**kw: Any) -> DecisionContext:
    from fetchbox.modules.profiles.defaults import PROFILES
    from fetchbox.modules.profiles.profile import ProfileSpec

    return DecisionContext(profile=ProfileSpec.model_validate(PROFILES[0]), **kw)


def test_usenet_counts_without_seeders_and_needs_its_client() -> None:
    nzb = ReleaseCandidate(title="Dune.2021.1080p.WEB-DL.x264-GRP", protocol="usenet", grabs=40)
    target = Target("movie", ("Dune",), year=2021)
    best = rd._best([nzb], target, _ctx(min_seeders=50))
    assert best is not None and rd._mark(best, datetime.now(UTC)).seeders is None
    assert rd._best([nzb], target, _ctx(protocols=frozenset({"torrent"}))) is None  # (no client)


def test_any_lists_top_resolution_and_a_season_pack() -> None:
    from fetchbox.modules.profiles.defaults import PROFILES
    from fetchbox.modules.profiles.profile import ProfileSpec

    any_list = ProfileSpec.model_validate(next(p for p in PROFILES if p["name"] == "Any"))
    ctx = DecisionContext(profile=any_list)
    assert rd.goal(ctx)[0] == "1080p"
    target = Target("movie", ("Dune",), year=2021)
    c720 = ReleaseCandidate(title="Dune.2021.720p.WEB-DL.x264-GRP", seeders=90)
    c1080 = ReleaseCandidate(title="Dune.2021.1080p.HDTV.x264-GRP", seeders=5)
    assert rd._best([c720], target, ctx) is None  # (taken by Any, but not what it's after)
    assert rd._best([c720, c1080], target, ctx).candidate is c1080  # type: ignore[union-attr]
    # a show: a pack of its newest episode's season counts, said as the season
    from fetchbox.modules.releases.decision import WantedEpisode

    show = Target("series", ("Severance",), episodes=(WantedEpisode(2, 5),))
    pack = ReleaseCandidate(title="Severance.S02.1080p.ATVP.WEB-DL.DDP5.1.H.264-NTb", seeders=9)
    best = rd._best([pack], show, _ctx())
    assert best is not None and rd._mark(best, datetime.now(UTC), episode="S02E05").episode == "S02"


async def test_new_checks_are_capped_a_minute(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, monkeypatch: Any
) -> None:
    monkeypatch.setattr(rd, "PER_MINUTE", 2)
    await _indexer(c, fakes, "one", [Item("Dune.2021.1080p.BluRay.x264-GRP", size=12 * GB,
                                          seeders=70)])  # fmt: skip
    ok = [await c.get("/trending/downloadable/check", params={"kind": "movie", "tmdb_id": n})
          for n in (DUNE, SEVERANCE)]  # fmt: skip
    assert [r.status_code for r in ok] == [200, 200]
    busy = await c.get("/trending/downloadable/check", params={"kind": "series", "tmdb_id": 1399})
    assert busy.status_code == 429
    # (one checked already is still answered: it's kept, not a new search)
    again = await c.get("/trending/downloadable/check", params={"kind": "movie", "tmdb_id": DUNE})
    assert again.status_code == 200 and again.json()["seeders"] == 70
    server.app.state.ready._started = [t - 61 for t in server.app.state.ready._started]
    later = await c.get("/trending/downloadable/check", params={"kind": "series", "tmdb_id": 1399})
    assert later.status_code == 200  # (a minute on)


# ---- checked fast: the first indexer with it answers; a slow one doesn't hold it up ---------


class _Source:
    """An indexer answering after ``after`` seconds (or failing)."""

    def __init__(self, name: str, found: list[ReleaseCandidate], after: float = 0.0,
                 fail: bool = False) -> None:  # fmt: skip
        self.id = self.name = name
        self.priority = 25
        self.found, self.after, self.fail = found, after, fail
        self.finished = False

    async def search(self, query: Any) -> list[ReleaseCandidate]:
        await asyncio.sleep(self.after)
        if self.fail:
            raise RuntimeError("down")
        self.finished = True
        return self.found


async def test_the_first_indexer_with_it_answers() -> None:
    from fetchbox.providers.indexers import SearchQuery

    target = Target("movie", ("Dune",), year=2021)
    good = ReleaseCandidate(title="Dune.2021.1080p.WEB-DL.x264-GRP", seeders=40, size=12 * GB)
    fast, slow = _Source("fast", [good]), _Source("slow", [], after=30)
    t0 = time.monotonic()
    best = await rd.first_good([slow, fast], SearchQuery("movie", ("Dune",)),
                               lambda found: rd._best(found, target, _ctx()))  # fmt: skip
    assert best is not None and best.candidate.title == good.title
    assert time.monotonic() - t0 < 5 and not slow.finished  # (not waited for: stopped)
    # nothing that counts: every indexer's answer waited for, each for a while at most
    slow, failing = _Source("slow", [], after=30), _Source("down", [], fail=True)
    t0 = time.monotonic()
    sources = [slow, _Source("empty", []), failing]
    none = await rd.first_good(sources, SearchQuery("movie", ("Dune",)),
                               lambda found: rd._best(found, target, _ctx()), wait=0.2)  # fmt: skip
    assert none is None and time.monotonic() - t0 < 5
    # none answered at all: said so (asked again in a few minutes, not kept for hours)
    with pytest.raises(RuntimeError):
        await rd.first_good([failing], SearchQuery("movie", ("Dune",)),
                            lambda found: rd._best(found, target, _ctx()))  # fmt: skip


async def test_prowlarrs_indexers_each_on_their_own() -> None:
    """A slow indexer behind Prowlarr doesn't hold up (or, timed out, throw away) a fast
    one's copy; and one that didn't answer leaves it unknown, not "not downloadable"."""
    from types import SimpleNamespace

    from fetchbox.providers.indexers import SearchQuery

    target = Target("movie", ("Dune",), year=2021)
    good = ReleaseCandidate(title="Dune.2021.1080p.WEB-DL.x264-GRP", seeders=40, size=12 * GB)
    slow, fast = _Source("slow", [], after=30), _Source("fast", [good])

    async def listing() -> list[Any]:
        return [SimpleNamespace(id=1, name="slow", provider=slow),
                SimpleNamespace(id=2, name="fast", provider=fast)]  # fmt: skip

    prowlarr = SimpleNamespace(id="p", name="Prowlarr", priority=25,
                               provider=SimpleNamespace(indexers=listing))  # fmt: skip
    archive = _Source("Internet Archive", [])
    sources = await rd.each_indexer([prowlarr, archive])
    assert [s.name for s in sources] == ["Prowlarr: slow", "Prowlarr: fast", "Internet Archive"]
    t0 = time.monotonic()
    best = await rd.first_good(sources, SearchQuery("movie", ("Dune",)),
                               lambda found: rd._best(found, target, _ctx()), wait=2)  # fmt: skip
    assert best is not None and best.candidate.title == good.title
    assert time.monotonic() - t0 < 2
    # nothing found, one didn't answer: its name said (the check: asked again soon)
    fast.found, missed = [], []
    none = await rd.first_good(sources, SearchQuery("movie", ("Dune",)),
                               lambda found: rd._best(found, target, _ctx()), wait=0.2,
                               missed=missed)  # fmt: skip
    assert none is None and missed == ["Prowlarr: slow"]


async def test_a_genres_page_is_checked_ahead_for_an_admin(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    from fetchbox.modules.auth.scopes import REQUESTER
    from fetchbox.modules.trending.explore import ExploreItem

    await _indexer(c, fakes, "one", [Item("Dune.2021.1080p.BluRay.x264-GRP", size=12 * GB,
                                          seeders=70)])  # fmt: skip

    async def genre(kind: str, genre: int | None, mood: str = "", page: int = 1) -> list[Any]:
        return [ExploreItem(kind="movie", tmdb_id=int(DUNE), name="Dune"),
                ExploreItem(kind="movie", tmdb_id=1, name="Mine", title_id="t-mine")]  # fmt: skip

    server.app.state.explore.genre = genre
    ready = server.app.state.ready
    # a requester's page: not checked (they don't search the indexers)
    r = await c.post("/auth/keys", json={"name": "like a requester", "scopes": sorted(REQUESTER)})
    async with server.client(r.json()["key"]) as them:
        assert (await them.get("/trending/explore/genre", params={"genre": 28})).status_code == 200
    assert not ready._checking and not ready._checked
    # an admin's: its titles checked ahead (not one in the library), not counted a minute
    assert (await c.get("/trending/explore/genre", params={"genre": 28})).status_code == 200
    assert set(ready._checking) == {("movie", DUNE)} and not ready._started
    await asyncio.gather(*ready._checking.values())
    # its poster's check: the answer found ahead, no new search
    n = len(fakes.torznab["one"].requests)
    r = await c.get("/trending/downloadable/check", params={"kind": "movie", "tmdb_id": DUNE})
    assert r.json()["seeders"] == 70 and len(fakes.torznab["one"].requests) == n
    # asked again: known, not checked again
    ready.warm("movie", [int(DUNE)])
    assert not ready._checking


async def test_a_movie_not_out_on_digital_or_disc_isnt_marked(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """In cinemas, a "1080p WEB-DL" about already: a fake or a recording, never marked
    (Start searching: once released, digital or disc). No digital or disc date known: not
    marked either (automatic search's estimate isn't a date). "In cinemas": by that date."""
    today = date.today()
    _dates(fakes, (today - timedelta(days=6)).isoformat(), (today + timedelta(days=60)).isoformat())
    ready = server.app.state.ready
    await _indexer(c, fakes, "one", [
        Item("Dune.2021.1080p.WEB-DL.x264-GRP", size=12 * GB, seeders=70, peers=80,
             published=_ago(2)),
    ])  # fmt: skip
    await server.app.state.trending.sync()
    assert DUNE not in (await c.get("/trending/downloadable")).json()["movie"]
    n = len(fakes.torznab["one"].requests)
    r = await c.get("/trending/downloadable/check", params={"kind": "movie", "tmdb_id": DUNE})
    assert r.status_code == 200 and r.json() is None
    assert len(fakes.torznab["one"].requests) == n  # (not out: the indexers aren't asked)

    async def again() -> dict[str, Any]:
        ready._checked.clear()
        ready._known = None
        ready.discovery._cache.clear()
        return (await c.get("/trending/downloadable")).json()["movie"]  # type: ignore[no-any-return]

    _dates(fakes, (today - timedelta(days=200)).isoformat())  # (no digital or disc date)
    assert DUNE not in await again()
    ago = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    _dates(fakes, ago(200), ago(1))
    assert DUNE in await again()  # (out digitally since yesterday)
    _dates(fakes, (today - timedelta(days=6)).isoformat())
    rules = (await c.get("/system/config")).json()["config"]["rules"]
    rules["movie"]["minimum_availability"] = "in_cinemas"
    assert (await c.patch("/system/config", json={"rules": rules})).status_code == 200
    assert DUNE in await again()  # (Start searching: in cinemas)


def test_out_by_real_dates_only() -> None:
    from fetchbox.modules.media.availability import is_out

    d = date(2026, 12, 22)
    out = {"cinema": date(2026, 12, 16), "digital": None, "physical": None}
    assert not is_out("released", d, **out)  # (no digital or disc date: not known)
    assert is_out("in_cinemas", d, **out) and is_out("announced", d, **out)
    assert not is_out("released", d, **{**out, "physical": date(2027, 2, 1)})
    both = {**out, "digital": date(2026, 12, 22), "physical": date(2027, 2, 1)}
    assert is_out("released", d, **both)  # (the first of them)
    assert not is_out("in_cinemas", d, cinema=None, digital=None, physical=None)
