"""Explore (Add's and Explore's rows): with a TMDB key, and without one (TVmaze's schedule,
Wikidata's films); what's in the library marked; kept, and read again when old; nothing
read: the old Popular list, and tried again later."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from fetchbox.modules.trending import explore as ex
from fetchbox.modules.trending.explore import Explore, genre_id, region_of, service_name
from fetchbox.modules.trending.personal import Personal
from fetchbox.providers.metadata import MetadataError, TitleSummary
from fetchbox.providers.metadata.open import OpenProvider
from fetchbox.providers.metadata.tmdb import TmdbProvider, TmdbSettings


def summary(n: int, kind: str = "movie", **kw: Any) -> TitleSummary:
    return TitleSummary(kind=kind, tmdb_id=n, name=f"T{n}", year=2026,  # type: ignore[arg-type]
                        poster_url=f"https://img/{n}.jpg", **kw)  # fmt: skip


class FakeTmdb(TmdbProvider):
    def __init__(self) -> None:
        super().__init__(TmdbSettings(api_key="k"))  # type: ignore[arg-type]
        self.calls: list[str] = []

    async def browse(self, kind: Any, path: str, **params: Any) -> Any:
        self.calls.append(path)
        if "recommendations" in path:
            return [(summary(n), None, [18]) for n in (1, 50, 51, 52, 53)]
        base = 100 * (len(self.calls))
        return [(summary(base + n), f"https://wide/{base + n}.jpg", [28, 18]) for n in range(6)]

    async def watch_providers(self, kind: Any, region: str) -> list[dict[str, Any]]:
        return [
            {"id": 2, "name": "Apple TV", "logo": None, "order": 0},  # (the store: never)
            {"id": 8, "name": "Netflix", "logo": "https://logo/8", "order": 1},
            {"id": 1796, "name": "Netflix basic with Ads", "logo": None, "order": 2},
            {"id": 9, "name": "Amazon Prime Video", "logo": None, "order": 3},
        ]

    async def genres(self, kind: Any) -> dict[int, str]:
        return {28: "Action", 18: "Drama"}


def show(
    i: int, weight: int, channel: str | None, genres: list[str], net: bool = False
) -> dict[str, Any]:
    return {"id": i, "name": f"S{i}", "weight": weight, "genres": genres, "premiered": "2024-01-01",
            "image": {"original": f"https://maze/{i}.jpg"}, "rating": {"average": 7.5},
            "webChannel": {"name": channel} if channel else None,
            "network": {"name": "NBC"} if net else None, "externals": {}}  # fmt: skip


class FakeOpen(OpenProvider):
    def __init__(self) -> None:
        super().__init__()
        self.film_fails = 0
        self.show_fails = 0
        self.asked: list[tuple[date, date]] = []
        self.trailers = True  # (every other film has a trailer on YouTube)
        self.read_fails = 0
        self.read_asked = 0

    async def schedule_shows(self, days: list[date], *, web: bool, country: str = "US") -> Any:
        if not web:
            return [show(90 + n, 50 - n, None, ["Comedy"], net=True) for n in range(5)]
        return [
            *(show(n, 100 - n, "Netflix", ["Drama", "Crime"]) for n in range(6)),
            *(show(20 + n, 80 - n, "HBO Max", ["Drama"]) for n in range(4)),
            show(40, 99, "YouTube", ["Comedy"]),  # (not a service with a row)
            show(41, 98, "Netflix", ["Drama"]),  # (no TMDB id: left out)
        ]

    async def shows_tmdb(self, shows: list[dict[str, Any]]) -> dict[int, int]:
        if self.show_fails:
            self.show_fails -= 1
            raise MetadataError("unavailable", "Wikidata unreachable: ReadTimeout")
        return {s["id"]: 5000 + s["id"] for s in shows if s["id"] != 41}

    async def show_background(self, maze_id: int) -> str | None:
        return f"https://maze/wide/{maze_id}.jpg"

    async def popular_films(self, today: date, limit: int = 40) -> Any:
        """Wikipedia's most read films: two out lately, two coming, two older."""
        self.read_asked += 1
        if self.read_fails:
            self.read_fails -= 1
            raise MetadataError("unavailable", "Wikipedia unreachable: ReadTimeout")
        when = [today - timedelta(days=9), today - timedelta(days=30), today + timedelta(days=5),
                today + timedelta(days=40), date(1990, 11, 10), date(2003, 11, 7)]  # fmt: skip
        return [(summary(900 + i, overview="Read about.", released=d), ["Comedy", "Family"],
                 f"yt{900 + i}" if i == 0 and self.trailers else None)
                for i, d in enumerate(when)]  # fmt: skip

    async def films_between(self, start: date, end: date, limit: int = 30) -> Any:
        self.asked.append((start, end))
        if self.film_fails:
            self.film_fails -= 1
            raise MetadataError("unavailable", "Wikidata unreachable: ReadTimeout")
        n = len(self.asked) * 10
        return [
            (summary(n + i, overview="A film."), ["Action", "Drama"],
             f"yt{n + i}" if self.trailers and i % 2 == 0 else None)
            for i in range(6)
        ] + [(TitleSummary(kind="movie", tmdb_id=n + 9, name="No poster"), [], "ytx")]  # fmt: skip


class Media:
    def __init__(self, titles: list[Any] | None = None) -> None:
        self.titles = titles or []

    async def all_titles(self) -> list[Any]:
        return self.titles


def explore(
    provider: Any, titles: list[Any] | None = None, lang: str = "en-US", region: str | None = None
) -> Explore:
    config = SimpleNamespace(
        current=SimpleNamespace(tmdb=SimpleNamespace(language=lang, region=region))
    )
    discovery = SimpleNamespace(provider=lambda: provider, config=config)
    e = Explore(discovery, Media(titles))  # type: ignore[arg-type]
    e.today = lambda: date(2026, 12, 12)
    # (the rows for you: from the titles added last; no media servers, no series looked up)
    e.personal = Personal(discovery, e.media, None, None)  # type: ignore[arg-type]
    return e


def title(tid: str, tmdb: int, kind: str = "movie", days: int = 0) -> Any:
    when = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=days)
    return SimpleNamespace(id=tid, kind=kind, tmdb_id=tmdb, name=f"Mine {tmdb}", added_at=when)


def test_names_regions_and_genre_ids() -> None:
    assert service_name("Paramount Plus Premium") == "Paramount+"
    assert service_name("HBO Max") == service_name("Max") == "Max"
    assert service_name("Maxdome") is None and service_name("Max Amazon Channel") is None
    assert service_name("Netflix basic with Ads") is None and service_name("Apple TV Store") is None
    assert region_of("en-GB") == "GB" and region_of("ja") == "US"
    assert region_of("en-US", "JP") == "JP"  # the country chosen wins
    assert genre_id("Drama") == genre_id("drama") != genre_id("Crime")


async def test_with_tmdb_rows_services_and_the_library_marked() -> None:
    e = explore(FakeTmdb(), [title("t1", 101), title("t2", 1, days=5)])
    out = await e.get("movie")
    assert out.available and out.source == "tmdb" and out.region == "US"
    keys = [(r.key, r.service) for r in out.rows]
    assert keys[:4] == [("trending", ""), ("because", ""), ("service", "Netflix"),
                        ("service", "Prime Video")]  # fmt: skip
    assert (
        ("now_playing", "") in keys and ("upcoming", "") in keys and keys[-1] == ("top_rated", "")
    )
    assert out.rows[1].because == "Mine 1" and not out.rows[1].watched  # (added last)
    assert all(i.tmdb_id != 1 for i in out.rows[1].items)  # (not what you have)
    trending = out.rows[0].items
    assert trending[1].title_id == "t1" and trending[0].title_id is None  # marked
    assert len(out.hero) == ex.HERO_ITEMS and all(h.backdrop_url for h in out.hero)
    assert [g.name for g in out.genres] == ["Action", "Drama"]
    # shows: on the air instead of cinemas
    tv = await e.get("series")
    assert [r.key for r in tv.rows if r.key in ("now_playing", "upcoming", "on_the_air")] == [
        "on_the_air"
    ]


async def test_the_country_chosen_is_explores() -> None:
    e = explore(FakeTmdb(), [], region="GB")
    assert (await e.get("movie")).region == "GB"
    assert e._key("movie")[-1] == "GB"
    plain = explore(FakeTmdb(), [])
    assert plain._key("movie") == ("movie", "tmdb", "en-US")  # (none chosen: kept as before)


async def test_without_a_key_shows_from_the_schedule() -> None:
    e = explore(FakeOpen(), [title("s1", 5001, kind="series")])
    out = await e.get("series")
    assert out.available and out.source == "open"
    rows = {(r.key, r.service): r for r in out.rows}
    assert set(rows) == {("popular_week", ""), ("service", "Netflix"), ("service", "Max"),
                         ("on_the_air", "")}  # fmt: skip
    assert [i.name for i in rows[("popular_week", "")].items][:3] == ["S0", "S1", "S40"]
    assert all(i.tmdb_id != 5041 for r in out.rows for i in r.items)  # (no TMDB id)
    assert rows[("service", "Netflix")].items[1].title_id == "s1"
    assert all(h.backdrop_url for h in out.hero) and out.hero[0].name == "S0"
    names = [g.name for g in out.genres]
    assert "Drama" in names and all(g.backdrop_url for g in out.genres)
    drama = await e.genre("series", genre_id("Drama"))
    assert {i.name for i in drama} >= {"S0", "S20"}


async def test_without_a_key_films_from_wikidata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ex, "RETRY_AFTER", 0)
    p = FakeOpen()
    p.film_fails = 1  # (the first ask fails: asked again)
    e = explore(p)
    first = await e.get("movie")  # (shown once the first list is read; the rest follow)
    assert first.rows and first.rows[0].key == "trending"
    await e.settled("movie")
    out = await e.get("movie")
    assert [r.key for r in out.rows] == ["trending", "new_releases", "upcoming", "past_year"]
    assert [i.tmdb_id for i in out.rows[0].items][:2] == [900, 901]  # (the most read first)
    assert all(i.poster_url for r in out.rows for i in r.items)  # (none without a poster)
    # (the three lists asked one after another; the one that failed, asked again)
    assert p.asked.count((date(2026, 8, 14), date(2026, 12, 12))) == 2 and len(p.asked) == 4
    # the banner: films with a wide picture only, their trailer's (and so: with a trailer)
    assert out.hero and all(
        h.backdrop_url == f"https://i.ytimg.com/vi/yt{h.tmdb_id}/maxres2.jpg" and h.has_trailer
        for h in out.hero
    )
    films = [i for r in out.rows for i in r.items]
    assert any(i.backdrop_url is None and i.has_trailer is None for i in films)  # (no trailer)
    assert {"Action", "Drama"} <= {g.name for g in out.genres}
    assert len(await e.genre("movie", genre_id("Action"))) >= ex.MIN_ROW


async def test_kept_then_read_again_in_the_background(monkeypatch: pytest.MonkeyPatch) -> None:
    p = FakeTmdb()
    e = explore(p)
    await e.get("movie")
    n = len(p.calls)
    await e.get("movie")
    assert len(p.calls) == n  # kept
    monkeypatch.setattr(ex, "KEEP_TMDB", 0.0)
    old = await e.get("movie")  # (old: given at once, read again behind it)
    assert old.rows
    await asyncio.sleep(0.05)
    assert len(p.calls) > n
    await e.stop()


async def test_nothing_read_is_tried_again_later(monkeypatch: pytest.MonkeyPatch) -> None:
    class Offline(FakeTmdb):
        async def browse(self, kind: Any, path: str, **params: Any) -> Any:
            self.calls.append(path)
            raise MetadataError("unavailable", "TMDB unreachable")

    p = Offline()
    e = explore(p)
    out = await e.get("movie")
    assert not out.available and not out.rows  # (the Popular list instead)
    n = len(p.calls)
    await e.get("movie")
    assert len(p.calls) == n  # (not again straight away)
    monkeypatch.setattr(ex, "RETRY_EMPTY", -1.0)
    e._kept.clear()
    await e.get("movie")
    assert len(p.calls) > n


def test_moods_by_genre() -> None:
    assert ex.in_mood("funny", ["Comedy", "Drama"]) and not ex.in_mood(
        "funny", ["Comedy", "Horror"]
    )
    assert ex.in_mood("mind_bending", ["Science-Fiction"])  # (TVmaze's way of writing it)
    assert ex.in_mood("cozy", ["Children"]) and not ex.in_mood("cozy", ["Family", "Crime"])
    # Animation alone isn't cozy (an animated Batman), nor is family action
    assert not ex.in_mood("cozy", ["Animation", "Action"])
    assert ex.in_mood("cozy", ["Animation", "Family"])
    assert not ex.in_mood("cozy", ["Animation", "Family", "Action"])
    # Mind bending: not the sci-fi blockbusters
    assert ex.in_mood("mind_bending", ["Drama", "Science Fiction", "Mystery"])
    assert not ex.in_mood("mind_bending", ["Action", "Adventure", "Science Fiction"])
    assert ex.mood_genres("movie", "cozy") == ({10751}, {27, 53, 80, 10752, 28})
    # Shows' Sci-Fi & Fantasy is one genre: in mind bending, never also kept out of it
    inc, exc = ex.mood_genres("series", "mind_bending")
    assert inc == {10765, 9648} and 10765 not in exc and 10759 in exc
    inc, exc = ex.mood_genres("movie", "thrilling")
    assert inc == {28, 53} and 35 in exc and 16 in exc
    assert ex.mood_genres("series", "spooky") == (set(), {35, 10751, 10762, 16})  # (no Horror)
    assert set(ex.MOODS) <= __import__("fetchbox_plugin").MOODS  # (the names the page knows)


async def test_moods_with_tmdb() -> None:
    class Asked(FakeTmdb):
        def __init__(self) -> None:
            super().__init__()
            self.params: list[dict[str, Any]] = []

        async def browse(self, kind: Any, path: str, **params: Any) -> Any:
            self.params.append(params)
            return await super().browse(kind, path, **params)

    p = Asked()
    e = explore(p, [title("t1", 101)])
    out = await e.get("movie")
    # (the rows' titles are Action and Drama: only "edge of your seat" fits)
    assert [(m.mood, m.name) for m in out.moods] == [("thrilling", "thrilling")]
    assert out.moods[0].backdrop_url and out.moods[0].backdrop_url not in {
        g.backdrop_url for g in out.genres
    }  # (a picture no genre tile shows)
    p.params.clear()
    got = await e.genre("movie", None, "thrilling")
    assert p.params[0]["with_genres"] == "28|53"  # (any of them)
    assert "35" in p.params[0]["without_genres"].split(",")
    assert [x.get("page") for x in p.params] == [None]
    assert got and len({i.tmdb_id for i in got}) == len(got)
    await e.genre("movie", None, "thrilling", page=3)  # (the page scrolled: the next)
    assert p.params[-1]["page"] == 3


async def test_moods_without_a_key() -> None:
    e = explore(FakeOpen(), [title("s1", 5090, kind="series")])
    out = await e.get("series")
    assert [m.mood for m in out.moods] == ["funny"]  # (the comedies on TV and YouTube)
    funny = await e.genre("series", None, "funny")
    assert {i.name for i in funny} >= {"S40", "S90"}
    assert next(i for i in funny if i.name == "S90").title_id == "s1"
    films = explore(FakeOpen())
    got = await films.get("movie")
    # (the action films: thrilling; the most read ones, family comedies: cozy and funny)
    assert [m.mood for m in got.moods] == ["cozy", "funny", "thrilling"]
    assert all(m.backdrop_url for m in got.moods)
    assert len(await films.genre("movie", None, "thrilling")) >= ex.MIN_ROW
    assert await films.genre("movie", None, "thrilling", page=9) == []  # (past its end)
    assert await films.genre("movie", None, "spooky") == []


async def test_the_banner_says_which_titles_have_a_trailer() -> None:
    """Looked up once with the lists (not by each page): a YouTube trailer, none, one that
    isn't YouTube's, and one whose details can't be read (unknown: the page asks itself)."""
    e = explore(FakeTmdb())
    asked: list[int] = []

    def got(*urls: str, link: str | None = None) -> Any:
        return SimpleNamespace(trailers=[SimpleNamespace(url=u) for u in urls], trailer_url=link)

    slow = asyncio.Event()  # (the lookups answer only when let)

    async def movie(tmdb_id: int) -> Any:
        asked.append(tmdb_id)
        await slow.wait()
        n = tmdb_id % 100
        if n == 0:
            return got("https://www.youtube.com/watch?v=abc")
        if n == 1:
            return got()
        if n == 2:
            return got("https://vimeo.com/1")
        if n == 3:
            return got(link="https://youtu.be/xyz")
        raise MetadataError("unavailable", "TMDB unreachable")

    e.discovery.movie = movie  # type: ignore[attr-defined]
    first = await asyncio.wait_for(e.get("movie"), 2)  # (not kept waiting for them)
    assert all(h.has_trailer is None for h in first.hero)  # (unknown: the page asks)
    slow.set()
    await asyncio.gather(*e._marking)
    out = await e.get("movie")
    assert [h.has_trailer for h in out.hero] == [True, False, False, True, None]
    assert sorted(asked) == sorted(h.tmdb_id for h in out.hero)  # (the banner's only)
    assert all(i.has_trailer is None for r in out.rows[1:] for i in r.items)
    # kept: the next visit asks nothing again
    await e.get("movie")
    assert len(asked) == len(out.hero)


def test_youtube_ids() -> None:
    assert ex.youtube_id("https://www.youtube.com/watch?v=abc") == "abc"
    assert ex.youtube_id("https://youtu.be/xyz") == "xyz"
    assert ex.youtube_id("https://m.youtube.com/watch?v=q&t=3") == "q"
    assert ex.youtube_id("https://vimeo.com/1") is None and ex.youtube_id(None) is None
    assert ex.youtube_id("https://notyoutube.com/watch?v=x") is None


async def test_without_a_key_no_trailers_a_poster_banner(monkeypatch: pytest.MonkeyPatch) -> None:
    """No film has a trailer (so no wide picture): the banner shows posters rather than none."""
    monkeypatch.setattr(ex, "RETRY_AFTER", 0)
    p = FakeOpen()
    p.trailers = False
    out = await explore(p).get("movie")
    assert out.hero and all(h.backdrop_url is None for h in out.hero)


async def test_wikidata_gives_films_their_trailers() -> None:
    """One read of the films' claims gives both their genres and their trailers' YouTube ids."""
    genres, trailers = await OpenProvider()._film_facts(["Q1", "Q2"])
    assert trailers == {"Q1": "trailerid"}  # (Q2 has no trailer)
    assert "Q1" in genres


def test_genre_tiles_show_their_genre_best() -> None:
    def item(n: int, genres: list[int]) -> ex.ExploreItem:
        return ex.ExploreItem(tmdb_id=n, name=f"Film {n}", kind="movie",
                              backdrop_url=f"b{n}", genre_ids=genres)  # fmt: skip

    batman = item(1, [16, 28, 80])  # an animated Batman: Animation, Action, Crime
    pixar = item(2, [16, 10751, 35])  # Animation, Family, Comedy
    thriller = item(3, [53, 10749])  # a thriller with a love story
    love = item(4, [10749, 18])  # Romance, Drama
    tiles = ex._tiles("movie", {16: "Animation", 10749: "Romance"}, [batman, thriller, pixar, love])
    pics = {t.name: t.backdrop_url for t in tiles}
    assert pics == {"Animation": "b2", "Romance": "b4"}
    # the genre its main one, then the fewest genres
    assert (
        ex.tile_fit(28, [28], set())
        < ex.tile_fit(28, [28, 12], set())
        < ex.tile_fit(28, [12, 28], set())
    )
    # a genre known by its name only (TVmaze's): its clashes by name
    assert ex.genre_id("Horror") in ex.clash_ids("series", ex.genre_id("Children"), "Children")


async def test_without_a_key_shows_are_asked_again_when_wikidata_gives_up_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TV without a key needs Wikidata (TVmaze's shows -> TMDB ids); busy with the films'
    lists it may give up once: asked again, so the rows aren't empty (and Add doesn't fall
    back to "add a TMDB key")."""
    monkeypatch.setattr(ex, "RETRY_AFTER", 0)
    p = FakeOpen()
    p.show_fails = 1
    out = await explore(p).get("series")
    assert out.available and out.rows[0].key == "popular_week" and out.rows[0].items


async def test_without_a_key_popular_is_explores_first_row(monkeypatch: pytest.MonkeyPatch) -> None:
    """No TMDB key, no Trakt: Trending's Popular list is TVmaze's / Wikidata's (Explore's own
    first row); when they don't answer, it says so (and what a key would add)."""
    from fetchbox.modules.trending.popular import PopularLists

    monkeypatch.setattr(ex, "RETRY_AFTER", 0)
    p = FakeOpen()
    e = explore(p)
    config = SimpleNamespace(
        current=SimpleNamespace(watchlist=SimpleNamespace(trakt_client_id=None))
    )
    lists = PopularLists(config, e.discovery, e.media)  # type: ignore[arg-type]
    lists.explore = e
    tv = await lists.get("series", "week")
    assert tv.source == "TVmaze" and tv.items and tv.items[0]["summary"].name == "S0"
    films = await lists.get("movie", "week")
    assert films.source == "Wikipedia" and films.items and films.items[0]["summary"].tmdb_id == 900
    # nothing read (offline): said so, with what a key would add
    p2 = FakeOpen()
    p2.show_fails = 9
    e2 = explore(p2)
    lists2 = PopularLists(config, e2.discovery, e2.media)  # type: ignore[arg-type]
    lists2.explore = e2
    none = await lists2.get("series", "week")
    assert none.source == "" and none.items == []
    assert (
        none.note.startswith("Couldn't reach TVmaze and Wikidata just now")
        and "TMDB key" in none.note
    )


async def test_without_a_key_films_one_list_at_a_time_each_shown_when_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wikidata gives an address a minute of query time a minute: the films' three lists
    are asked one after another (never at once), and the page has the first as soon as
    it's read; a poster's check waits for them (its lookups use Wikidata too)."""
    monkeypatch.setattr(ex, "RETRY_AFTER", 0)
    gate = asyncio.Event()
    busy = {"now": 0, "most": 0}

    class Slow(FakeOpen):
        async def films_between(self, start: date, end: date, limit: int = 30) -> Any:
            busy["now"] += 1
            busy["most"] = max(busy["most"], busy["now"])
            try:
                if self.asked:  # (the second and third wait)
                    await gate.wait()
                return await super().films_between(start, end, limit)
            finally:
                busy["now"] -= 1

    p = Slow()
    e = explore(p)
    first = await asyncio.wait_for(e.get("movie"), 2)
    assert first.available and first.rows[0].key == "trending"
    assert "past_year" not in [r.key for r in first.rows]
    settling = asyncio.create_task(e.settled("movie"))
    await asyncio.sleep(0.05)
    assert not settling.done()  # (a poster's check waits while they're read)
    assert "past_year" not in [r.key for r in (await e.get("movie")).rows]  # (still)
    gate.set()
    await asyncio.wait_for(settling, 2)
    out = await e.get("movie")
    assert [r.key for r in out.rows] == ["trending", "new_releases", "upcoming", "past_year"]
    assert busy["most"] == 1
    await e.settled("series")  # (nothing being read: at once)


async def test_lists_are_saved_for_a_restart(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restart shows the lists read before at once (not asking Wikidata first, which may
    be busy just then); old ones are shown and read again behind them."""
    monkeypatch.setattr(ex, "RETRY_AFTER", 0)
    e = explore(FakeOpen())
    e.data_dir = tmp_path
    await e.get("movie")
    await e.settled("movie")
    assert list((tmp_path / "explore").glob("*.json"))
    # restarted: the same lists, nothing asked
    p2 = FakeOpen()
    e2 = explore(p2)
    e2.data_dir = tmp_path
    out = await e2.get("movie")
    assert [r.key for r in out.rows] == ["trending", "new_releases", "upcoming", "past_year"]
    assert p2.asked == [] and p2.read_asked == 0
    # restarted later, when they're old: shown at once, and read again behind them
    monkeypatch.setitem(ex.KEEP_OPEN, "movie", 0.0)
    p3 = FakeOpen()
    e3 = explore(p3)
    e3.data_dir = tmp_path
    assert (await e3.get("movie")).rows
    await e3.settled("movie")
    assert len(p3.asked) == 3
    # a damaged file: read again, as on a first start
    for f in (tmp_path / "explore").glob("*.json"):
        f.write_text("{", encoding="utf-8")
    monkeypatch.setitem(ex.KEEP_OPEN, "movie", 3600.0)
    p4 = FakeOpen()
    e4 = explore(p4)
    e4.data_dir = tmp_path
    assert (await e4.get("movie")).rows and p4.asked


async def test_wikidatas_heavy_queries_one_at_a_time_and_a_429_waited_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    from fetchbox.providers.metadata import open as op

    monkeypatch.setattr(op, "BROWSE_WAIT_MAX", 0.01)
    busy = {"now": 0, "most": 0, "asked": 0}

    async def answer(request: httpx.Request) -> httpx.Response:
        busy["asked"] += 1
        if busy["asked"] <= 3:  # (too much lately: wait, it says)
            return httpx.Response(429, headers={"Retry-After": "0"})
        busy["now"] += 1
        busy["most"] = max(busy["most"], busy["now"])
        await asyncio.sleep(0.02)
        busy["now"] -= 1
        return httpx.Response(200, json={"results": {"bindings": [{"x": {"value": "1"}}]}})

    p = OpenProvider(transport=httpx.MockTransport(answer))
    a, b = await asyncio.gather(p._sparql("q1", slow=True), p._sparql("q2", slow=True))
    assert a == b == [{"x": "1"}]
    assert busy["most"] == 1
    await p.aclose()


async def test_without_a_key_films_without_the_query_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Some places reach Wikidata's query service too slowly for its heavy queries (every
    one timing out): the films still come, from what's most read on Wikipedia (its own and
    Wikidata's quick APIs), out lately and coming among them."""
    monkeypatch.setattr(ex, "RETRY_AFTER", 0)
    p = FakeOpen()
    p.film_fails = 99
    e = explore(p)
    await e.get("movie")
    await e.settled("movie")
    out = await e.get("movie")
    assert out.available
    keys = [r.key for r in out.rows]
    assert keys[0] == "trending" and "past_year" not in keys
    assert out.hero and out.hero[0].tmdb_id == 900  # (the one with a trailer: a wide picture)


def credit(n: int, role: str, kind: str = "movie", year: int | None = 2020, **kw: Any) -> Any:
    from fetchbox.providers.metadata import PersonCredit

    when = date(year, 6, 1) if year else None
    s = TitleSummary(kind=kind, tmdb_id=n, name=f"T{n}", year=year, released=when,  # type: ignore[arg-type]
                     poster_url=kw.pop("poster", f"https://img/{n}.jpg"))  # fmt: skip
    return PersonCredit(summary=s, role=role, backdrop_url=f"https://wide/{n}.jpg", **kw)  # type: ignore[arg-type]


class PeopleTmdb(FakeTmdb):
    def __init__(self, known_for: str = "Acting") -> None:
        super().__init__()
        self.asked: list[int] = []
        self.known_for = known_for
        self.more: list[Any] = []

    async def person(self, person_id: int) -> Any:
        from fetchbox.providers.metadata import PersonDetail

        self.asked.append(person_id)
        return PersonDetail(tmdb_id=person_id, name="Somebody", known_for=self.known_for, credits=[
            credit(1, "acting", year=2010, character="Hero", popularity=5),
            credit(2, "acting", year=2027, popularity=1),  # coming: first
            credit(3, "acting", year=None, popularity=0),  # no date at all: last
            credit(1, "acting", kind="series", year=2015, episodes=1, popularity=99),  # a guest
            credit(4, "acting", kind="series", year=2018, episodes=30, popularity=50),
            credit(5, "acting", poster=None, popularity=80),  # no poster: not shown
            credit(6, "directing", year=2024, popularity=20),
            credit(7, "creator", kind="series", year=2021, popularity=10), *self.more,
        ])  # fmt: skip


async def test_a_persons_page() -> None:
    """Someone's rows: in the library first (when anything is), then what they're known for,
    movies and shows together, what's in the library first in each, then newest first; the
    banner their best known (not a guest part); kept a while; the library marked each time."""
    tmdb = PeopleTmdb()
    e = explore(tmdb, [title("t1", 1), title("s4", 4, kind="series")])
    out = await e.person(42)
    assert out.available and out.person and out.person.name == "Somebody"
    rows = {r.key: r for r in out.rows}
    assert [r.key for r in out.rows] == [
        "person_library", "person_acting", "person_directing", "person_creator"]  # fmt: skip
    acting = [(i.kind, i.tmdb_id) for i in rows["person_acting"].items]
    assert acting == [("series", 4), ("movie", 1), ("movie", 2), ("series", 1), ("movie", 3)]
    assert rows["person_acting"].items[1].part == "Hero"
    # the movie 1 and the show 1 aren't the same title: only the movie is yours
    assert [(i.kind, i.tmdb_id, i.title_id) for i in rows["person_library"].items] == [
        ("series", 4, "s4"), ("movie", 1, "t1")]  # fmt: skip
    marked = {(i.kind, i.tmdb_id): i.title_id for r in out.rows for i in r.items}
    assert marked[("series", 1)] is None and marked[("movie", 1)] == "t1"
    # the banner: most popular first, never a guest part, never without a poster
    assert [(h.kind, h.tmdb_id) for h in out.hero] == [
        ("series", 4), ("movie", 6), ("series", 7), ("movie", 1), ("movie", 2)]  # fmt: skip
    # kept: asked once; the library marked again (added meanwhile)
    e.media.titles.append(title("t6", 6))
    again = await e.person(42)
    assert tmdb.asked == [42]
    assert {i.tmdb_id for i in again.rows[0].items} == {1, 4, 6}
    # a director: what they directed first
    d = await explore(PeopleTmdb("Directing")).person(1)
    assert [r.key for r in d.rows] == ["person_directing", "person_acting", "person_creator"]
    # a composer: their scores first, then the rest, each its own row
    tmdb = PeopleTmdb("Sound")
    tmdb.more = [credit(8, "music", year=2023), credit(9, "writing", year=2022),
                 credit(10, "cinematography"), credit(11, "editing")]  # fmt: skip
    m = await explore(tmdb).person(2)
    assert [r.key for r in m.rows] == [
        "person_music", "person_acting", "person_directing", "person_creator",
        "person_writing", "person_cinematography", "person_editing"]  # fmt: skip


async def test_a_persons_page_needs_a_tmdb_key() -> None:
    out = await explore(FakeOpen()).person(42)
    assert not out.available and out.person is None and out.rows == []
