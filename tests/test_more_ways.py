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


async def test_what_plex_has_is_had(c: httpx.AsyncClient, fakes: Fakes, server: Running) -> None:
    """Films on the media server count as had: never offered as missing, and a series you've
    started only on Plex shows too; a show on it isn't offered (it can't say which seasons)."""
    _dune_series(fakes)
    on_server: dict[str, set[str]] = {"movie": {f"tmdb://{DUNE}", "imdb://tt1160419"},
                                      "series": set()}  # fmt: skip

    async def plex(kind: str) -> tuple[str, set[str]]:
        return "Plex", on_server[kind]

    server.app.state.collections.on_server = plex

    async def found() -> list[dict[str, Any]]:
        got = (await c.get("/discovery/collections", params={"kind": "movie"})).json()
        return [] if got["reading"] else got["items"]

    # nothing in Fetchbox, Dune on Plex: the series shows, Dune not missing
    await until(found, within=15)
    got = (await c.get("/discovery/collections", params={"kind": "movie"})).json()
    [col] = got["items"]
    assert (col["have"], col["on_server"], col["total"], got["server"]) == (1, 1, 2, "Plex")
    assert [m["name"] for m in col["missing"]] == ["Dune: Part Two"]
    # Part Two on Plex too: all of it had, not offered
    on_server["movie"].add("tmdb://693134")
    assert (await c.get("/discovery/collections", params={"kind": "movie"})).json()["items"] == []
    # a show: offered until Plex has it
    r = await c.post("/titles", json={"kind": "series", "tmdb_id": SEVERANCE, "search": False,
                                      "monitor_mode": "first_season"})  # fmt: skip
    assert r.status_code == 201, r.text
    assert (
        len((await c.get("/discovery/collections", params={"kind": "series"})).json()["items"]) == 1
    )
    on_server["series"].add(f"tmdb://{SEVERANCE}")
    assert (await c.get("/discovery/collections", params={"kind": "series"})).json()["items"] == []

    # a media server that doesn't answer: counted as nothing, the row still there
    async def down(kind: str) -> tuple[str, set[str]]:
        raise httpx.ConnectError("down")

    server.app.state.collections.on_server = down
    r = await c.post("/titles", json={"kind": "movie", "tmdb_id": DUNE, "search": False})
    assert r.status_code == 201, r.text
    got = (await c.get("/discovery/collections", params={"kind": "movie"})).json()
    assert [(i["have"], i["on_server"]) for i in got["items"]] == [(1, 0)]
    assert got["server"] is None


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
                ("Amnesiac", date(2001, 6, 4), [], False),
                ("I Might Be Wrong", date(2001, 11, 12), ["Live"], False),
                ("Next One", date(2099, 1, 1), [], False)]  # fmt: skip
        ids, mbids = {}, {}
        for name, day, secondary, wanted in rows:
            a = Album(id=new_id(), title_id=t.id, mbid=new_id().ljust(36, "0")[:36],
                      name=name, kind="album", secondary_types=secondary, release_date=day,
                      meta={})  # fmt: skip
            s.add(a)
            await s.flush()
            w = WantedItem(id=new_id(), title_id=t.id, album_id=a.id, monitored=wanted,
                           state="missing")  # fmt: skip
            s.add(w)
            ids[name], mbids[name] = w.id, a.mbid
        await s.commit()
    [col] = (await c.get("/discovery/collections", params={"kind": "music"})).json()["items"]
    assert (col["name"], col["have"], col["total"]) == ("Radiohead", 1, 3)
    assert [(m["name"], m["year"], m["wanted_id"]) for m in col["missing"]] == [
        ("Kid A", 2000, ids["Kid A"]), ("Amnesiac", 2001, ids["Amnesiac"])]  # fmt: skip
    # (each with its MusicBrainz id: Add's dialog opens that very album)
    assert [m["mbid"] for m in col["missing"]] == [mbids["Kid A"], mbids["Amnesiac"]]

    # what Plex has is had: Kid A by its artist and name (however written), then Amnesiac by
    # its MusicBrainz id; all had: not offered
    from fetchbox.providers.media_servers import album_key

    on_plex = {album_key("radiohead", "Kid A [Collector's Edition]")}

    async def plex() -> tuple[str, set[str]]:
        return "Plex", on_plex

    server.app.state.collections.albums_on_server = plex
    got = (await c.get("/discovery/collections", params={"kind": "music"})).json()
    [col] = got["items"]
    assert (col["have"], col["on_server"], got["server"]) == (2, 1, "Plex")
    assert [m["name"] for m in col["missing"]] == ["Amnesiac"]
    on_plex.add(f"mbid://{mbids['Amnesiac']}")
    assert (await c.get("/discovery/collections", params={"kind": "music"})).json()["items"] == []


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


async def test_media_servers_list_their_albums() -> None:
    """Plex's and Jellyfin's albums, as their APIs give them: artist, name, MusicBrainz ids."""
    from fetchbox.providers.media_servers.jellyfin import JellyfinProvider, JellyfinSettings
    from fetchbox.providers.media_servers.plex import PlexProvider, PlexSettings

    def plex(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/library/sections":
            return httpx.Response(200, json={"MediaContainer": {"Directory": [
                {"key": "1", "title": "Films", "type": "movie"},
                {"key": "3", "title": "Music", "type": "artist"}]}})  # fmt: skip
        assert req.url.path == "/library/sections/3/all" and req.url.params["type"] == "9"
        return httpx.Response(200, json={"MediaContainer": {"Metadata": [
            {"type": "album", "title": "Kid A", "parentTitle": "Radiohead", "year": 2000,
             "Guid": [{"id": "mbid://0b6b4ba0-d36f-47bd-b4ea-6a5b91842d29"}]},
            {"type": "album", "title": "Gone", "parentTitle": "X", "deletedAt": 1}]}})  # fmt: skip

    p = PlexProvider(PlexSettings(url="http://plex:32400", token="t"),
                     transport=httpx.MockTransport(plex))  # fmt: skip
    try:
        [a] = await p.catalog_titles("album")
    finally:
        await p.aclose()
    assert (a.artist, a.name, a.year, a.library) == ("Radiohead", "Kid A", 2000, "Music")
    assert a.ids == ["mbid://0b6b4ba0-d36f-47bd-b4ea-6a5b91842d29"]

    def jf(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/Library/VirtualFolders":
            return httpx.Response(200, json=[
                {"Name": "Music", "ItemId": "m1", "CollectionType": "music"},
                {"Name": "Films", "ItemId": "f1", "CollectionType": "movies"}])  # fmt: skip
        assert req.url.params["IncludeItemTypes"] == "MusicAlbum"
        assert req.url.params["ParentId"] == "m1"
        return httpx.Response(200, json={"Items": [
            {"Name": "OK Computer", "AlbumArtist": "Radiohead", "ProductionYear": 1997,
             "ProviderIds": {"MusicBrainzReleaseGroup": "B1A9C0E9-D987-4042-AE91-78D6A3267D69",
                             "MusicBrainzAlbumArtist": "a74b1b7f"}},
            {"Name": "Untagged", "AlbumArtists": [{"Name": "Someone"}]}]})  # fmt: skip

    j = JellyfinProvider(JellyfinSettings(url="http://jellyfin:8096", api_key="k"),
                         transport=httpx.MockTransport(jf))  # fmt: skip
    try:
        got = await j.catalog_titles("album")
    finally:
        await j.aclose()
    assert [(x.artist, x.name, x.ids) for x in got] == [
        ("Radiohead", "OK Computer", ["mbid://b1a9c0e9-d987-4042-ae91-78d6a3267d69"]),
        ("Someone", "Untagged", [])]  # fmt: skip


async def test_albums_of_every_media_server(server: Running) -> None:
    """Every enabled server's albums, as keys (MusicBrainz ids and artist|name); one that
    fails adds nothing, a turned-off one isn't asked."""
    from types import SimpleNamespace

    from fetchbox.providers.media_servers import CatalogTitle, album_key

    svc = server.app.state.integrations
    kid_a = CatalogTitle(name="Kid A", artist="Radiohead", ids=["mbid://abc"])

    class Server:
        def __init__(self, albums: list[CatalogTitle] | None) -> None:
            self.albums = albums

        async def catalog_titles(self, kind: str) -> list[CatalogTitle]:
            assert kind == "album"
            if self.albums is None:
                raise httpx.ConnectError("down")
            return self.albums

        async def aclose(self) -> None:
            pass

    rows = [SimpleNamespace(enabled=True, kind="plex", name="Den", albums=[kid_a]),
            SimpleNamespace(enabled=True, kind="jellyfin", name="Box", albums=None),
            SimpleNamespace(enabled=False, kind="emby", name="Off", albums=[
                CatalogTitle(name="Nope", artist="X")])]  # fmt: skip

    async def every() -> list[Any]:
        return rows

    svc.all, svc._provider = every, lambda row: Server(row.albums)
    app, keys = await svc.albums()
    assert app == "Plex"
    assert keys == {"mbid://abc", album_key("Radiohead", "Kid A")}
