"""Titles of a plugin media kind through the API: the kind listed, searched, a title added
with its items wanted, its library folder made, refreshed; duplicates and failures said.

The test kind runs in its own process, as every plugin does: a test steers it through its
store (``await steer(server, "issues", [...])``) and reads what it was asked from its notes.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from fetchbox.modules.plugins.store import PluginStore
from fetchbox_plugin import (
    Hit,
    Item,
    MediaKind,
    Naming,
    Parsed,
    Picture,
    Plugin,
    Qualities,
    Shelf,
    Shelves,
    Tile,
    TitleDetails,
)
from tests.conftest import Running
from tests.plugin_notes import forget, note, notes
from tests.torrents import until

SOON = date.today() + timedelta(days=30)
ISSUES = [
    Item("i1", 1, "Chapter One", date(2012, 3, 14)),
    Item("i2", 2, "Chapter Two", date(2012, 4, 11)),
]


VARIANT = Picture("https://img.example/v.jpg", "Variant")


def _item(d: dict[str, Any]) -> Item:
    return Item(d["ref"], d["number"], d["name"], date.fromisoformat(d["released"]),
                overview=d.get("overview") or "", poster_url=d.get("poster_url"))  # fmt: skip


def issue(ref: str, number: float, name: str, released: date, **kw: Any) -> dict[str, Any]:
    """An issue to add to the kind's title (``steer(server, "issues", [issue(...)])``)."""
    return {"ref": ref, "number": number, "name": name, "released": released.isoformat(), **kw}


class Zines(MediaKind):
    id = "zines"
    name = "Zines"
    levels = ("series", "issue")
    file_types = frozenset({".cbz"})
    qualities = Qualities(["CBZ"])
    naming = Naming("{series} #{issue}", tokens={"series", "issue"})

    async def search(self, ctx: Any, text: str) -> list[Hit]:
        if (await ctx.store.get("fail", {})).get("search"):
            raise RuntimeError("the zine library is closed")
        if await ctx.store.get("search") == "facts":
            return [Hit("saga", "Saga", 2012, "Space opera.", None, byline="Brian K. Vaughan",
                        facts=["Image", "66 issues"])]  # fmt: skip
        return (
            [Hit("saga", "Saga", 2012, "Space opera.", "https://img.example/saga.jpg")]
            if "saga" in text.lower()
            else []
        )

    async def title(self, ctx: Any, ref: str) -> TitleDetails:
        items = [*ISSUES, *[_item(d) for d in await ctx.store.get("issues", [])]]
        how = await ctx.store.get("title")
        if how == "made":  # who made it, facts, another picture
            return TitleDetails(ref, "Saga", 2012, "Space opera.", "https://img.example/saga.jpg",
                                items=items, byline="Brian K. Vaughan, Fiona Staples",
                                facts=["Image", "66 issues"],
                                pictures=[VARIANT])  # fmt: skip
        if how == "pictures":
            return TitleDetails(ref, "Saga", 2012, "Space opera.", "https://img.example/saga.jpg",
                                items=items,
                                pictures=[VARIANT])  # fmt: skip
        return TitleDetails(
            ref, "Saga", 2012, "Space opera.", items=items, extra={"publisher": "Image"}
        )

    def parse(self, release_name: str) -> Parsed | None:
        return None

    def name_tokens(self, title: TitleDetails, item: Item) -> dict[str, object]:
        return {"series": title.name, "issue": item.number}


def _hit(n: int) -> Hit:
    return Hit(f"z{n}", f"Zine {n}", 2020, "", f"https://pic/{n}.jpg",
               backdrop_url=f"https://wide/{n}.jpg" if n == 1 else None)  # fmt: skip


class RichZines(Zines):
    """The same kind with every optional method (API 1.5 to 1.10)."""

    popular_name = "New this week"
    popular_source = "Zine Vine"

    async def popular(self, ctx: Any, window: str) -> list[Hit]:  # type: ignore[override]
        await note(ctx, "popular", window)
        return [Hit("saga", "Saga", 2012, "Space opera.", None, byline="Brian K. Vaughan")]

    async def summary(self, ctx: Any, ref: str) -> TitleDetails:
        return TitleDetails(ref, "Saga", 2012, "Space opera.")

    async def pictures(self, ctx: Any, ref: str) -> list[Picture] | None:
        how = await ctx.store.get("pictures")
        if how == "broken":
            raise RuntimeError("down")
        return [Picture("https://img.example/q.jpg", "#1")] if how == "quick" else None

    async def explore(self, ctx: Any) -> Shelves:
        await note(ctx, "call", "explore")
        return Shelves(
            rows=[Shelf("New this week", [_hit(n) for n in range(1, 6)]),
                  Shelf("Too short", [_hit(9)])],
            hero=[_hit(1)], genres=[Tile("genre:art", "Art", "https://pic/art.jpg")],
            moods=[Tile("mood:cozy", mood="cozy", picture="https://pic/c.jpg"),
                   Tile("x", "No mood")],
            credit="From Zine Vine",
        )  # fmt: skip

    async def browse(self, ctx: Any, ref: str, page: int = 1) -> list[Hit]:
        await note(ctx, "call", f"{ref}#{page}")
        return [_hit(2), Hit("nopic", "No picture")]

    async def related(self, ctx: Any, ref: str) -> list[Hit]:
        if (await ctx.store.get("fail", {})).get("related"):
            raise RuntimeError("down")
        return [
            Hit("saga", "Saga", 2012, "", None, rating=8.4),
            Hit("saga2", "Saga II", 2020, "", None),
        ]


class ZinesPlugin(Plugin):
    id = "zines"
    name = "Zines"
    contributes: ClassVar[list[type[Any]]] = [Zines]


class RichZinesPlugin(Plugin):
    id = "zines"
    name = "Zines"
    contributes: ClassVar[list[type[Any]]] = [RichZines]


async def steer(server: Running, key: str, value: Any) -> None:
    """Set what the test kind reads from its store."""
    await PluginStore(server.app.state.fb.db, "zines").set(key, value)


async def _clean(server: Running) -> None:
    store = PluginStore(server.app.state.fb.db, "zines")
    for k in await store.keys():
        await store.delete(k)
    await forget(server.app.state.fb.db, "zines")


async def rich(server: Running) -> None:
    """The kind with every optional method, in place of the plain one."""
    host = server.app.state.plugins.host
    await host.unload("zines")
    await host.load(RichZinesPlugin)


async def plain(server: Running) -> None:
    host = server.app.state.plugins.host
    await host.unload("zines")
    await host.load(ZinesPlugin)


async def _calls(server: Running, what: str = "call") -> list[Any]:
    return [v for k, v in await notes(server.app.state.fb.db, "zines") if k == what]


@pytest.fixture
async def zines(server: Running) -> Any:
    host = server.app.state.plugins.host
    await _clean(server)
    await host.load(ZinesPlugin)
    yield
    await host.unload("zines")
    await _clean(server)


async def test_a_plugin_kind_title(
    zines: Any, c: httpx.AsyncClient, server: Running, settings: Any
) -> None:
    assert (await c.get("/plugins/kinds")).json() == [
        {
            "id": "zines",
            "name": "Zines",
            "plural": "Zines",
            "levels": ["series", "issue"],
            "plugin": "zines",
            "qualities": ["CBZ"],  # its formats, best first (Download rules' defaults)
            "sized": False,  # it sets no file sizes: any size is taken
            "sizes": {},
        }
    ]
    [hit] = (await c.get("/plugins/kinds/zines/search", params={"q": "saga"})).json()
    assert (hit["ref"], hit["name"], hit["year"], hit["title_id"]) == ("saga", "Saga", 2012, None)

    r = await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    t = (await c.get(f"/titles/{tid}")).json()
    assert (t["kind"], t["name"], t["year"]) == ("zines", "Saga", 2012)
    items = (await c.get(f"/plugins/titles/{tid}/items")).json()
    assert [(i["number"], i["name"], i["state"], i["monitored"]) for i in items] == [
        (1.0, "Chapter One", "missing", True), (2.0, "Chapter Two", "missing", True)]  # fmt: skip
    # its library folder: made, beside Movies, named after the kind
    [dest] = [d for d in (await c.get("/destinations")).json() if d["media_kind"] == "zines"]
    assert dest["name"] == "Zines" and Path(dest["path"]).is_dir()
    assert Path(dest["path"]).parent == settings.downloads_dir
    # in the library like any title; already there: said, not added twice
    assert tid in {x["id"] for x in (await c.get("/titles")).json()["items"]}
    [hit] = (await c.get("/plugins/kinds/zines/search", params={"q": "saga"})).json()
    assert hit["title_id"] == tid
    assert (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).status_code == 409

    # refreshed: a new issue appears, wanted
    await steer(server, "issues", [issue("i3", 3, "Chapter Three", SOON)])
    assert (await c.post(f"/plugins/titles/{tid}/refresh")).status_code == 200
    items = (await c.get(f"/plugins/titles/{tid}/items")).json()
    assert [i["number"] for i in items] == [1.0, 2.0, 3.0]


async def test_only_future_issues(zines: Any, c: httpx.AsyncClient, server: Running) -> None:
    await steer(server, "issues", [issue("i9", 9, "Next", SOON)])
    tid = (
        await c.post("/plugins/kinds/zines/titles", json={"ref": "saga", "monitor": "future"})
    ).json()["id"]
    items = (await c.get(f"/plugins/titles/{tid}/items")).json()
    assert [(i["number"], i["monitored"]) for i in items] == [
        (1.0, False),
        (2.0, False),
        (9.0, True),
    ]


async def test_failures_are_said(zines: Any, c: httpx.AsyncClient, server: Running) -> None:
    await steer(server, "fail", {"search": True})
    r = await c.get("/plugins/kinds/zines/search", params={"q": "saga"})
    assert r.status_code == 502 and "the zine library is closed" in r.json()["detail"]
    assert (await c.get("/plugins/kinds/nope/search", params={"q": "x"})).status_code == 404


async def test_no_kinds_without_plugins(c: httpx.AsyncClient) -> None:
    assert (await c.get("/plugins/kinds")).json() == []


async def test_issues_on_the_calendar(zines: Any, c: httpx.AsyncClient) -> None:
    tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
    cal = (await c.get("/calendar", params={"start": "2012-03-01", "end": "2012-04-30"})).json()
    got = [(e["date"], e["kind"], e["media_kind"], e["name"], e["episode"], e["episode_name"])
           for e in cal if e["title_id"] == tid]  # fmt: skip
    assert got == [
        ("2012-03-14", "item", "zines", "Saga", 1, "Chapter One"),
        ("2012-04-11", "item", "zines", "Saga", 2, "Chapter Two"),
    ]


async def test_counts_in_the_titles_list(zines: Any, c: httpx.AsyncClient) -> None:
    tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
    [t] = [x for x in (await c.get("/titles")).json()["items"] if x["id"] == tid]
    assert t["items"] == {"items": 2, "monitored": 2, "acquired": 0, "missing": 2,
                          "asked_only": 0, "held": 0}  # fmt: skip
    assert t["episodes"] is None and t["albums"] is None


async def test_titles_are_read_again_daily(
    zines: Any, c: httpx.AsyncClient, server: Running
) -> None:
    """A newly announced issue appears without anyone pressing Refresh."""
    from fetchbox.plugin.titles import REFRESH_ALL

    tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
    scheds = {s["name"]: s for s in (await c.get("/automation/schedules")).json()}
    assert scheds[REFRESH_ALL]["interval_seconds"] == 24 * 3600
    await steer(server, "issues", [issue("i3", 3, "Chapter Three", SOON)])
    assert (await c.post(f"/automation/schedules/{REFRESH_ALL}/run")).status_code in (200, 202)

    async def three() -> bool:
        items = (await c.get(f"/plugins/titles/{tid}/items")).json()
        return [i["number"] for i in items] == [1.0, 2.0, 3.0]

    await until(three, within=10)
    items = (await c.get(f"/plugins/titles/{tid}/items")).json()
    assert items[-1]["monitored"] is True  # wanted, as the title's monitor setting says


async def test_searching_one_item(zines: Any, c: httpx.AsyncClient) -> None:
    """The item's own Search: only that one is searched for (released or not)."""
    tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
    items = (await c.get(f"/plugins/titles/{tid}/items")).json()
    r = await c.post(f"/plugins/titles/{tid}/search", json={"item_ids": [items[0]["id"]]})
    assert r.status_code == 200 and r.json()["searched"] == 1
    every = (await c.post(f"/plugins/titles/{tid}/search")).json()  # no body: all missing
    assert every["searched"] == 2


async def test_all_items_wanted_or_none(zines: Any, c: httpx.AsyncClient) -> None:
    """The "All issues" checkbox: every item at once, by the same rules as one."""
    tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
    r = await c.put(f"/plugins/titles/{tid}/monitored", json={"monitored": False})
    assert r.status_code == 200 and r.json() == {"changed": 2}
    items = (await c.get(f"/plugins/titles/{tid}/items")).json()
    assert [i["monitored"] for i in items] == [False, False]
    assert (await c.put(f"/plugins/titles/{tid}/monitored", json={"monitored": False})).json() == {
        "changed": 0}  # fmt: skip
    assert (await c.put(f"/plugins/titles/{tid}/monitored", json={"monitored": True})).json() == {
        "changed": 2}  # fmt: skip
    missing = await c.put("/plugins/titles/nope/monitored", json={"monitored": True})
    assert missing.status_code == 404


async def test_items_words_and_covers_and_other_pictures(
    zines: Any, c: httpx.AsyncClient, server: Running
) -> None:
    """Plugin API 1.5: an item's summary and cover show in its title's list; who made the
    title and facts about it under its name; the kind's other pictures and its items'
    covers are offered by Change picture."""
    four = issue("i4", 4, "Chapter Four", date(2012, 6, 1), overview="Prince Robot's trail.",
                 poster_url="https://img.example/4.jpg")  # fmt: skip
    await steer(server, "issues", [four])
    await steer(server, "title", "made")
    try:
        r = await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        t = (await c.get(f"/titles/{tid}")).json()  # who made it and facts, under its name
        assert (t["byline"], t["facts"]) == (
            "Brian K. Vaughan, Fiona Staples",
            ["Image", "66 issues"],
        )
        items = {i["number"]: i for i in (await c.get(f"/plugins/titles/{tid}/items")).json()}
        assert items[4.0]["overview"] == "Prince Robot's trail."
        assert items[4.0]["poster_url"] == "https://img.example/4.jpg"
        assert items[1.0]["overview"] is None and items[1.0]["poster_url"] is None
        pics = (await c.get(f"/titles/{tid}/pictures")).json()
        assert pics["automatic"] == "https://img.example/saga.jpg"
        assert [(o["url"], o["label"]) for o in pics["options"]] == [
            ("https://img.example/v.jpg", "Variant"),
            ("https://img.example/4.jpg", "#4 Chapter Four"),
        ]
        r = await c.put(f"/titles/{tid}/picture", json={"url": "https://img.example/4.jpg"})
        assert r.json()["poster_url"] == "https://img.example/4.jpg"
        assert (await c.post(f"/plugins/titles/{tid}/refresh")).status_code == 200
        assert (await c.get(f"/titles/{tid}")).json()["poster_url"] == "https://img.example/4.jpg"
    finally:
        pass


async def test_a_search_results_maker_and_facts(
    zines: Any, c: httpx.AsyncClient, server: Running
) -> None:
    """Plugin API 1.5: a search result's byline and facts, shown on its card."""
    await steer(server, "search", "facts")
    [hit] = (await c.get("/plugins/kinds/zines/search", params={"q": "saga"})).json()
    assert (hit["byline"], hit["facts"]) == ("Brian K. Vaughan", ["Image", "66 issues"])


async def test_a_plugin_kinds_title_in_the_background(zines: Any, c: httpx.AsyncClient) -> None:
    """As every kind's: checked at once, then added by a job (its source asked there)."""
    from tests.torrents import until

    r = await c.post("/plugins/kinds/zines/titles", params={"background": "true", "name": "Saga"},
                     json={"ref": "saga"})  # fmt: skip
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]

    async def done() -> bool:
        return (await c.get(f"/jobs/{job_id}")).json()["status"] == "succeeded"

    await until(done)
    tid = (await c.get(f"/jobs/{job_id}")).json()["result"]["title_id"]
    assert (await c.get(f"/titles/{tid}")).json()["name"] == "Saga"
    again = await c.post("/plugins/kinds/zines/titles", params={"background": "true"},
                         json={"ref": "saga"})  # fmt: skip
    assert again.status_code == 409
    none = await c.post("/plugins/kinds/nope/titles", params={"background": "true"},
                        json={"ref": "saga"})  # fmt: skip
    assert none.status_code == 404


async def test_a_kinds_own_popular_list(zines: Any, c: httpx.AsyncClient, server: Running) -> None:
    """Plugin API 1.5: popular() is the kind's list beside Most downloaded, by its name."""
    await rich(server)
    r = await c.post("/plugins/kinds/zines/titles", json={"ref": "saga", "monitor": "none"})
    tid = r.json()["id"]
    got = (await c.get("/trending/popular", params={"kind": "zines", "window": "day"})).json()
    assert (got["name"], got["source"]) == ("New this week", "Zine Vine")
    [item] = got["items"]
    assert item["hit"]["ref"] == "saga" and item["hit"]["byline"] == "Brian K. Vaughan"
    assert item["title_id"] == tid  # (already in the library: its page)
    assert await _calls(server, "popular") == ["day"]
    # a kind without one: none (Most downloaded only)
    await plain(server)
    got = (await c.get("/trending/popular", params={"kind": "zines", "window": "week"})).json()
    assert got["items"] == [] and got["name"] == ""


async def test_not_this_for_every_kind(zines: Any, c: httpx.AsyncClient, server: Running) -> None:
    """ "Not this? Choose the title" for a plugin kind's card (its search result) and for
    music's (an album, found on MusicBrainz by its name and artist), as for movies."""
    trending = server.app.state.trending
    hit = {"ref": "saga", "name": "Saga", "year": 2012, "poster_url": None,
           "byline": "Brian K. Vaughan", "facts": ["Image"]}  # fmt: skip
    r = await c.post("/trending/match", json={"kind": "zines", "key": "saga|", "hit": hit})
    assert r.status_code == 204, r.text
    found = (await trending.matches("zines", ["saga|"]))["saga|"]
    assert found["hit"]["ref"] == "saga" and found["chosen"] is True
    # none of these: not identified, kept
    await c.post("/trending/match", json={"kind": "zines", "key": "saga|"})
    assert not (await trending.matches("zines", ["saga|"])).get("saga|")

    from types import SimpleNamespace as N

    async def find_album(**kw: Any) -> Any:
        assert kw == {"title": "Dummy", "artist": "Portishead"}
        return (N(id="a1", name="Portishead", sort_name="Portishead", type="Group",
                  country="GB", disambiguation="", begin_year=1991),
                N(id="g1", title="Dummy", release_date=None))  # fmt: skip

    server.app.state.music.find_album = find_album
    album = {"title": "Dummy", "artist": "Portishead"}
    r = await c.post("/trending/match", json={"kind": "music", "key": "dummy|", "album": album})
    assert r.status_code == 204, r.text
    found = (await trending.matches("music", ["dummy|"]))["dummy|"]
    assert (found["artist"]["mbid"], found["album"]["mbid"]) == ("a1", "g1")


async def test_its_page_first_then_its_items(
    zines: Any, c: httpx.AsyncClient, server: Running
) -> None:
    """API 1.6: a kind's summary() opens its page at once; its items come right after."""
    await rich(server)
    r = await c.post("/plugins/kinds/zines/titles", params={"background": "true"},
                     json={"ref": "saga"})  # fmt: skip
    job_id = r.json()["job_id"]

    async def added() -> bool:
        return (await c.get(f"/jobs/{job_id}")).json()["status"] == "succeeded"

    await until(added)
    tid = (await c.get(f"/jobs/{job_id}")).json()["result"]["title_id"]

    async def items() -> bool:
        return len((await c.get(f"/plugins/titles/{tid}/items")).json()) == 2

    await until(items)  # (read by the refresh queued after it)


async def test_a_search_results_pictures_before_its_added(
    zines: Any, c: httpx.AsyncClient, server: Running
) -> None:
    """The Add dialog's slides (API 1.8): the kind's pictures(); else its title()'s other
    pictures and items' covers; none when it fails."""
    await steer(server, "issues", [issue("i9", 9, "Nine", date(2013, 1, 1),
                                         poster_url="https://img.example/9.jpg")])  # fmt: skip
    await steer(server, "title", "pictures")
    got = (await c.get("/plugins/kinds/zines/pictures", params={"ref": "saga"})).json()
    assert [(p["url"], p["label"]) for p in got] == [
        ("https://img.example/v.jpg", "Variant"),
        ("https://img.example/9.jpg", "#9 Nine"),
    ]
    await rich(server)
    await steer(server, "pictures", "quick")
    got = (await c.get("/plugins/kinds/zines/pictures", params={"ref": "saga"})).json()
    assert [p["url"] for p in got] == ["https://img.example/q.jpg"]
    await steer(server, "pictures", "broken")
    assert (await c.get("/plugins/kinds/zines/pictures", params={"ref": "saga"})).json() == []


async def test_a_kinds_own_explore(zines: Any, c: httpx.AsyncClient, server: Running) -> None:
    """Plugin API 1.9: explore() gives Explore's rows, genres and moods; browse() a tile's."""
    # a kind without explore(): none (its Popular list stays)
    got = (await c.get("/trending/shelves", params={"kind": "zines"})).json()
    assert got["available"] is False
    await rich(server)
    try:
        r = await c.post("/plugins/kinds/zines/titles", json={"ref": "z2", "monitor": "none"})
        tid = r.json()["id"]
        got = (await c.get("/trending/shelves", params={"kind": "zines"})).json()
        assert got["available"] and got["credit"] == "From Zine Vine" and not got["square"]
        [row] = got["rows"]  # (a row of fewer than 4: left out)
        assert row["name"] == "New this week" and len(row["items"]) == 5
        assert row["items"][1]["title_id"] == tid and row["items"][1]["hit"]["ref"] == "z2"
        assert got["hero"][0]["backdrop_url"] == "https://wide/1.jpg"
        assert [g["name"] for g in got["genres"]] == ["Art"]
        assert [m["mood"] for m in got["moods"]] == ["cozy"]  # (one without a mood: not one)
        await c.get("/trending/shelves", params={"kind": "zines"})
        assert await _calls(server) == ["explore"]  # (kept)
        tile = (
            await c.get("/trending/shelves/tile", params={"kind": "zines", "ref": "mood:cozy"})
        ).json()
        assert [i["name"] for i in tile] == ["Zine 2"] and tile[0]["title_id"] == tid
        assert (await _calls(server))[-1] == "mood:cozy#1"
        params = {"kind": "zines", "ref": "mood:cozy", "page": 2}
        await c.get("/trending/shelves/tile", params=params)
        assert (await _calls(server))[-1] == "mood:cozy#2"
    finally:
        pass


async def test_a_titles_series_related(zines: Any, c: httpx.AsyncClient, server: Running) -> None:
    """related() (API 1.10): a title's series, the title marked, the library's marked; by a
    search result's ref or a library title; none without it or when it fails."""
    assert (await c.get("/plugins/kinds/zines/related", params={"ref": "saga"})).json() == []
    await rich(server)
    try:
        got = (await c.get("/plugins/kinds/zines/related", params={"ref": "saga"})).json()
        assert [(h["ref"], h["this"], h["title_id"]) for h in got] == [
            ("saga", True, None), ("saga2", False, None)]  # fmt: skip
        assert [h["rating"] for h in got] == [8.4, None]
        tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
        got = (await c.get(f"/plugins/titles/{tid}/related")).json()
        assert [(h["ref"], h["this"], h["title_id"]) for h in got] == [
            ("saga", True, tid), ("saga2", False, None)]  # fmt: skip
        assert (await c.get("/plugins/titles/nope/related")).status_code == 404
        await steer(server, "fail", {"related": True})
        assert (await c.get("/plugins/kinds/zines/related", params={"ref": "saga"})).json() == []
    finally:
        pass
