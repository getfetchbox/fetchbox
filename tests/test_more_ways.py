"""More ways to get what you want: follow a person (their new and upcoming work in a role,
not their whole past), follow a film series from its row, complete your collections (film
series, a show's seasons, an artist's albums), the weekly digest, and which program last
used an API key (an AI assistant's connection)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import httpx

from fetchbox.core.db import utcnow
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.torrents import until

DUNE, SEVERANCE = 438631, 95396
NOLAN = 525
ODYSSEY = {"id": 1061474, "title": "The Odyssey", "release_date": "2026-07-17",
           "media_type": "movie", "department": "Directing", "job": "Director"}  # fmt: skip
NEXT = {"id": 1100000, "title": "Untitled Nolan", "release_date": "", "media_type": "movie",
        "department": "Directing", "job": "Director"}  # fmt: skip
MEMENTO = {"id": 77, "title": "Memento", "release_date": "2000-10-11", "media_type": "movie",
           "department": "Directing", "job": "Director"}  # fmt: skip


def _nolan(fakes: Fakes) -> None:
    fakes.tmdb.person_pages[NOLAN] = {"name": "Christopher Nolan",
                                      "known_for_department": "Directing"}  # fmt: skip
    fakes.tmdb.credits[NOLAN] = {
        "crew": [ODYSSEY, NEXT, MEMENTO],
        "cast": [{"id": 5, "title": "Some Cameo", "release_date": "2026-01-01",
                  "media_type": "movie", "character": "Himself"}],
    }  # fmt: skip


async def test_following_a_person(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    """Their new and upcoming work in the role (what they're known for when none is said)
    comes in like a followed list's; their old films don't."""
    _nolan(fakes)
    await c.patch("/system/config", json={"watchlist": {"ask_first": True}})
    url = f"https://www.themoviedb.org/person/{NOLAN}-christopher-nolan"
    r = await c.post("/watchlist/lists", json={"url": url})
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["kind"], row["ref"], row["name"]) == (
        "tmdb_person", f"{NOLAN}:", "Christopher Nolan (directing)")  # fmt: skip
    await server.app.state.watchlist._last_list_task
    items = {i["tmdb_id"]: i for i in (await c.get("/watchlist/items")).json()}
    assert set(items) == {ODYSSEY["id"], NEXT["id"]}  # (not Memento: 2000; no cameo)
    assert all(i["state"] == "waiting" for i in items.values())
    # the same person in another role is another follow; an unknown role is refused
    r = await c.post("/watchlist/lists",
                     json={"url": f"https://www.themoviedb.org/person/{NOLAN}#acting"})  # fmt: skip
    assert r.status_code == 201 and r.json()["ref"] == f"{NOLAN}:acting"
    bad = await c.post("/watchlist/lists", json={"url": url.split("-")[0] + "#juggling"})
    assert bad.status_code == 422 and "directing, writing, acting" in bad.json()["detail"]


def _dune_series(fakes: Fakes) -> None:
    fakes.tmdb.movies[DUNE]["belongs_to_collection"] = {"id": 726871, "name": "Dune Collection"}
    fakes.tmdb.collections[726871] = {"name": "Dune Collection", "parts": [
        {"id": DUNE, "title": "Dune", "release_date": "2021-09-15", "poster_path": "/d.jpg"},
        {"id": 693134, "title": "Dune: Part Two", "release_date": "2024-02-27",
         "poster_path": "/d2.jpg"},
        {"id": 1170608, "title": "Dune: Part Three", "release_date": "2027-12-17"},
    ]}  # fmt: skip


async def test_complete_a_film_series(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    """A film series you have some of: what's out you don't have (not what isn't out yet),
    found in the background (said while it's at it), and followable from its row."""
    _dune_series(fakes)
    r = await c.post("/titles", json={"kind": "movie", "tmdb_id": DUNE, "search": False})
    assert r.status_code == 201, r.text

    async def found() -> bool:
        got = (await c.get("/discovery/collections", params={"kind": "movie"})).json()
        return not got["reading"] and bool(got["items"])

    await until(found, within=15)
    [col] = (await c.get("/discovery/collections", params={"kind": "movie"})).json()["items"]
    assert (col["name"], col["have"], col["total"], col["collection_id"]) == (
        "Dune Collection", 1, 2, 726871)  # fmt: skip
    assert [(m["name"], m["tmdb_id"]) for m in col["missing"]] == [("Dune: Part Two", 693134)]
    # its row says which collection it is (to follow it)
    rel = (await c.get("/discovery/related", params={"tmdb_id": DUNE, "kind": "movie"})).json()
    assert rel["collection_id"] == 726871
    # all of it here: not offered any more
    fakes.tmdb.movies.setdefault(693134, {**fakes.tmdb.movies[DUNE], "id": 693134,
                                          "title": "Dune: Part Two"})  # fmt: skip
    r = await c.post("/titles", json={"kind": "movie", "tmdb_id": 693134, "search": False})
    assert r.status_code == 201, r.text
    got = (await c.get("/discovery/collections", params={"kind": "movie"})).json()
    assert got["items"] == [] or all(i["collection_id"] != 726871 for i in got["items"])


async def test_complete_a_show(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    """A show's seasons out that you don't have."""
    r = await c.post("/titles", json={"kind": "series", "tmdb_id": SEVERANCE, "search": False,
                                      "monitor_mode": "first_season"})  # fmt: skip
    assert r.status_code == 201, r.text
    [col] = (await c.get("/discovery/collections", params={"kind": "series"})).json()["items"]
    assert (col["name"], col["have"], col["total"]) == ("Severance", 1, 2)
    assert [(m["name"], m["season"]) for m in col["missing"]] == [("Season 2", 2)]
    tid = col["title_id"]
    r = await c.patch(f"/titles/{tid}/seasons/2", json={"monitored": True})
    assert r.status_code == 200, r.text
    assert (await c.get("/discovery/collections", params={"kind": "series"})).json()["items"] == []


async def test_complete_an_artist(c: httpx.AsyncClient, server: Running) -> None:
    """An artist's released studio albums you don't have (not live ones or compilations, not
    what isn't out yet)."""
    from datetime import date

    from sqlalchemy import select

    from fetchbox.core.ids import new_id
    from fetchbox.modules.media.models import Album, Title, WantedItem
    from fetchbox.modules.profiles.models import QualityProfile

    async with server.app.state.fb.db.sessionmaker() as s:
        profile = await s.scalar(select(QualityProfile.id).where(QualityProfile.media == "music"))
        t = Title(id=new_id(), kind="music", name="Radiohead", sort_name="radiohead",
                  mbid="a74b1b7f-71a5-4011-9441-d0b5e4122711", profile_id=profile)  # fmt: skip
        s.add(t)
        await s.flush()
        rows = [("OK Computer", date(1997, 5, 21), [], True),
                ("Kid A", date(2000, 10, 2), [], False),
                ("I Might Be Wrong", date(2001, 11, 12), ["Live"], False),
                ("Next One", date(2099, 1, 1), [], False)]  # fmt: skip
        ids = {}
        for name, day, secondary, wanted in rows:
            a = Album(id=new_id(), title_id=t.id, mbid=new_id().ljust(36, "0")[:36],
                      name=name, kind="album", secondary_types=secondary, release_date=day,
                      meta={})  # fmt: skip
            s.add(a)
            await s.flush()
            w = WantedItem(id=new_id(), title_id=t.id, album_id=a.id, monitored=wanted,
                           state="missing")  # fmt: skip
            s.add(w)
            ids[name] = w.id
        await s.commit()
    [col] = (await c.get("/discovery/collections", params={"kind": "music"})).json()["items"]
    assert (col["name"], col["have"], col["total"]) == ("Radiohead", 1, 2)
    assert [(m["name"], m["year"], m["wanted_id"]) for m in col["missing"]] == [
        ("Kid A", 2000, ids["Kid A"])]  # fmt: skip


async def test_the_weekly_digest(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    """What arrived in the past week, as one message to the targets that chose it; a week
    with nothing to say sends nothing."""
    from fetchbox.modules.media.models import HistoryEvent
    from fetchbox.modules.notifications.digest import DIGEST_JOB, compose

    db = server.app.state.fb.db
    assert await compose(db) is None  # (nothing yet)
    kinds = (await c.get("/notifications/kinds")).json()
    events = (await c.get("/notifications/events")).json() if isinstance(kinds, list) else kinds
    assert "digest.weekly" in str(events) or "digest.weekly" in str(kinds)
    tid = (
        await c.post("/titles", json={"kind": "movie", "tmdb_id": DUNE, "search": False})
    ).json()["id"]
    async with db.sessionmaker() as s:
        s.add(HistoryEvent(title_id=tid, type="imported", data={"path": "Dune.mkv"},
                           created_at=utcnow() - timedelta(days=2)))  # fmt: skip
        s.add(
            HistoryEvent(
                title_id=tid, type="imported", data={}, created_at=utcnow() - timedelta(days=20)
            )
        )  # (last month: not)
        await s.commit()
    said = await compose(db)
    assert said is not None and said[0] == "Your week in Fetchbox"
    assert "Arrived (1): Dune" in said[1]
    # the schedule sends it as the event
    heard: list[dict[str, Any]] = []

    @server.app.state.fb.bus.on("digest.weekly")
    async def got(ev: Any) -> None:
        heard.append(dict(ev.data))

    scheds = {x["name"] for x in (await c.get("/automation/schedules")).json()}
    assert DIGEST_JOB in scheds
    assert (await c.post(f"/automation/schedules/{DIGEST_JOB}/run")).status_code in (200, 202)

    async def sent() -> bool:
        return bool(heard)

    await until(sent, within=10)
    assert "Arrived (1): Dune" in heard[0]["body"]
    server.app.state.fb.bus.off(got)


async def test_an_assistant_connecting_is_seen(c: httpx.AsyncClient, server: Running) -> None:
    """The program that last used a key (its User-Agent): fetchbox-mcp's, for Settings to say
    an assistant connected."""
    made = (await c.post("/auth/keys", json={"name": "AI assistant", "scopes": ["*"]})).json()
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://fetchbox/api/v1") as mcp:
        headers = {"Authorization": f"Bearer {made['key']}", "User-Agent": "fetchbox-mcp/0.5.0"}
        r = await mcp.get("/system/status", headers=headers)
        assert r.status_code == 200

    async def seen() -> bool:
        keys = {k["id"]: k for k in (await c.get("/auth/keys")).json()}
        return keys[made["id"]].get("last_used_by") == "fetchbox-mcp/0.5.0"

    await until(seen, within=10)
    await asyncio.sleep(0)


async def test_an_assistant_completes_and_follows(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    from tests.test_mcp import _key
    from tests.test_mcp_general import _assistant, _call

    _dune_series(fakes)
    _nolan(fakes)
    await c.post("/titles", json={"kind": "movie", "tmdb_id": DUNE, "search": False})
    async with _assistant(server, await _key(c, ["*"])) as a:

        async def found() -> bool:
            err, got = await _call(a, "complete_collections", kind="movie")
            return not err and bool(got["collections"])

        await until(found, within=15)
        err, got = await _call(a, "complete_collections", kind="movie")
        [col] = got["collections"]
        assert col["have"] == "1 of 2" and col["missing"][0]["tmdb_id"] == 693134
        err, f = await _call(a, "follow_person", person_id=NOLAN, role="directing")
        assert not err and f["following"] == "Christopher Nolan (directing)", f
        err, f = await _call(a, "follow_series", collection_id=726871)
        assert not err and f["following"] == "Dune Collection", f
