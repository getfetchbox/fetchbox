"""Related titles: a movie's series (TMDB's collection, else Wikidata's), a show's
sequels and spin-offs, the library marked, kept a while, a source down: none."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

from fetchbox.modules.discovery.related import Related
from fetchbox.providers.metadata import TitleSummary
from fetchbox.providers.metadata.open import OpenProvider
from fetchbox.providers.metadata.tmdb import TmdbProvider


def summ(i: int, kind: str = "movie", year: int | None = 2020) -> TitleSummary:
    return TitleSummary(kind=kind, tmdb_id=i, name=f"T{i}", year=year,
                        released=date(year, 1, 1) if year else None)  # fmt: skip


class FakeTmdb(TmdbProvider):
    def __init__(
        self, collection: int | None, parts: list[TitleSummary],
        recs: list[TitleSummary] | None = None, recs_fail: bool = False,
    ) -> None:  # fmt: skip
        self.cid, self.parts, self.asked = collection, parts, 0
        self.recs, self.recs_fail = recs or [], recs_fail

    async def recommendations(self, kind: Any, tmdb_id: int) -> list[TitleSummary]:
        if self.recs_fail:
            raise RuntimeError("TMDB down")
        return self.recs

    async def collection_of(self, movie_id: int) -> int | None:
        self.asked += 1
        return self.cid

    async def collection(self, collection_id: int) -> tuple[str, list[TitleSummary]]:
        return "Dune Collection", self.parts


class FakeOpen(OpenProvider):
    def __init__(self, series: tuple[str, list[int]] = ("", []), shows: list[int] | None = None,
                 fail: bool = False) -> None:  # fmt: skip
        self.series, self.shows, self.fail = series, shows or [], fail

    async def movie_series(self, tmdb_id: int) -> tuple[str, list[int]]:
        if self.fail:
            raise RuntimeError("Wikidata down")
        return self.series

    async def show_relations(self, tmdb_id: int) -> list[int]:
        return self.shows


class Disc:
    def __init__(self, p: Any) -> None:
        self.p = p

    def provider(self) -> Any:
        return self.p

    async def movie(self, i: int) -> TitleSummary:
        return summ(i, "movie", 2000 + i % 50)

    async def series(self, i: int) -> TitleSummary:
        if i == 999:
            raise RuntimeError("gone")
        return summ(i, "series", 2000 + i % 50)


class Media:
    def __init__(self, owned: list[tuple[str, int, str]] = ()) -> None:  # type: ignore[assignment]
        self.owned = owned

    async def all_titles(self) -> list[Any]:
        return [SimpleNamespace(kind=k, tmdb_id=t, id=i) for k, t, i in self.owned]


async def test_movie_collection_in_order_this_one_and_library_marked() -> None:
    tm = FakeTmdb(7, [summ(1, year=2021), summ(2, year=2024), summ(3, year=None)])
    r = Related(Disc(tm), Media([("movie", 1, "lib-1"), ("series", 2, "x")]))  # type: ignore[arg-type]
    out = await r.get("movie", 2)
    assert out.name == "Dune Collection"
    assert [(i.tmdb_id, i.this, i.title_id) for i in out.items] == [
        (1, False, "lib-1"), (2, True, None), (3, False, None)]  # fmt: skip
    await r.get("movie", 2)
    assert tm.asked == 1  # (kept)


async def test_movie_in_no_collection_none() -> None:
    r = Related(Disc(FakeTmdb(None, [])), Media())  # type: ignore[arg-type]
    assert (await r.get("movie", 5)).items == []
    r = Related(Disc(FakeTmdb(7, [summ(5)])), Media())  # type: ignore[arg-type]
    assert (await r.get("movie", 5)).items == []  # (a collection of one: nothing to show)


async def test_without_a_key_wikidata_series() -> None:
    op = FakeOpen(series=("Dune", [10, 11, 12]))
    out = await Related(Disc(op), Media()).get("movie", 11)  # type: ignore[arg-type]
    assert out.name == "Dune" and [i.tmdb_id for i in out.items] == [10, 11, 12]
    assert [i.this for i in out.items] == [False, True, False]


async def test_shows_sequels_spinoffs_by_year_dropping_failed() -> None:
    r = Related(Disc(FakeTmdb(None, [])), Media())  # type: ignore[arg-type]
    r.open_provider = FakeOpen(shows=[60, 999, 52])
    out = await r.get("series", 1396)
    assert out.name == "" and [i.tmdb_id for i in out.items] == [52, 60]


async def test_a_source_down_none_and_asked_again() -> None:
    op = FakeOpen(fail=True)
    r = Related(Disc(op), Media())  # type: ignore[arg-type]
    assert (await r.get("movie", 1)).items == []
    op.fail, op.series = False, ("S", [1, 2])
    assert len((await r.get("movie", 1)).items) == 2  # (a failure isn't kept)


async def test_series_first_then_recommendations_each_once() -> None:
    tm = FakeTmdb(7, [summ(1, year=2021), summ(2, year=2024)],
                  recs=[summ(1), summ(50), summ(2), summ(51), summ(50)])  # fmt: skip
    out = await Related(Disc(tm), Media([("movie", 51, "lib-51")])).get("movie", 2)  # type: ignore[arg-type]
    assert [(i.tmdb_id, i.series, i.this) for i in out.items] == [
        (1, True, False), (2, True, True), (50, False, False), (51, False, False)]  # fmt: skip
    assert out.items[3].title_id == "lib-51"


async def test_no_series_recommendations_alone_and_a_failure_keeps_the_series() -> None:
    out = await Related(Disc(FakeTmdb(None, [], recs=[summ(9), summ(5)])), Media()).get("movie", 5)  # type: ignore[arg-type]
    assert [(i.tmdb_id, i.series) for i in out.items] == [(9, False)]  # (not itself)
    tm = FakeTmdb(7, [summ(1), summ(2)], recs_fail=True)
    out = await Related(Disc(tm), Media()).get("movie", 1)  # type: ignore[arg-type]
    assert [i.tmdb_id for i in out.items] == [1, 2]


async def test_shows_sequels_then_recommendations() -> None:
    r = Related(Disc(FakeTmdb(None, [], recs=[summ(70, "series"), summ(52, "series")])), Media())  # type: ignore[arg-type]
    r.open_provider = FakeOpen(shows=[52])
    out = await r.get("series", 1)
    assert [(i.tmdb_id, i.series) for i in out.items] == [(52, True), (70, False)]


async def test_recommendations_capped() -> None:
    tm = FakeTmdb(None, [], recs=[summ(100 + n) for n in range(40)])
    out = await Related(Disc(tm), Media()).get("movie", 1)  # type: ignore[arg-type]
    assert len(out.items) == 20


async def test_artists_like_one_library_marked_kept_and_none_when_down() -> None:
    import httpx

    from fetchbox.providers.metadata.deezer import Deezer

    asked: list[str] = []

    def dz(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.path)
        if req.url.path == "/search/artist":
            return httpx.Response(200, json={"data": [{"id": 9, "name": "Portishead"}]})
        if req.url.path == "/artist/9/related":
            return httpx.Response(200, json={"data": [
                {"name": "Massive Attack", "picture_big": "https://e-cdns-images.dzcdn.net/images/artist/abc/500x500.jpg"},
                {"name": "Tricky", "picture_big": "https://cdn.x/artist//500x500"}]})  # fmt: skip
        return httpx.Response(404)

    r = Related(Disc(FakeTmdb(None, [])), Media())  # type: ignore[arg-type]
    r.media.owned = [("music", 0, "lib-ma")]  # type: ignore[attr-defined]
    r.media.all_titles = lambda: _titles([("music", "Massive Attack", "lib-ma")])  # type: ignore[method-assign]
    r.deezer_transport = httpx.MockTransport(dz)
    got = await r.artists("Portishead")
    assert [(a.name, a.title_id, bool(a.picture_url)) for a in got] == [
        ("Massive Attack", "lib-ma", True), ("Tricky", None, False)]  # fmt: skip
    await r.artists("portishead")
    assert asked.count("/artist/9/related") == 1  # (kept)
    r.deezer_transport = httpx.MockTransport(lambda req: httpx.Response(500))
    assert await r.artists("Unknown") == []
    del Deezer


async def _titles(rows: list[tuple[str, str, str]]) -> list[Any]:
    return [SimpleNamespace(kind=k, name=n, id=i, tmdb_id=None) for k, n, i in rows]
