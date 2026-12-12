"""Versions, part two: requests can ask for versions (only the ones each person is allowed),
an admin can change them when approving, each version's arrival is told; Rescan puts a
copy of a version's resolution in that version (and lists second copies it can't place);
Search all missing covers the extra versions too."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import update

from fetchbox.modules.media.models import WantedItem
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_requests import DUNE, _arrive, _ask, plex_server, requester

__all__ = ["plex_server"]  # (its media server, for every test here)


async def _profile(c: httpx.AsyncClient, kind: str, name: str) -> str:
    rows = (await c.get("/quality-profiles")).json()
    return str(next(p["id"] for p in rows if p["kind"] == kind and p["name"] == name))


async def test_who_may_ask_for_which_versions(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    uhd = await _profile(c, "movie", "2160p")
    async with requester(server, c) as (sam, user):
        assert user["version_profiles"] == []  # the main version only, at first
        opts = (await sam.get("/requests/options")).json()
        assert opts["version_profiles"] == []
        r = await sam.post("/requests", json=_ask(options={"versions": [uhd]}))
        assert r.status_code == 409, r.text  # not allowed
        r = await c.patch(f"/users/{user['id']}", json={"version_profiles": [uhd]})
        assert r.status_code == 200 and r.json()["version_profiles"] == [uhd]
        assert (await sam.get("/requests/options")).json()["version_profiles"] == [uhd]
        r = await sam.post("/requests", json=_ask(options={"versions": [uhd]}))
        assert r.status_code == 201, r.text
        req = r.json()
        assert req["state"] == "pending" and req["options"]["versions"] == [uhd]
        assert [v["resolution"] for v in req["versions"]] == ["2160p"]
        assert req["versions"][0]["total"] == 0  # nothing added yet
        # approved: the movie, and its 2160p version
        r = await c.post(f"/requests/{req['id']}/approve", json={})
        assert r.status_code == 200, r.text
        tid = r.json()["title_id"]
        listed = (await c.get(f"/titles/{tid}/versions")).json()
        assert [v["resolution"] for v in listed["versions"]] == ["1080p", "2160p"]
        mine = (await sam.get("/requests/mine")).json()[0]
        assert mine["versions"][0]["total"] == 1 and mine["versions"][0]["have"] == 0


async def test_an_admin_can_drop_a_version_when_approving(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    uhd = await _profile(c, "movie", "2160p")
    async with requester(server, c, version_profiles=[uhd]) as (sam, _):
        req = (await sam.post("/requests", json=_ask(options={"versions": [uhd]}))).json()
        r = await c.post(f"/requests/{req['id']}/approve", json={"options": {"versions": []}})
        assert r.status_code == 200, r.text
        listed = (await c.get(f"/titles/{r.json()['title_id']}/versions")).json()
        assert len(listed["versions"]) == 1  # just the main version


async def test_asking_for_a_version_of_something_already_here(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """In the library already: asking for it again is refused, but asking for a version it
    hasn't got is a request of its own (waiting for the admin, unless approved for them)."""
    uhd = await _profile(c, "movie", "2160p")
    hd = await _profile(c, "movie", "1080p")
    t = (await c.post("/titles", json={"tmdb_id": DUNE, "profile_id": hd, "search": False})).json()
    await _arrive(server, t["id"])
    async with requester(server, c, version_profiles=[uhd]) as (sam, _):
        r = await sam.post("/requests", json=_ask())
        assert r.status_code == 409 and "already in the library" in r.json()["detail"]
        r = await sam.post("/requests", json=_ask(options={"versions": [uhd]}))
        assert r.status_code == 201, r.text
        req = r.json()
        assert req["state"] == "pending"  # a 2160p copy: the admin decides
        r = await c.post(f"/requests/{req['id']}/approve", json={})
        assert r.json()["title_id"] == t["id"] and r.json()["owned_before"]
        listed = (await c.get(f"/titles/{t['id']}/versions")).json()
        assert [v["resolution"] for v in listed["versions"]] == ["1080p", "2160p"]
        # the 2160p copy arrives: told once, "ready in 2160p"
        async with server.app.state.fb.db.sessionmaker() as s:
            await s.execute(
                update(WantedItem)
                .where(WantedItem.title_id == t["id"], WantedItem.version_id.is_not(None))
                .values(state="acquired")
            )
            await s.commit()
        await server.app.state.requests.tick()
        await server.app.state.requests.tick()
        texts = [n["text"] for n in (await sam.get("/notices")).json()["items"]]
        assert sum("ready in 2160p" in x for x in texts) == 1, texts
        mine = (await sam.get("/requests/mine")).json()[0]
        assert mine["versions"][0]["have"] == 1


async def test_versions_are_for_movies_and_shows(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    uhd = await _profile(c, "movie", "2160p")
    async with requester(server, c, version_profiles=[uhd]) as (sam, _):
        body = {"kind": "music", "mbid": "a74b1b7f-71a5-4011-9441-d0b5e4122711",
                "name": "Radiohead", "keep": "days", "keep_days": 30,
                "options": {"versions": [uhd]}}  # fmt: skip
        r = await sam.post("/requests", json=body)
        assert r.status_code == 422, r.text


async def test_rescan_puts_a_copy_in_its_version_and_lists_second_copies(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    hd = await _profile(c, "movie", "1080p")
    uhd = await _profile(c, "movie", "2160p")
    t = (await c.post("/titles", json={"tmdb_id": DUNE, "profile_id": hd, "search": False})).json()
    folder = Path((await c.get(f"/titles/{t['id']}/folder")).json()["path"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Dune (2021) - Bluray-1080p.mkv").write_bytes(b"x" * 5000)
    (folder / "Dune (2021) - Bluray-2160p.mkv").write_bytes(b"y" * 9000)

    # no versions: the biggest is the movie's; the other full copy is listed, left alone
    r = await c.post(f"/titles/{t['id']}/rescan")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    assert out["adopted"] == 1
    assert [x["resolution"] for x in out["copies"]] == [1080]

    # (the movie has the biggest, 2160p, as its main file: the 1080p one is a second copy)
    files = (await c.get(f"/titles/{t['id']}/files")).json()
    assert [f["relative_path"].endswith("2160p.mkv") for f in files] == [True]

    # start over the other way round: the 1080p file the movie's, then a 2160p version
    s2 = (await c.post("/titles", json={"tmdb_id": 194, "profile_id": hd, "search": False})).json()
    f2 = Path((await c.get(f"/titles/{s2['id']}/folder")).json()["path"])
    f2.mkdir(parents=True, exist_ok=True)
    (f2 / "Amelie (2001) - Bluray-1080p.mkv").write_bytes(b"x" * 9000)
    assert (await c.post(f"/titles/{s2['id']}/rescan")).json()["adopted"] == 1
    r = await c.post(f"/titles/{s2['id']}/versions", json={"profile_id": uhd})
    assert r.status_code == 201, r.text
    (f2 / "Amelie (2001) - Bluray-2160p.mkv").write_bytes(b"y" * 9500)
    out = (await c.post(f"/titles/{s2['id']}/rescan")).json()
    assert out["adopted"] == 1 and out["copies"] == []  # the 2160p version's file
    item = (await c.get(f"/titles/{s2['id']}/versions")).json()["items"][0]
    assert item["state"] == "acquired"


async def test_search_all_missing_covers_the_versions(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    from fetchbox.modules.automation.search import SEARCH_JOB

    hd = await _profile(c, "movie", "1080p")
    uhd = await _profile(c, "movie", "2160p")
    t = (await c.post("/titles", json={"tmdb_id": DUNE, "profile_id": hd, "search": False})).json()
    await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd})
    item = (await c.get(f"/titles/{t['id']}/versions")).json()["items"][0]
    auto = server.app.state.autosearch
    await auto.request_title(t["id"])
    job = await auto.jobs.latest(f"search:wanted:{item['id']}")
    assert job is not None and job.type == SEARCH_JOB
