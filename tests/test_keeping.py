"""Keeping a title only for a while: until it's watched (a movie; a show's episodes each on
their own) or for some days. Told a day before (with whether it's still sharing); Extend
and Keep for good; then its files deleted to the recycle folder, no longer wanted, the
title staying."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from fetchbox.core.db import utcnow
from fetchbox.modules.media.models import ItemKeep, WantedItem
from tests.conftest import Running
from tests.pipeline import Fakes, standard_hd
from tests.test_adding import _done

DUNE, SEVERANCE = 438631, 95396


@pytest.fixture
def told(server: Running) -> list[tuple[list[str], str, str]]:
    said: list[tuple[list[str], str, str]] = []

    async def notify(users: list[str], kind: str, text: str, **_kw: Any) -> None:
        said.append((users, kind, text))

    server.app.state.keeping.notify = notify

    async def media_server() -> tuple[str, str]:  # (Plex is connected)
        return "plex", "Plex"

    server.app.state.integrations.media_server = media_server
    return said


class Watching:
    """What the media servers say has been watched (by anyone: the admin isn't linked)."""

    def __init__(self, server: Running) -> None:
        self.movie: datetime | None = None
        self.episodes: dict[str, datetime] = {}
        integrations = server.app.state.integrations

        async def last_watched(kind: str, *_a: Any, **_k: Any) -> datetime | None:
            return self.movie

        async def watched_episodes(*_a: Any, **_k: Any) -> dict[str, datetime]:
            return dict(self.episodes)

        integrations.last_watched = last_watched
        integrations.watched_episodes = watched_episodes


async def _file(server: Running, kind: str, wanted: list[str], name: str) -> Path:
    """A file in the kind's library folder for these items, which are then acquired."""
    from fetchbox.modules.library.models import MediaFile, MediaFileItem

    dest = await server.app.state.storage.default_destination(kind)
    path = Path(dest.path) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    async with server.app.state.fb.db.sessionmaker() as s:
        mf = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id, relative_path=name,
                       size=1, quality={"name": "WEBDL-1080p"}, original_name=name)  # fmt: skip
        s.add(mf)
        await s.flush()
        s.add_all([MediaFileItem(media_file_id=mf.id, wanted_item_id=w) for w in wanted])
        await s.execute(
            update(WantedItem).where(WantedItem.id.in_(wanted)).values(state="acquired")
        )
        await s.commit()
    return path


async def _due(server: Running, wanted: list[str], when: datetime) -> None:
    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(
            update(ItemKeep).where(ItemKeep.wanted_item_id.in_(wanted)).values(expires_at=when)
        )
        await s.commit()


async def _movie(c: httpx.AsyncClient, **keep: Any) -> dict[str, Any]:
    body = {"kind": "movie", "tmdb_id": DUNE, "profile_id": await standard_hd(c), "search": False,
            **({"keep": keep} if keep else {})}  # fmt: skip
    r = await c.post("/titles", json=body)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_a_movie_kept_until_its_watched(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    # (Settings > Library: "Keep it in the library, not monitored"; removing it is below)
    r = await c.patch("/system/config", json={"storage": {"keep_remove_when_deleted": False}})
    assert r.status_code == 200, r.text
    watching = Watching(server)
    t = await _movie(c, mode="watched")
    keep = (await c.get(f"/titles/{t['id']}/keep")).json()
    assert (keep["mode"], keep["grace_days"], keep["items"]) == ("watched", 2, [])
    [w] = [x["id"] for x in (await c.get("/wanted", params={"title_id": t["id"]})).json()["items"]]
    path = await _file(server, "movie", [w], "Dune (2021)/Dune.mkv")
    svc = server.app.state.keeping
    assert (await svc.tick())["arrived"] == 1
    [item] = (await c.get(f"/titles/{t['id']}/keep")).json()["items"]
    assert item["expires_at"] is None and item["watched_at"] is None  # (not watched yet)
    # watched: deleted two days later (Settings > Library)
    seen = utcnow() - timedelta(hours=1)
    watching.movie = seen
    assert (await svc.tick())["watched"] == 1
    [item] = (await c.get(f"/titles/{t['id']}/keep")).json()["items"]
    expires = datetime.fromisoformat(item["expires_at"])
    assert abs((expires - (seen + timedelta(days=2))).total_seconds()) < 2
    assert [x["title_id"] for x in (await c.get("/keep/leaving")).json()] == [t["id"]]
    # a day before: told, once
    await _due(server, [w], utcnow() + timedelta(hours=12))
    assert (await svc.tick())["warned"] == 1
    assert (await svc.tick())["warned"] == 0
    assert told[-1][1:] == ("keep_leaving", "Dune will be deleted tomorrow, from Plex too")
    # Extend: two days more, told again when that's near
    out = (await c.post(f"/titles/{t['id']}/keep/extend", json={"days": 2})).json()
    [item] = out["items"]
    assert item["warned_at"] is None
    assert datetime.fromisoformat(item["expires_at"]) > utcnow() + timedelta(days=2)
    # time up: its file to the recycle folder, no longer wanted; the title stays; the media
    # servers rescan its folder (Plex drops it)
    deleted = server.app.state.fb.bus.subscribe("file.deleted")
    await _due(server, [w], utcnow() - timedelta(minutes=1))
    assert (await svc.tick())["deleted"] == 1
    event = deleted.queue.get_nowait()
    assert event.data["from_disk"] and event.data["folders"] == [str(path.parent)]
    assert not path.exists()
    assert not path.parent.exists(), "its folder, left empty, goes too"
    assert any(p.name == "Dune.mkv" for p in Path(path.parents[1]).rglob("*.mkv")), "recycled"
    [item] = (await c.get(f"/titles/{t['id']}/keep")).json()["items"]
    assert item["deleted_at"] is not None
    got = (await c.get("/wanted", params={"title_id": t["id"]})).json()["items"][0]
    assert (got["monitored"], got["state"]) == (False, "missing")  # (not here, not wanted)
    assert (await c.get(f"/titles/{t['id']}")).status_code == 200  # (the title stays)
    assert (await c.get(f"/titles/{t['id']}/files")).json() == []
    assert told[-1][1:] == ("keep_deleted", "Dune was deleted (not kept); its files are in the "
                                             "recycle folder, and Plex drops it")  # fmt: skip
    assert (await c.get("/keep/leaving")).json() == []
    assert (await c.get("/keep/not-kept")).json() == [{"title_id": t["id"], "watched": True}]
    assert (await svc.tick())["deleted"] == 0  # (once)
    # wanted again and downloaded again: not "not kept" any more, followed afresh
    watching.movie = None
    await _file(server, "movie", [w], "Dune (2021)/Dune.again.mkv")
    await svc.tick()
    assert (await c.get("/keep/not-kept")).json() == []
    [item] = (await c.get(f"/titles/{t['id']}/keep")).json()["items"]
    assert item["deleted_at"] is None and item["watched_at"] is None


async def test_a_shows_episodes_each_on_their_own(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    watching = Watching(server)
    body = {"kind": "series", "tmdb_id": SEVERANCE, "monitor_mode": "all", "search": False,
            "profile_id": await standard_hd(c), "keep": {"mode": "watched"}}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    eps = (await c.get(f"/titles/{t['id']}/episodes")).json()[0]["episodes"]
    e1, e2, e5, e6 = (eps[n]["wanted"]["id"] for n in (0, 1, 4, 5))
    one = await _file(server, "series", [e1], "Severance/S01E01.mkv")
    two = await _file(server, "series", [e2], "Severance/S01E02.mkv")
    double = await _file(server, "series", [e5, e6], "Severance/S01E05E06.mkv")
    svc = server.app.state.keeping
    assert (await svc.tick())["arrived"] == 4
    # E01 and E05 watched: only those are on their way
    watching.episodes = {"1:1": utcnow() - timedelta(days=3), "1:5": utcnow() - timedelta(days=3)}
    assert (await svc.tick())["watched"] == 2
    assert told[-1][1] == "keep_deleted" and "2 episodes of Severance" in told[-1][2]
    assert not one.exists() and two.exists()
    assert double.exists()  # (E06, in the same file, isn't watched: it stays)
    items = {
        i["wanted_item_id"]: i for i in (await c.get(f"/titles/{t['id']}/keep")).json()["items"]
    }
    assert items[e1]["deleted_at"] and items[e5]["deleted_at"]
    assert items[e2]["deleted_at"] is None and items[e6]["deleted_at"] is None
    assert (await c.get("/keep/not-kept")).json() == []  # (episodes still here)
    # E06 watched too: the double episode's file goes with it
    watching.episodes["1:6"] = utcnow() - timedelta(days=3)
    await svc.tick()
    assert not double.exists() and two.exists()
    assert told[-1][2].startswith("Severance S01E06 was deleted")


async def test_a_kept_movie_is_removed_once_deleted(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    """By default (Settings > Library) a movie whose time is up goes from the library too:
    its files to the recycle folder, and the title removed."""
    assert (await c.get("/system/config")).json()["config"]["storage"]["keep_remove_when_deleted"]
    t = await _movie(c, mode="days", days=7)
    [w] = [x["id"] for x in (await c.get("/wanted", params={"title_id": t["id"]})).json()["items"]]
    path = await _file(server, "movie", [w], "Dune (2021)/Dune.mkv")
    svc = server.app.state.keeping
    await svc.tick()
    await _due(server, [w], utcnow() - timedelta(minutes=1))
    assert (await svc.tick())["deleted"] == 1
    assert not path.exists()
    assert any(p.name == "Dune.mkv" for p in Path(path.parents[1]).rglob("*.mkv")), "recycled"
    assert (await c.get(f"/titles/{t['id']}")).status_code == 404  # (removed)
    said = ("Dune was deleted (not kept) and removed from your library; its files are in the "
            "recycle folder, and Plex drops it")  # fmt: skip
    assert told[-1][1:] == ("keep_deleted", said)
    assert (await c.get("/keep/not-kept")).json() == []
    assert (await svc.tick())["deleted"] == 0
    # Delete now (on its page) leaves it in the library: the page you're on stays
    t = await _movie(c, mode="days", days=30)
    [w] = [x["id"] for x in (await c.get("/wanted", params={"title_id": t["id"]})).json()["items"]]
    await _file(server, "movie", [w], "Dune (2021)/Dune.mkv")
    await svc.tick()
    await c.post(f"/titles/{t['id']}/keep/delete", json={})
    assert (await c.get(f"/titles/{t['id']}")).status_code == 200


async def test_an_ended_show_is_removed_once_nothing_is_left(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    """A show is removed only when it has ended and nothing of it is left (none here, none
    wanted); one still running stays, for its new episodes."""
    from fetchbox.modules.media.models import Title

    body = {"kind": "series", "tmdb_id": SEVERANCE, "monitor_mode": "all", "search": False,
            "profile_id": await standard_hd(c), "keep": {"mode": "days", "days": 7}}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    eps = (await c.get(f"/titles/{t['id']}/episodes")).json()[0]["episodes"]
    e1 = eps[0]["wanted"]["id"]
    others = [e["wanted"]["id"] for e in eps[1:]]
    await _file(server, "series", [e1], "Severance/S01E01.mkv")
    svc = server.app.state.keeping
    await svc.tick()
    # still running (and other episodes wanted): the show stays
    await _due(server, [e1], utcnow() - timedelta(minutes=1))
    assert (await svc.tick())["deleted"] == 1
    assert (await c.get(f"/titles/{t['id']}")).status_code == 200
    # ended, and nothing else wanted: its last episode going takes the show with it
    e2 = others[0]
    await _file(server, "series", [e2], "Severance/S01E02.mkv")
    async with server.app.state.fb.db.sessionmaker() as s:
        row = await s.get(Title, t["id"])
        row.meta = {**(row.meta or {}), "ended": True}
        await s.execute(  # (every other episode, every season: not wanted)
            update(WantedItem)
            .where(WantedItem.title_id == t["id"], WantedItem.id.not_in([e1, e2]))
            .values(monitored=False)
        )
        await s.commit()
    await svc.tick()
    await _due(server, [e2], utcnow() - timedelta(minutes=1))
    assert (await svc.tick())["deleted"] == 1
    assert (await c.get(f"/titles/{t['id']}")).status_code == 404
    assert "removed from your library" in told[-1][2]


async def test_kept_for_days_and_changed_on_its_page(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    t = await _movie(c)
    assert (await c.get(f"/titles/{t['id']}/keep")).json()["mode"] == "forever"
    [w] = [x["id"] for x in (await c.get("/wanted", params={"title_id": t["id"]})).json()["items"]]
    path = await _file(server, "movie", [w], "Dune (2021)/Dune.mkv")
    svc = server.app.state.keeping
    await svc.tick()
    assert (await c.get(f"/titles/{t['id']}/keep")).json()["items"] == []  # (kept for good)
    # for 7 days, from when it arrived (it arrives on the next look)
    r = await c.put(f"/titles/{t['id']}/keep", json={"mode": "days", "days": 7})
    assert r.status_code == 200, r.text
    await svc.tick()
    [item] = (await c.get(f"/titles/{t['id']}/keep")).json()["items"]
    arrived = datetime.fromisoformat(item["arrived_at"])
    assert datetime.fromisoformat(item["expires_at"]) == arrived + timedelta(days=7)
    # Keep for good: nothing on its way any more
    assert (await c.put(f"/titles/{t['id']}/keep", json={"mode": "forever"})).status_code == 200
    assert (await c.get(f"/titles/{t['id']}/keep")).json()["items"] == []
    r = await c.post(f"/titles/{t['id']}/keep/delete", json={})
    assert r.status_code == 409  # (kept for good: Delete now isn't for it)
    # Delete now
    await c.put(f"/titles/{t['id']}/keep", json={"mode": "days", "days": 30})
    await svc.tick()
    out = (await c.post(f"/titles/{t['id']}/keep/delete", json={})).json()
    assert out["items"][0]["deleted_at"] and not path.exists()
    # what can't be
    bad = await c.put(f"/titles/{t['id']}/keep", json={"mode": "days"})
    assert bad.status_code == 422
    assert (await c.put(f"/titles/{t['id']}/keep", json={"mode": "soon"})).status_code == 422
    assert (await c.put("/titles/nope/keep", json={"mode": "forever"})).status_code == 404


async def test_until_watched_is_for_movies_and_shows(server: Running) -> None:
    from fetchbox.core.errors import ProblemError
    from fetchbox.core.events import Actor

    svc = server.app.state.keeping

    class Comic:
        id, kind, name = "t1", "comics", "Saga"

    async def get_title(_id: str) -> Any:
        return Comic()

    svc.media = type("M", (), {"get_title": staticmethod(get_title)})()
    with pytest.raises(ProblemError) as err:
        await svc.choose("t1", "watched", None, user_id=None, actor=Actor(type="system", id="t"))
    assert "only movies and shows" in str(err.value.problem.errors)


async def test_until_watched_needs_a_media_server(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """No media server connected: nothing could say it was watched, so "until watched"
    isn't taken (not when adding, nothing added; not on its page), and says why."""
    assert (await c.get("/keep/watching")).json() == {"app": ""}
    before = len((await c.get("/titles")).json()["items"])
    body = {"kind": "movie", "tmdb_id": DUNE, "profile_id": await standard_hd(c), "search": False,
            "keep": {"mode": "watched"}}  # fmt: skip
    r = await c.post("/titles", json=body)
    assert r.status_code == 422, r.text
    assert "needs a media server" in r.text
    assert len((await c.get("/titles")).json()["items"]) == before  # (not added)
    t = await _movie(c)
    r = await c.put(f"/titles/{t['id']}/keep", json={"mode": "watched"})
    assert r.status_code == 422 and "Settings > Media servers" in r.text
    got = (await c.get(f"/titles/{t['id']}/keep")).json()
    assert got["mode"] == "forever" and got["watch_app"] == ""
    # for some days needs none
    r = await c.put(f"/titles/{t['id']}/keep", json={"mode": "days", "days": 7})
    assert r.status_code == 200


async def test_until_watched_stays_when_the_media_server_goes(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    """Chosen while one was connected, then it's gone: still until watched (waiting for
    one to say so: nothing is deleted meanwhile), and choosing it again is fine."""
    assert (await c.get("/keep/watching")).json() == {"app": "Plex"}
    t = await _movie(c, mode="watched")
    assert (await c.get(f"/titles/{t['id']}/keep")).json()["watch_app"] == "Plex"

    async def none() -> tuple[str, str]:
        return "", ""

    server.app.state.integrations.media_server = none
    got = (await c.get(f"/titles/{t['id']}/keep")).json()
    assert got["mode"] == "watched" and got["watch_app"] == ""
    assert (await c.put(f"/titles/{t['id']}/keep", json={"mode": "watched"})).status_code == 200


async def test_kept_until_watched_when_added_in_the_background(
    c: httpx.AsyncClient, fakes: Fakes, told: list[Any]
) -> None:
    body = {"kind": "movie", "tmdb_id": DUNE, "profile_id": await standard_hd(c), "search": False,
            "keep": {"mode": "watched"}}  # fmt: skip
    r = await c.post("/titles", params={"background": "true"}, json=body)
    assert r.status_code == 202, r.text
    job = await _done(c, r.json()["job_id"])
    tid = job["result"]["title_id"]
    assert (await c.get(f"/titles/{tid}/keep")).json()["mode"] == "watched"


async def test_a_warning_says_its_still_sharing(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    svc = server.app.state.keeping
    t = await _movie(c, mode="days", days=7)
    [w] = [x["id"] for x in (await c.get("/wanted", params={"title_id": t["id"]})).json()["items"]]
    await _file(server, "movie", [w], "Dune (2021)/Dune.mkv")
    await svc.tick()

    class Seeding:
        ratio = 0.6

    async def sharing(_ids: list[str]) -> list[Any]:
        return [Seeding()]

    svc._sharing = sharing
    await _due(server, [w], utcnow() + timedelta(hours=6))
    await svc.tick()
    assert told[-1][2] == (
        "Dune will be deleted tomorrow, from Plex too; it's still sharing (ratio 0.6): "
        "deleting stops that"
    )


async def test_plex_says_which_episodes_were_watched() -> None:
    from urllib.parse import quote

    from fetchbox.providers.media_servers import MediaLink
    from fetchbox.providers.media_servers.plex import PlexProvider, PlexSettings

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/accounts":
            return httpx.Response(200, json={"MediaContainer": {"Account": [
                {"id": 1, "name": "Owner"}, {"id": 7, "name": "Sam"}]}})  # fmt: skip
        assert req.url.path == "/status/sessions/history/all"
        rows = [  # (Sam's own, when asked for them; everyone's otherwise)
            {"ratingKey": "101", "grandparentRatingKey": "100", "viewedAt": 1_700_000_000},
            {"ratingKey": "101", "grandparentRatingKey": "100", "viewedAt": 1_700_100_000},
            {"ratingKey": "999", "grandparentRatingKey": "900", "viewedAt": 1_700_000_000},
        ]
        if req.url.params.get("accountID") != "7":
            rows.append({"ratingKey": "102", "grandparentRatingKey": "100",
                         "viewedAt": 1_700_200_000})  # fmt: skip
        return httpx.Response(200, json={"MediaContainer": {"Metadata": rows}})

    def page(key: str) -> str:
        meta = quote(f"/library/metadata/{key}", safe="")
        return f"https://app.plex.tv/desktop/#!/server/x/details?key={meta}"

    p = PlexProvider(PlexSettings(url="http://plex", token="t"),
                     transport=httpx.MockTransport(handler))  # fmt: skip
    link = MediaLink(url=page("100"), episodes={"1:1": page("101"), "1:2": page("102")})
    try:
        sams = await p.watched_episodes(link, "7", "Sam")
        assert list(sams) == ["1:1"] and sams["1:1"].timestamp() == 1_700_100_000  # (the latest)
        assert sorted(await p.watched_episodes(link)) == ["1:1", "1:2"]
        assert await p.watched_episodes(link, "9", "Nobody") == {}
    finally:
        await p.aclose()


async def test_jellyfin_says_which_episodes_were_watched() -> None:
    from fetchbox.providers.media_servers import MediaLink
    from fetchbox.providers.media_servers.jellyfin import JellyfinProvider, JellyfinSettings

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/Users":
            return httpx.Response(200, json=[{"Id": "u1"}, {"Id": "u2"}])
        assert req.url.path == "/Shows/abc/Episodes"
        played = req.url.params["UserId"] == "u1"
        return httpx.Response(200, json={"Items": [
            {"ParentIndexNumber": 1, "IndexNumber": 1,
             "UserData": {"Played": played, "LastPlayedDate": "2026-12-01T20:15:30.1234567Z"}},
            {"ParentIndexNumber": 1, "IndexNumber": 2, "UserData": {"Played": False}},
        ]})  # fmt: skip

    p = JellyfinProvider(JellyfinSettings(url="http://jf", api_key="k"),
                         transport=httpx.MockTransport(handler))  # fmt: skip
    link = MediaLink(
        url="http://jf/web/index.html#!/details?id=abc", episodes={"1:1": "x", "1:2": "y"}
    )
    try:
        assert list(await p.watched_episodes(link, "u1")) == ["1:1"]
        assert await p.watched_episodes(link, "u2") == {}
        assert list(await p.watched_episodes(link)) == ["1:1"]  # (anyone)
    finally:
        await p.aclose()


async def test_one_clock_for_all_its_versions(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, told: list[Any]
) -> None:
    """Kept for some days: a version arriving later takes the clock of the first one here,
    so they're deleted together (and Extend moves them all)."""
    t = await _movie(c)
    profiles = (await c.get("/quality-profiles")).json()
    uhd = next(p["id"] for p in profiles if p["name"] == "2160p")
    r = await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd})
    assert r.status_code == 201, r.text
    main = t["wanted"][0]["id"]
    [extra] = [w["id"] for w in (await c.get(f"/titles/{t['id']}/versions")).json()["items"]]
    await c.put(f"/titles/{t['id']}/keep", json={"mode": "days", "days": 7})
    svc = server.app.state.keeping
    await _file(server, "movie", [main], "Dune (2021)/Dune.mkv")
    await svc.tick()
    async with server.app.state.fb.db.sessionmaker() as s:  # (it arrived 3 days ago)
        await s.execute(update(ItemKeep).where(ItemKeep.wanted_item_id == main).values(
            arrived_at=utcnow() - timedelta(days=3),
            expires_at=utcnow() + timedelta(days=4)))  # fmt: skip
        await s.commit()
    await _file(server, "movie", [extra], "Dune (2021)/Dune - 2160p.mkv")
    await svc.tick()
    async with server.app.state.fb.db.sessionmaker() as s:
        a, b = await s.get(ItemKeep, main), await s.get(ItemKeep, extra)
        assert a is not None and b is not None
        assert b.arrived_at == a.arrived_at and b.expires_at == a.expires_at
    # Extend on the movie's item: its other version too
    r = await c.post(f"/titles/{t['id']}/keep/extend", json={"days": 7, "wanted_item_ids": [main]})
    assert r.status_code == 200, r.text
    async with server.app.state.fb.db.sessionmaker() as s:
        a, b = await s.get(ItemKeep, main), await s.get(ItemKeep, extra)
        assert a is not None and b is not None and a.expires_at == b.expires_at
    # due: both go, in one notice
    await _due(server, [main, extra], utcnow() - timedelta(minutes=1))
    told.clear()
    await svc.tick()
    dest = await server.app.state.storage.default_destination("movie")
    folder = Path(dest.path) / "Dune (2021)"
    assert not (folder / "Dune.mkv").exists() and not (folder / "Dune - 2160p.mkv").exists()
    assert len([x for x in told if x[1] == "keep_deleted"]) == 1
