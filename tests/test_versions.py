"""Versions: extra copies of a movie or show in another quality profile, beside the main
one. Adding and removing (a title, a season, episodes), future episodes, counts, each
version searched by its own profile, never the same release twice, file names kept apart,
and titles without versions exactly as before."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.conftest import Running
from tests.fake_torznab import Item
from tests.pipeline import Fakes, _indexer

GB = 2**30


async def _profile(c: httpx.AsyncClient, kind: str, name: str) -> str:
    rows = (await c.get("/quality-profiles")).json()
    return str(next(p["id"] for p in rows if p["kind"] == kind and p["name"] == name))


async def _show(c: httpx.AsyncClient) -> dict[str, Any]:
    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await _profile(c, "series", "1080p"), "search": False}  # fmt: skip
    r = await c.post("/titles", json=body)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def _movie(c: httpx.AsyncClient) -> dict[str, Any]:
    body = {"tmdb_id": 438631, "profile_id": await _profile(c, "movie", "1080p"), "search": False}
    r = await c.post("/titles", json=body)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


def _episodes(seasons: list[dict[str, Any]]) -> dict[tuple[int, int], dict[str, Any]]:
    return {(s["number"], e["number"]): e for s in seasons for e in s["episodes"]}


async def test_a_title_without_versions_is_as_before(c: httpx.AsyncClient, fakes: Fakes) -> None:
    """No versions: one version listed (the main one), no extra items, everything as ever."""
    t = await _show(c)
    r = await c.get(f"/titles/{t['id']}/versions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["items"] == []
    [main] = body["versions"]
    assert main["main"] and main["id"] is None and main["resolution"] == "1080p"
    seasons = (await c.get(f"/titles/{t['id']}/episodes")).json()
    assert all(e["wanted"]["version_id"] is None for s in seasons for e in s["episodes"])


async def test_add_a_version_to_a_whole_show_and_its_future_episodes(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    t = await _show(c)
    uhd = await _profile(c, "series", "2160p")
    eps = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    r = await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd})
    assert r.status_code == 201, r.text
    v = r.json()["version"]
    assert v["resolution"] == "2160p" and v["scope"] == "title" and not v["main"]
    assert r.json()["added"] == len(eps)
    listed = (await c.get(f"/titles/{t['id']}/versions")).json()
    assert [x["resolution"] for x in listed["versions"]] == ["1080p", "2160p"]
    mine = {w["episode_id"] for w in listed["items"]}
    assert mine == {e["id"] for e in eps.values()}
    assert all(w["version_id"] == v["id"] and w["state"] == "missing" for w in listed["items"])

    # the main version's episodes are still just those: one item each, no version
    again = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    assert {k: e["wanted"]["id"] for k, e in again.items()} == {
        k: e["wanted"]["id"] for k, e in eps.items()
    }
    # adding it again (or a season of it) adds nothing
    r = await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd, "season": 1})
    assert r.status_code == 201 and r.json()["added"] == 0

    # a new episode and a new season on refresh: the whole-show version gets them too
    soon = (date.today() + timedelta(days=30)).isoformat()
    fakes.tmdb.seasons[(95396, 2)].append({"episode_number": 11, "name": "Ep 11", "air_date": soon})
    fakes.tmdb.seasons[(95396, 3)] = [{"episode_number": 1, "name": "New", "air_date": None}]
    assert (await c.post(f"/titles/{t['id']}/refresh")).status_code == 200
    now = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    items = (await c.get(f"/titles/{t['id']}/versions")).json()["items"]
    assert {w["episode_id"] for w in items} == {e["id"] for e in now.values()}


async def test_a_seasons_version_covers_its_future_episodes_only(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    t = await _show(c)
    uhd = await _profile(c, "series", "2160p")
    eps = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    r = await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd, "season": 2})
    assert r.status_code == 201, r.text
    assert r.json()["version"]["scope"] == "seasons" and r.json()["version"]["seasons"] == [2]
    items = (await c.get(f"/titles/{t['id']}/versions")).json()["items"]
    assert {w["episode_id"] for w in items} == {e["id"] for (sn, _), e in eps.items() if sn == 2}
    soon = (date.today() + timedelta(days=30)).isoformat()
    fakes.tmdb.seasons[(95396, 2)].append({"episode_number": 11, "name": "Ep 11", "air_date": soon})
    fakes.tmdb.seasons[(95396, 3)] = [{"episode_number": 1, "name": "New", "air_date": None}]
    assert (await c.post(f"/titles/{t['id']}/refresh")).status_code == 200
    now = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    items = (await c.get(f"/titles/{t['id']}/versions")).json()["items"]
    covered = {w["episode_id"] for w in items}
    assert now[(2, 11)]["id"] in covered and now[(3, 1)]["id"] not in covered


async def test_an_episodes_version_and_taking_versions_off(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    t = await _show(c)
    uhd = await _profile(c, "series", "2160p")
    eps = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    one = eps[(1, 3)]
    r = await c.post(
        f"/titles/{t['id']}/versions", json={"profile_id": uhd, "item_ids": [one["wanted"]["id"]]}
    )
    assert r.status_code == 201 and r.json()["added"] == 1
    assert r.json()["version"]["scope"] == "items"
    vid = r.json()["version"]["id"]
    # widen it to the whole show, then take Season 1 off: the rest keeps it
    await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd})
    r = await c.delete(f"/titles/{t['id']}/versions/{vid}", params={"season": 1})
    assert r.status_code == 200 and r.json()["removed"] == 9, r.text
    listed = (await c.get(f"/titles/{t['id']}/versions")).json()
    left = {w["episode_id"] for w in listed["items"]}
    assert left == {e["id"] for (sn, _), e in eps.items() if sn != 1}
    assert listed["versions"][1]["scope"] == "seasons" and 1 not in listed["versions"][1]["seasons"]
    # one episode off, then the whole version: it goes
    r = await c.delete(
        f"/titles/{t['id']}/versions/{vid}", params={"item_ids": [eps[(2, 1)]["wanted"]["id"]]}
    )
    assert r.json()["removed"] == 1
    assert (await c.delete(f"/titles/{t['id']}/versions/{vid}")).status_code == 200
    listed = (await c.get(f"/titles/{t['id']}/versions")).json()
    assert len(listed["versions"]) == 1 and listed["items"] == []
    assert (await c.delete(f"/titles/{t['id']}/versions/{vid}")).status_code == 404


async def test_what_a_version_cant_be(c: httpx.AsyncClient, fakes: Fakes) -> None:
    t = await _show(c)
    main = await _profile(c, "series", "1080p")
    movie_uhd = await _profile(c, "movie", "2160p")
    r = await c.post(f"/titles/{t['id']}/versions", json={"profile_id": main})
    assert r.status_code == 422  # the main version already
    r = await c.post(f"/titles/{t['id']}/versions", json={"profile_id": movie_uhd})
    assert r.status_code == 422  # a movie profile for a show
    r = await c.post(
        f"/titles/{t['id']}/versions",
        json={"profile_id": await _profile(c, "series", "2160p"), "season": 9},
    )
    assert r.status_code == 404
    assert (await c.post("/titles/nope/versions", json={"profile_id": main})).status_code == 404


async def test_estimate(c: httpx.AsyncClient, fakes: Fakes) -> None:
    t = await _show(c)
    uhd = await _profile(c, "series", "2160p")
    hd = await _profile(c, "series", "720p")
    whole = (await c.get(f"/titles/{t['id']}/versions/estimate")).json()
    season = (await c.get(f"/titles/{t['id']}/versions/estimate", params={"season": 1})).json()
    assert whole[uhd] > whole[hd] > 0  # 2160p takes more than 720p
    assert 0 < season[uhd] < whole[uhd]  # a season less than the whole show


async def test_an_episode_with_any_version_is_in_the_library(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Counts: an episode is in the library (not missing) when any version of it is there;
    only one with no version there is missing."""
    from fetchbox.modules.media.models import WantedItem

    t = await _show(c)
    uhd = await _profile(c, "series", "2160p")
    r = await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd, "season": 1})
    assert r.status_code == 201, r.text
    items = (await c.get(f"/titles/{t['id']}/versions")).json()["items"]
    before = (await c.get(f"/titles/{t['id']}")).json()["episodes"]
    async with server.app.state.fb.db.sessionmaker() as s:
        w = await s.get(WantedItem, items[0]["id"])
        assert w is not None
        w.state = "acquired"
        await s.commit()
    after = (await c.get(f"/titles/{t['id']}")).json()["episodes"]
    assert after["acquired"] == before["acquired"] + 1
    assert after["missing"] == before["missing"] - 1
    assert after["episodes"] == before["episodes"]  # still one episode each, not two


async def test_each_version_is_judged_by_its_own_profile(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    await _indexer(c, fakes, "one", [
        Item("Dune.2021.1080p.BluRay.x264-GRP", size=8 * GB, infohash="a" * 40),
        Item("Dune.2021.2160p.UHD.BluRay.x265-GRP", size=40 * GB, infohash="b" * 40),
    ])  # fmt: skip
    m = await _movie(c)
    uhd = await _profile(c, "movie", "2160p")
    r = await c.post(f"/titles/{m['id']}/versions", json={"profile_id": uhd})
    assert r.status_code == 201, r.text
    vid = r.json()["version"]["id"]
    item = (await c.get(f"/titles/{m['id']}/versions")).json()["items"][0]

    def accepted(res: dict[str, Any]) -> set[str]:
        return {x["candidate"]["title"] for x in res["releases"] if x["accepted"]}

    main = (await c.get("/releases", params={"wanted_item_id": m["wanted"][0]["id"]})).json()
    mine = (await c.get("/releases", params={"wanted_item_id": item["id"]})).json()
    assert accepted(main) == {"Dune.2021.1080p.BluRay.x264-GRP"}
    assert accepted(mine) == {"Dune.2021.2160p.UHD.BluRay.x265-GRP"}
    whole = (await c.get("/releases", params={"title_id": m["id"], "version_id": vid})).json()
    assert accepted(whole) == accepted(mine)


async def test_two_versions_are_never_the_same_release(c: httpx.AsyncClient, fakes: Fakes) -> None:
    """A release grabbed for one version isn't grabbed for another of the same movie, even
    when both profiles would take it."""
    await _indexer(c, fakes, "one", [
        Item("Dune.2021.1080p.BluRay.x264-GRP", size=8 * GB, infohash="a" * 40),
    ])  # fmt: skip
    m = await _movie(c)
    anyp = await _profile(c, "movie", "Any")
    r = await c.post(f"/titles/{m['id']}/versions", json={"profile_id": anyp})
    assert r.status_code == 201, r.text
    item = (await c.get(f"/titles/{m['id']}/versions")).json()["items"][0]
    res = (await c.get("/releases", params={"wanted_item_id": m["wanted"][0]["id"]})).json()
    [rel] = res["releases"]
    assert rel["accepted"]
    assert (await c.post("/grabs", json={"release_id": rel["release_id"]})).status_code == 201
    other = (await c.get("/releases", params={"wanted_item_id": item["id"]})).json()
    [again] = other["releases"]
    assert not again["accepted"]  # the main version has it: not for this one too


async def test_two_versions_never_get_the_same_file_name(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, tmp_path: Path
) -> None:
    """When the naming would give two versions one name (it has no quality in it), the
    resolution goes on the end; a title with one version keeps the name as it is."""
    from fetchbox.modules.library.models import MediaFile, MediaFileItem
    from fetchbox.modules.media.models import WantedItem
    from fetchbox.modules.releases.parser import parse_release

    m = await _movie(c)
    uhd = await _profile(c, "movie", "2160p")
    await c.post(f"/titles/{m['id']}/versions", json={"profile_id": uhd})
    lib = server.app.state.library
    dest = await server.app.state.storage.default_destination("movie")
    main_item = await server.app.state.media.get_wanted(m["wanted"][0]["id"])
    item_id = (await c.get(f"/titles/{m['id']}/versions")).json()["items"][0]["id"]
    rel = "Dune (2021)/Dune (2021).mkv"
    parsed = parse_release("Dune.2021.2160p.UHD.BluRay.x265-GRP")
    async with server.app.state.fb.db.sessionmaker() as s:
        uhd_item = await s.get(WantedItem, item_id)
    assert uhd_item is not None
    # nothing there yet: the name as it is
    assert await lib._apart(rel, [uhd_item], None, parsed, "Bluray-2160p") == rel
    async with server.app.state.fb.db.sessionmaker() as s:
        mf = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id,
                       relative_path=rel, size=1, quality={"name": "Bluray-1080p"})  # fmt: skip
        s.add(mf)
        await s.flush()
        s.add(MediaFileItem(media_file_id=mf.id, wanted_item_id=main_item.id))
        await s.commit()
    apart = await lib._apart(rel, [uhd_item], None, parsed, "Bluray-2160p")
    assert apart == "Dune (2021)/Dune (2021) - 2160p.mkv"
    # the main version's own name is its own (it's only apart from the others')
    assert await lib._apart(rel, [main_item], None, parsed, "Bluray-1080p") == rel


@pytest.mark.parametrize("kind", ["music"])
async def test_only_movies_and_shows_have_versions(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, kind: str
) -> None:
    from fetchbox.modules.media.models import Title

    m = await _movie(c)
    async with server.app.state.fb.db.sessionmaker() as s:
        row = await s.get(Title, m["id"])
        assert row is not None
        row.kind = kind
        await s.commit()
    r = await c.post(
        f"/titles/{m['id']}/versions", json={"profile_id": await _profile(c, "movie", "2160p")}
    )
    assert r.status_code == 409


# ---- a version follows the title's Download and Monitored (0.18.2) --------------------


async def _series(c: httpx.AsyncClient, mode: str) -> dict[str, Any]:
    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": mode,
            "profile_id": await _profile(c, "series", "1080p"), "search": False}  # fmt: skip
    r = await c.post("/titles", json=body)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def _vitems(c: httpx.AsyncClient, tid: str) -> dict[str, dict[str, Any]]:
    """The extra versions' items, by episode."""
    return {w["episode_id"]: w for w in (await c.get(f"/titles/{tid}/versions")).json()["items"]}


async def test_download_nothing_means_nothing_in_every_version(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    t = await _series(c, "none")
    uhd = await _profile(c, "series", "2160p")
    assert (
        await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd})
    ).status_code == 201
    items = await _vitems(c, t["id"])
    assert items and not any(w["monitored"] for w in items.values())


async def test_a_version_follows_monitoring_changes(c: httpx.AsyncClient, fakes: Fakes) -> None:
    """Each episode's versions are monitored as it is: its own tick, its season's, the show's
    Download setting; specials left out stay out."""
    t = await _series(c, "future")  # nothing aired is monitored
    uhd = await _profile(c, "series", "2160p")
    await c.post(f"/titles/{t['id']}/versions", json={"profile_id": uhd})
    eps = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    items = await _vitems(c, t["id"])
    for e in eps.values():
        assert items[e["id"]]["monitored"] == e["wanted"]["monitored"]
    # one episode ticked: its version too
    e = eps[(1, 3)]
    r = await c.patch(f"/wanted/{e['wanted']['id']}", json={"monitored": True})
    assert r.status_code == 200, r.text
    assert (await _vitems(c, t["id"]))[e["id"]]["monitored"] is True
    # a whole season on, then off
    await c.patch(f"/titles/{t['id']}/seasons/2", json={"monitored": True})
    items = await _vitems(c, t["id"])
    assert all(items[x["id"]]["monitored"] for (sn, _), x in eps.items() if sn == 2)
    await c.patch(f"/titles/{t['id']}/seasons/2", json={"monitored": False})
    items = await _vitems(c, t["id"])
    assert not any(items[x["id"]]["monitored"] for (sn, _), x in eps.items() if sn == 2)
    # the show's Download setting: all, then nothing
    t2 = (await c.get(f"/titles/{t['id']}")).json()
    r = await c.patch(f"/titles/{t['id']}", json={"monitor_mode": "all"},
                      headers={"If-Match": t2["etag"]})  # fmt: skip
    assert r.status_code == 200, r.text
    items = await _vitems(c, t["id"])
    eps = _episodes((await c.get(f"/titles/{t['id']}/episodes")).json())
    assert all(items[x["id"]]["monitored"] == x["wanted"]["monitored"] for x in eps.values())
    assert any(w["monitored"] for w in items.values())
    r = await c.patch(f"/titles/{t['id']}", json={"monitor_mode": "none"})
    assert not any(w["monitored"] for w in (await _vitems(c, t["id"])).values())


async def test_a_movies_version_follows_its_monitored(c: httpx.AsyncClient, fakes: Fakes) -> None:
    m = await _movie(c)
    await c.post(
        f"/titles/{m['id']}/versions", json={"profile_id": await _profile(c, "movie", "2160p")}
    )
    [item] = (await _vitems(c, m["id"])).values()
    assert item["monitored"] is True
    await c.patch(f"/wanted/{m['wanted'][0]['id']}", json={"monitored": False})
    [item] = (await _vitems(c, m["id"])).values()
    assert item["monitored"] is False


async def test_a_version_added_without_searching_waits(c: httpx.AsyncClient, fakes: Fakes) -> None:
    """Add's "Search for it right away" unticked: its versions wait for the next search for
    missing too; one added later is searched straight away."""
    m = await _movie(c)
    uhd = await _profile(c, "movie", "2160p")
    hd = await _profile(c, "movie", "720p")
    r = await c.post(f"/titles/{m['id']}/versions", json={"profile_id": uhd, "search": False})
    assert r.status_code == 201, r.text
    await c.post(f"/titles/{m['id']}/versions", json={"profile_id": hd})
    items = (await c.get(f"/titles/{m['id']}/versions")).json()
    by = {v["id"]: v["resolution"] for v in items["versions"]}
    when = {by[w["version_id"]]: w["next_search_at"] for w in items["items"]}
    assert when["2160p"] is not None and when["720p"] is None


async def test_once_watched_and_deleted_its_other_versions_stop(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Keep until watched deletes what's here and unmonitors it (as update_wanted does): the
    same episode's other versions aren't fetched afterwards either."""
    from fetchbox.core.events import Actor

    m = await _movie(c)
    await c.post(
        f"/titles/{m['id']}/versions", json={"profile_id": await _profile(c, "movie", "2160p")}
    )
    await server.app.state.media.update_wanted(
        m["wanted"][0]["id"], monitored=False, if_match=None, actor=Actor(type="system", id="keep")
    )
    [item] = (await _vitems(c, m["id"])).values()
    assert item["monitored"] is False


async def test_the_quality_cant_be_a_version_it_has(c: httpx.AsyncClient, fakes: Fakes) -> None:
    m = await _movie(c)
    uhd = await _profile(c, "movie", "2160p")
    await c.post(f"/titles/{m['id']}/versions", json={"profile_id": uhd})
    t = (await c.get(f"/titles/{m['id']}")).json()
    r = await c.patch(
        f"/titles/{m['id']}", json={"profile_id": uhd}, headers={"If-Match": t["etag"]}
    )
    assert r.status_code == 409 and "already a version" in r.json()["detail"]


async def test_deleting_a_version_stops_its_downloads(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Not refused while it's downloading: its download stops, and a grab not added yet
    (the indexer refusing the .torrent for now, say) has nothing left to add."""
    from fetchbox.modules.downloads.models import Download
    from fetchbox.modules.media.models import WantedItem
    from fetchbox.modules.releases.models import Grab, GrabItem

    db = server.app.state.fb.db
    for state in ("downloading", "grabbed"):
        m = await _movie(c)
        r = await c.post(f"/titles/{m['id']}/versions",
                         json={"profile_id": await _profile(c, "movie", "2160p")})  # fmt: skip
        vid = r.json()["version"]["id"]
        [item] = (await _vitems(c, m["id"])).values()
        async with db.sessionmaker() as s:
            g = Grab(release={}, release_title="Dune.2021.2160p", reason="manual", actor="t")
            s.add(g)
            await s.flush()
            s.add(GrabItem(grab_id=g.id, wanted_item_id=item["id"]))
            w = await s.get(WantedItem, item["id"])
            assert w is not None
            w.state = state
            d = None
            if state == "downloading":
                d = Download(grab_id=g.id, client_ref="c" * 40, media_kind="movie",
                             name="Dune.2021.2160p", status="downloading")  # fmt: skip
                s.add(d)
            await s.commit()
            did = d.id if d else None
        r = await c.delete(f"/titles/{m['id']}/versions/{vid}")
        assert r.status_code in (200, 204), r.text
        assert not (await c.get(f"/titles/{m['id']}/versions")).json()["items"]
        if did:
            async with db.sessionmaker() as s:
                row = await s.get(Download, did)
                assert row is not None and row.status == "removed"
        out = await server.app.state.downloads._add_job(g.id, final=False)
        assert "skipped" in out
        await c.delete(f"/titles/{m['id']}")
