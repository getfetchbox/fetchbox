"""Explore's rows for you: "Because you watched" (the media servers' history: a friend's own
account, an admin's anyone's; made up with the titles added last) and "Complete it" (what's
missing from the film series and shows in the library, looked up in the background). And
the media servers' history itself: Plex's and Jellyfin's."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx

from fetchbox.modules.trending import personal as pe
from fetchbox.modules.trending.explore import Explore
from fetchbox.modules.trending.personal import Personal, Who
from fetchbox.providers.media_servers import Watched
from fetchbox.providers.media_servers.jellyfin import JellyfinProvider, JellyfinSettings
from fetchbox.providers.media_servers.plex import PlexProvider, PlexSettings
from fetchbox.providers.metadata import TitleSummary
from fetchbox.providers.metadata.open import OpenProvider
from fetchbox.providers.metadata.tmdb import TmdbProvider, TmdbSettings

TODAY = date(2026, 12, 12)


def summary(n: int, kind: str = "movie", released: date | None = TODAY, poster: bool = True) -> Any:
    pic = f"https://img/{n}.jpg" if poster else None
    return TitleSummary(kind=kind, tmdb_id=n, name=f"T{n}", year=2026,
                        released=released, poster_url=pic)  # fmt: skip


class FakeTmdb(TmdbProvider):
    """Every list: six titles; a title's recommendations: ten from its id up (10 -> 1000..)."""

    def __init__(self) -> None:
        super().__init__(TmdbSettings(api_key="k"))
        self.calls: list[str] = []

    async def browse(self, kind: Any, path: str, **params: Any) -> Any:
        self.calls.append(path)
        if "recommendations" in path:
            seed = int(path.split("/")[2])
            return [(summary(seed * 100 + n), None, []) for n in range(10)]
        return [(summary(900 + n), f"https://wide/{n}.jpg", [18]) for n in range(6)]

    async def watch_providers(self, kind: Any, region: str) -> list[dict[str, Any]]:
        return []

    async def genres(self, kind: Any) -> dict[int, str]:
        return {}


class Media:
    def __init__(self, titles: list[Any]) -> None:
        self.titles = titles

    async def all_titles(self) -> list[Any]:
        return self.titles


def title(tid: str, tmdb: int, days: int = 0, kind: str = "movie", imdb: str | None = None) -> Any:
    when = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=days)
    return SimpleNamespace(id=tid, kind=kind, tmdb_id=tmdb, imdb_id=imdb, tvdb_id=None,
                           name=f"Mine {tmdb}", added_at=when)  # fmt: skip


class Servers:
    def __init__(self, watched: list[Watched]) -> None:
        self.watched = watched
        self.asked: list[dict[str, Any]] = []

    async def recently_watched(self, kind: str, **who: Any) -> list[Watched]:
        self.asked.append(who)
        return self.watched


class Related:
    def __init__(self, series: dict[int, list[Any]]) -> None:
        self.series = series
        self.asked: list[int] = []

    async def series_of(self, kind: str, tmdb_id: int) -> tuple[str, list[Any]]:
        self.asked.append(tmdb_id)
        if tmdb_id == 666:
            raise RuntimeError("Wikidata down")
        return "", self.series.get(tmdb_id, [])


def explore(
    titles: list[Any], servers: Servers | None = None, related: Related | None = None,
    provider: Any = None,
) -> Explore:  # fmt: skip
    config = SimpleNamespace(
        current=SimpleNamespace(tmdb=SimpleNamespace(language="en-US", region=None))
    )
    p = provider or FakeTmdb()
    discovery = SimpleNamespace(provider=lambda: p, config=config)
    e = Explore(discovery, Media(titles))  # type: ignore[arg-type]
    e.today = lambda: TODAY
    e.personal = Personal(discovery, e.media, related, servers)  # type: ignore[arg-type]
    e.personal.today = lambda: TODAY
    return e


def watched(name: str, *guids: str, days: int = 0) -> Watched:
    return Watched(guids=list(guids), name=name,
                   when=datetime(2026, 12, 10, tzinfo=UTC) - timedelta(days=days))  # fmt: skip


def mine(out: Any) -> list[tuple[str, str, bool]]:
    return [(r.key, r.because, r.watched) for r in out.rows if r.key in ("because", "complete")]


ANYONE = {"media_kind": None, "user_id": None, "user_name": None, "limit": 25, "resume": True}


async def test_because_you_watched_then_the_titles_added_last() -> None:
    servers = Servers([
        watched("Server's name", "imdb://tt7", days=0),  # (the library's, by its IMDb id)
        watched("Not Mine", "tmdb://20", days=1),  # (not in the library: the server's name)
        watched("Again", "tmdb://7", days=2),  # (once only)
    ])  # fmt: skip
    e = explore([title("a", 7, imdb="tt7"), title("b", 30, days=9), title("c", 31)], servers)
    out = await e.get("movie", Who(everyone=True))
    assert [r.key for r in out.rows][:4] == ["trending", "because", "because", "because"]
    got = mine(out)
    assert sorted(got[:2]) == [("because", "Mine 7", True), ("because", "Not Mine", True)]
    assert got[2] == ("because", "Mine 30", False)
    first = next(r for r in out.rows if r.because == "Mine 7").items
    assert [i.tmdb_id for i in first][:2] == [700, 701] and all(i.title_id is None for i in first)
    # an admin: anyone's watching on any of the servers (and their Continue Watching)
    assert servers.asked == [ANYONE]


async def test_three_picked_at_random_the_same_all_day() -> None:
    servers = Servers([watched(f"W{n}", f"tmdb://{n}", days=n) for n in range(1, 21)])
    e = explore([], servers)
    assert e.personal is not None
    picks = []
    for day in range(6):
        e.personal.today = lambda day=day: TODAY + timedelta(days=day)
        first = [r.because for r in (await e.get("movie", Who(everyone=True))).rows
                 if r.key == "because"]  # fmt: skip
        again = [r.because for r in (await e.get("movie", Who(everyone=True))).rows
                 if r.key == "because"]  # fmt: skip
        assert first == again and len(set(first)) == 3  # (all day: the same three)
        picks.append(first)
    assert len({tuple(p) for p in picks}) > 1  # (another day: others)
    assert any(p != ["W1", "W2", "W3"] for p in picks)  # (not only the latest)


async def test_a_friend_sees_only_their_own_watching() -> None:
    servers = Servers([watched("Theirs", "tmdb://20")])
    e = explore([title("a", 7)], servers)
    out = await e.get("movie", Who(media_kind="plex", user_id="9", user_name="sam"))
    assert mine(out)[0] == ("because", "Theirs", True)
    assert servers.asked == [{"media_kind": "plex", "user_id": "9", "user_name": "sam",
                              "limit": 25, "resume": True}]  # fmt: skip
    # no account linked: none of anyone's (only the titles added last)
    servers.asked.clear()
    out = await e.get("movie", Who())
    assert servers.asked == [] and mine(out) == [("because", "Mine 7", False)]


async def test_rows_dont_repeat_titles_and_a_short_one_is_left_out() -> None:
    tmdb = FakeTmdb()
    e = explore([title("a", 1), title("b", 2, days=1)], provider=tmdb)

    async def same(kind: Any, path: str, **params: Any) -> Any:  # (every list the same)
        return [(summary(50 + n), None, []) for n in range(6)]

    tmdb.browse = same  # type: ignore[method-assign]
    out = await e.get("movie", Who(everyone=True))
    assert mine(out) == [("because", "Mine 2", False)]  # (the second: all shown above)


async def test_a_slow_media_server_isnt_waited_on(monkeypatch: Any) -> None:
    monkeypatch.setattr(pe, "WAIT", 0.05)
    servers = Servers([watched("Slow", "tmdb://20")])
    gate = asyncio.Event()
    real = servers.recently_watched

    async def slow(kind: str, **who: Any) -> list[Watched]:
        await gate.wait()
        return await real(kind, **who)

    servers.recently_watched = slow  # type: ignore[method-assign]
    e = explore([title("a", 7)], servers)
    out = await e.get("movie", Who(everyone=True))
    assert mine(out) == [("because", "Mine 7", False)]  # (this time: the titles added)
    gate.set()
    await asyncio.sleep(0.01)
    out = await e.get("movie", Who(everyone=True))
    assert mine(out)[0] == ("because", "Slow", True)  # (kept: shown next time)
    assert e.personal is not None
    await e.personal.stop()


async def test_without_a_tmdb_key_no_because_rows() -> None:
    e = explore([title("a", 7)], Servers([watched("W", "tmdb://20")]), provider=OpenProvider())
    assert e.personal is not None
    assert await e.personal.rows("movie", Who(everyone=True)) == []


async def test_complete_it_the_films_missing_from_your_series() -> None:
    later = date(2027, 5, 1)
    related = Related({
        # a series you have two of: first; one not out yet left out (one without a poster: in)
        1: [summary(1), summary(2), summary(3), summary(4, released=later),
            summary(5, poster=False), summary(6), summary(7)],
        2: [summary(1), summary(2), summary(3), summary(6), summary(7)],  # (the same series)
        10: [summary(10), summary(11), summary(12)],  # (one of: after)
        20: [],  # (in none)
    })  # fmt: skip
    titles = [title("a", 1), title("b", 2), title("c", 10, days=5), title("d", 20), title("e", 666)]
    e = explore(titles, related=related)
    out = await e.get("movie", Who())
    assert "complete" not in [r.key for r in out.rows]  # (looked up in the background)
    await asyncio.sleep(0.05)
    out = await e.get("movie", Who())
    row = next(r for r in out.rows if r.key == "complete")
    assert [i.tmdb_id for i in row.items] == [3, 5, 6, 7, 11, 12]
    assert out.rows[[r.key for r in out.rows].index("complete") - 1].key == "because"
    # kept: not looked up again; until the library changes (one of them added)
    n = len(related.asked)
    await e.get("movie", Who())
    assert len(related.asked) == n
    titles.append(title("f", 3))
    out = await e.get("movie", Who())
    row = next(r for r in out.rows if r.key == "complete")
    assert 3 not in [i.tmdb_id for i in row.items]  # (at once: not what you have)
    await asyncio.sleep(0.05)
    assert len(related.asked) > n  # (and looked for again)


async def test_whats_on_the_media_server_isnt_missing_or_recommended() -> None:
    related = Related({1: [summary(n) for n in range(1, 10)]})
    servers = Servers([])
    plex = {"tmdb://3", "tmdb://4", "tmdb://101", "imdb://tt9"}
    servers.have = lambda kind: _have(plex)  # type: ignore[attr-defined]
    e = explore([title("a", 1)], servers=servers, related=related)
    await e.get("movie", Who())
    await asyncio.sleep(0.05)
    out = await e.get("movie", Who())
    row = next(r for r in out.rows if r.key == "complete")
    assert [i.tmdb_id for i in row.items] == [2, 5, 6, 7, 8, 9]  # (3 and 4: in Plex)
    because = next(r for r in out.rows if r.key == "because")
    assert 101 not in [i.tmdb_id for i in because.items]


async def _have(ids: set[str]) -> tuple[str, set[str]]:
    return "Plex", ids


async def test_complete_it_without_a_tmdb_key_too() -> None:
    related = Related({5001: [summary(n, kind="series") for n in (5002, 5003, 5004, 5005)]})
    e = explore([title("s", 5001, kind="series")], related=related, provider=OpenProvider())
    assert e.personal is not None
    await e.personal.warm("series")
    await asyncio.sleep(0.05)
    rows = await e.personal.rows("series", Who())
    assert [(r.key, [i.tmdb_id for i in r.items]) for r in rows] == [
        ("complete", [5002, 5003, 5004, 5005])
    ]


# ---- the media servers' history ---------------------------------------------------------------


async def test_plex_recently_watched() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/status/sessions/history/all":
            assert req.url.params.get("accountID") in (None, "7")
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [
                {"type": "episode", "ratingKey": "e1", "grandparentRatingKey": "s1",
                 "grandparentTitle": "Severance", "viewedAt": 1765400000},
                {"type": "movie", "ratingKey": "m1", "title": "Dune", "viewedAt": 1765300000},
                {"type": "episode", "ratingKey": "e2", "grandparentRatingKey": "s1",
                 "grandparentTitle": "Severance", "viewedAt": 1765200000},
                {"type": "movie", "ratingKey": "gone", "title": "Gone", "viewedAt": 1765100000},
            ]}})  # fmt: skip
        if req.url.path == "/accounts":
            return httpx.Response(200, json={"MediaContainer": {"Account": [
                {"id": 7, "name": "Sam"}]}})  # fmt: skip
        guids = {"/library/metadata/s1": ["tmdb://95396", "imdb://tt11280740"],
                 "/library/metadata/m1": ["tmdb://438631"]}  # fmt: skip
        if req.url.path in guids:
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [
                {"title": "x", "Guid": [{"id": g} for g in guids[req.url.path]]}]}})  # fmt: skip
        return httpx.Response(404)

    p = PlexProvider(PlexSettings(url="http://plex:32400", token="t"),
                     transport=httpx.MockTransport(handle))  # fmt: skip
    try:
        shows = await p.recently_watched("series")
        movies = await p.recently_watched("movie", user_name="sam")
        nobody = await p.recently_watched("movie", user_name="Nobody")
    finally:
        await p.aclose()
    assert [(w.name, w.guids) for w in shows] == [
        ("Severance", ["imdb://tt11280740", "tmdb://95396"])
    ]
    assert shows[0].when == datetime.fromtimestamp(1765400000, UTC)
    assert [(w.name, w.guids) for w in movies] == [("Dune", ["tmdb://438631"])]  # (gone: left out)
    assert nobody == []


async def test_plex_continue_watching_the_owners_only() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/library/onDeck":
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [
                {"type": "episode", "ratingKey": "e1", "grandparentRatingKey": "s1",
                 "grandparentTitle": "Severance", "lastViewedAt": 1765400000},
                {"type": "episode", "ratingKey": "e9", "grandparentRatingKey": "s1",
                 "grandparentTitle": "Severance", "addedAt": 1765000000},
                {"type": "movie", "ratingKey": "m1", "title": "Dune", "addedAt": 1765300000},
            ]}})  # fmt: skip
        if req.url.path == "/accounts":
            return httpx.Response(200, json={"MediaContainer": {"Account": [
                {"id": 1, "name": "Owner"}, {"id": 7, "name": "Sam"}]}})  # fmt: skip
        guids = {
            "/library/metadata/s1": ["tmdb://95396"],
            "/library/metadata/m1": ["tmdb://438631"],
        }
        if req.url.path in guids:
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [
                {"title": "x", "Guid": [{"id": g} for g in guids[req.url.path]]}]}})  # fmt: skip
        return httpx.Response(404)

    p = PlexProvider(PlexSettings(url="http://plex:32400", token="t"),
                     transport=httpx.MockTransport(handle))  # fmt: skip
    try:
        shows = await p.continue_watching("series")
        movies = await p.continue_watching("movie", user_name="owner")
        friend = await p.continue_watching("movie", user_name="Sam")
    finally:
        await p.aclose()
    assert [(w.name, w.guids, w.when) for w in shows] == [
        ("Severance", ["tmdb://95396"], datetime.fromtimestamp(1765400000, UTC))
    ]  # (once)
    assert [w.name for w in movies] == ["Dune"]
    assert friend == []  # (Plex keeps a friend's under their own sign-in)


async def test_jellyfin_continue_watching() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/Users/u1/Items/Resume":
            assert req.url.params["IncludeItemTypes"] == "Movie"
            return httpx.Response(200, json={"Items": [
                {"Id": "m1", "Name": "Dune", "ProviderIds": {"Tmdb": "438631"},
                 "UserData": {"LastPlayedDate": "2026-12-09T20:00:00Z"}}]})  # fmt: skip
        return httpx.Response(404)

    p = JellyfinProvider(JellyfinSettings(url="http://jf:8096", api_key="k"),
                         transport=httpx.MockTransport(handle))  # fmt: skip
    try:
        movies = await p.continue_watching("movie", user_id="u1")
    finally:
        await p.aclose()
    assert [(w.name, w.guids) for w in movies] == [("Dune", ["tmdb://438631"])]


async def test_jellyfin_recently_watched() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/Users":
            return httpx.Response(200, json=[{"Id": "u1"}, {"Id": "u2"}])
        if req.url.path.startswith("/Users/") and req.url.path.endswith("/Items"):
            uid = req.url.path.split("/")[2]
            assert req.url.params["Filters"] == "IsPlayed"
            if req.url.params["IncludeItemTypes"] == "Movie":
                return httpx.Response(200, json={"Items": [
                    {"Id": "m1", "Name": "Dune", "ProviderIds": {"Tmdb": "438631"},
                     "UserData": {"LastPlayedDate": "2026-12-0%sT20:00:00.1234567Z"
                                  % ("9" if uid == "u2" else "1")}},
                ]})  # fmt: skip
            return httpx.Response(200, json={"Items": [
                {"Id": "e1", "SeriesId": "s1", "SeriesName": "Severance",
                 "UserData": {"LastPlayedDate": "2026-12-05T20:00:00Z"}},
                {"Id": "e2", "SeriesId": "s1", "SeriesName": "Severance",
                 "UserData": {"LastPlayedDate": "2026-12-04T20:00:00Z"}},
            ]})  # fmt: skip
        if req.url.path == "/Items":
            assert req.url.params["Ids"] == "s1"
            return httpx.Response(200, json={"Items": [
                {"Id": "s1", "ProviderIds": {"Tmdb": "95396", "Tvdb": "371980"}}]})  # fmt: skip
        return httpx.Response(404)

    p = JellyfinProvider(JellyfinSettings(url="http://jf:8096", api_key="k"),
                         transport=httpx.MockTransport(handle))  # fmt: skip
    try:
        movies = await p.recently_watched("movie")
        shows = await p.recently_watched("series", user_id="u1")
    finally:
        await p.aclose()
    assert [(w.name, w.guids, w.when.day) for w in movies] == [("Dune", ["tmdb://438631"], 9)]
    assert [(w.name, w.guids) for w in shows] == [("Severance", ["tmdb://95396", "tvdb://371980"])]


async def test_the_gaps_keep_their_titles_the_because_rows_go_without() -> None:
    # (film 1's series is four of its own recommendations: 100..103, out already)
    related = Related({1: [summary(1), *(summary(100 + n) for n in range(4))]})
    e = explore([title("a", 1)], related=related)
    assert e.personal is not None
    await e.personal.warm("movie")
    await asyncio.sleep(0.05)
    out = await e.get("movie", Who())
    rows = {r.key: [i.tmdb_id for i in r.items] for r in out.rows}
    assert rows["complete"] == [100, 101, 102, 103]
    assert rows["because"] == [104, 105, 106, 107, 108, 109]


# ---- music's ----------------------------------------------------------------------------------


def album(artist: str, n: int) -> Any:
    from fetchbox.modules.trending.shelves import ShelfItem

    return ShelfItem(key=f"dz:{artist}|{n}".casefold(), name=f"Album {n}", byline=artist)


def artist_title(name: str, days: int = 0) -> Any:
    when = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=days)
    return SimpleNamespace(id=f"t-{name}", kind="music", tmdb_id=None, name=name, added_at=when)


async def test_because_you_listened_to_three_artists_the_same_all_day() -> None:
    servers = Servers([watched(f"Band {n}", days=n) for n in range(1, 21)]
                      + [watched("Various Artists")])  # fmt: skip
    e = explore([artist_title("Mine", days=3)], servers)
    p = e.personal
    assert p is not None
    asked: list[str] = []

    async def like(name: str) -> list[Any]:  # (each like it: five others, one in the library)
        asked.append(name)
        return [album(f"{name} like {n}", n) for n in range(5)] + [album("Mine", 9)]

    p._like = like  # type: ignore[method-assign]
    who = Who(everyone=True)
    rows = await p.music_rows(who)
    assert [r.key for r in rows] == ["because"] * 3 and all(r.watched for r in rows)
    assert len({r.because for r in rows}) == 3 and "Various Artists" not in asked
    assert all("Mine" not in [i.byline for i in r.items] for r in rows)  # (in the library)
    assert [r.because for r in await p.music_rows(who)] == [r.because for r in rows]
    assert servers.asked[0] == {"media_kind": None, "user_id": None, "user_name": None,
                                "limit": 25}  # fmt: skip
    days = set()
    for d in range(6):
        p.today = lambda d=d: TODAY + timedelta(days=d)
        days.add(tuple(r.because for r in await p.music_rows(who)))
    assert len(days) > 1  # (another day: others)


async def test_because_you_have_the_artists_added_last_without_history() -> None:
    e = explore([artist_title("Old"), artist_title("New", days=5)])
    p = e.personal
    assert p is not None

    async def like(name: str) -> list[Any]:
        return [album(f"{name} like {n}", n) for n in range(5)]

    p._like = like  # type: ignore[method-assign]
    rows = await p.music_rows(Who())
    assert [(r.because, r.watched) for r in rows] == [("New", False), ("Old", False)]


async def test_an_album_deezer_lists_twice_is_in_its_row_once() -> None:
    """Deezer's "like" list can have one album twice (Tricky's Maxinquaye, like Portishead):
    a row shows it once (a page can't show one item twice: Music's whole Explore broke)."""
    e = explore([artist_title("Portishead")])
    p = e.personal
    assert p is not None

    async def like(name: str) -> list[Any]:
        return [album("Tricky", 1), album("Massive Attack", 2), album("Tricky", 1),
                *(album(f"Band {n}", n) for n in range(3, 7))]  # fmt: skip

    p._like = like  # type: ignore[method-assign]
    (row,) = await p.music_rows(Who())
    keys = [i.key for i in row.items]
    assert keys == list(dict.fromkeys(keys)) and keys[:2] == ["dz:tricky|1", "dz:massive attack|2"]


async def test_music_rows_go_after_the_first() -> None:
    from fetchbox.modules.trending.shelves import ShelfRow, Shelves, ShelvesOut, _Kept

    sh = Shelves(Media([]))  # type: ignore[arg-type]
    first = [album(f"Chart {n}", n) for n in range(5)]
    sh._kept["music"] = _Kept(at=time_now(), out=ShelvesOut(
        square=True, rows=[ShelfRow(key="most_listened", items=first),
                           ShelfRow(key="top_albums", items=first)]))  # fmt: skip

    async def mine() -> list[ShelfRow]:
        return [ShelfRow(key="because", because="Band", watched=True,
                         items=[album(f"Like {n}", n) for n in range(5)])]  # fmt: skip

    out = await sh.get("music", mine=mine)
    assert [r.key for r in out.rows] == ["most_listened", "because", "top_albums"]

    async def broken() -> list[ShelfRow]:
        raise RuntimeError("down")

    out = await sh.get("music", mine=broken)  # (none this time: the rest still)
    assert [r.key for r in out.rows] == ["most_listened", "top_albums"]


def time_now() -> float:
    import time

    return time.monotonic()


async def test_plex_and_jellyfin_artists_listened_to() -> None:
    def plex(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/status/sessions/history/all":
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [
                {"type": "track", "grandparentTitle": "Radiohead", "viewedAt": 1765400000},
                {"type": "track", "grandparentTitle": "Various Artists",
                 "originalTitle": "Björk", "viewedAt": 1765300000},
                {"type": "track", "grandparentTitle": "radiohead", "viewedAt": 1765200000},
                {"type": "movie", "title": "Dune", "ratingKey": "m1", "viewedAt": 1765100000},
            ]}})  # fmt: skip
        return httpx.Response(404)

    def jf(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/Users/u1/Items":
            assert req.url.params["IncludeItemTypes"] == "Audio"
            return httpx.Response(200, json={"Items": [
                {"Id": "a1", "Artists": ["Björk"], "AlbumArtist": "Various Artists",
                 "UserData": {"LastPlayedDate": "2026-12-09T20:00:00Z"}},
                {"Id": "a2", "AlbumArtist": "Radiohead",
                 "UserData": {"LastPlayedDate": "2026-12-08T20:00:00Z"}},
            ]})  # fmt: skip
        return httpx.Response(404)

    p = PlexProvider(PlexSettings(url="http://plex:32400", token="t"),
                     transport=httpx.MockTransport(plex))  # fmt: skip
    j = JellyfinProvider(JellyfinSettings(url="http://jf:8096", api_key="k"),
                         transport=httpx.MockTransport(jf))  # fmt: skip
    try:
        heard = await p.recently_watched("music")
        jheard = await j.recently_watched("music", user_id="u1")
    finally:
        await p.aclose()
        await j.aclose()
    assert [w.name for w in heard] == ["Radiohead", "Björk"]  # (once each)
    assert [w.name for w in jheard] == ["Björk", "Radiohead"]
