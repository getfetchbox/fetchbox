"""Settings > Searching > Look for upgrades: Off (the default: a downloaded file stays as
it is), Ask first (a better copy found is kept until somebody confirms it in the Queue),
Automatic (downloaded straight away)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from fetchbox.modules.library.models import MediaFile, MediaFileItem
from fetchbox.modules.media.models import WantedItem
from fetchbox.modules.releases.decision import Decision
from tests.conftest import Running
from tests.fake_torznab import GB, Item
from tests.pipeline import Fakes, _indexer, _movie
from tests.torrents import make_torrent, until

MB = 1024 * 1024
BEST = "Dune.2021.1080p.WEB-DL.DDP5.1.Atmos.H.264-FLUX"
NEXT = "Dune.2021.1080p.WEBRip.x264-SPARKS"


@pytest.fixture(autouse=True)
def fast(server: Running) -> None:
    server.app.state.downloads.poll_interval = 0.1
    server.app.state.autosearch.sweep_interval = 3600  # searched here, when the test says


@pytest.fixture
def items(tmp_path: Path) -> list[Item]:
    out = []
    for name, size in ((BEST, 4 * GB), (NEXT, 3 * GB)):
        t = make_torrent(tmp_path / name, name, {"x.mkv": MB})
        out.append(Item(name, size=size, magnet=t.magnet, infohash=t.info_hash))
    return out


async def _have_720p(c: httpx.AsyncClient, server: Running) -> str:
    """A movie with a 720p file (below its 1080p goal); its wanted item."""
    movie = await _movie(c, search=False)
    wid: str = movie["wanted"][0]["id"]
    db = server.app.state.fb.db
    node = (await c.get("/storage/nodes")).json()[0]["id"]
    async with db.sessionmaker() as s:
        f = MediaFile(
            storage_node_id=node, relative_path="Dune (2021)/Dune.mkv", size=GB,
            quality={"name": "WEBDL-720p", "revision": 1},
        )  # fmt: skip
        s.add(f)
        await s.flush()
        s.add(MediaFileItem(media_file_id=f.id, wanted_item_id=wid))
        await s.execute(
            update(WantedItem)
            .where(WantedItem.id == wid)
            .values(state="acquired", lock="acquired", cutoff_met=False, next_search_at=None)
        )
        await s.commit()
    return wid


async def _grabs(c: httpx.AsyncClient, wid: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = (await c.get("/grabs", params={"wanted_item_id": wid})).json()
    return out


async def _mode(c: httpx.AsyncClient, mode: str) -> None:
    r = await c.patch("/system/config", json={"search": {"upgrades": mode}})
    assert r.status_code == 200, r.text
    assert (await c.get("/system/state")).json()["upgrades"] == mode


async def test_off_leaves_a_file_you_have_alone(
    c: httpx.AsyncClient, fakes: Fakes, items: list[Item], server: Running
) -> None:
    wid = await _have_720p(c, server)
    await _mode(c, "off")
    await _indexer(c, fakes, "one", items)
    auto = server.app.state.autosearch
    # not due on the schedule, and not taken from a search either
    async with server.app.state.fb.db.sessionmaker() as s:
        due = [r[0] for r in (await s.execute(auto.due_query(scheduled=True))).all()]
    assert wid not in due
    assert await auto.search(wid, reason="automatic") == {"skipped": "upgrades are off"}
    assert await auto.sweep() == 0
    assert await _grabs(c, wid) == []
    assert (await c.get("/upgrades")).json() == []
    # asked for by name (Unlock with the file kept): looked for all the same
    out = await auto.search(wid, reason="manual")
    assert out.get("grabbed"), out
    [g] = await _grabs(c, wid)
    assert g["release_title"] == BEST and g["reason"] == "upgrade"


async def test_ask_first_keeps_it_until_confirmed(
    c: httpx.AsyncClient, fakes: Fakes, items: list[Item], server: Running
) -> None:
    wid = await _have_720p(c, server)
    await _mode(c, "ask")
    await _indexer(c, fakes, "one", items)
    auto = server.app.state.autosearch
    async with server.app.state.fb.db.sessionmaker() as s:
        due = [r[0] for r in (await s.execute(auto.due_query(scheduled=True))).all()]
    assert wid in due  # (still looked for: found, not downloaded)
    out = await auto.search(wid, reason="automatic")
    # found (by this search, or one Fetchbox ran by itself just before), not downloaded
    assert "grabbed" not in out, out
    assert await _grabs(c, wid) == []
    [o] = (await c.get("/upgrades")).json()
    assert o["release_title"] == BEST and o["items"] == [wid] and o["have"] == "WEBDL-720p"
    assert o["title_name"] == "Dune" and o["kind"] == "movie" and o["label"] is None
    assert o["busy"] is False and o["indexer"] == "one" and o["size"] == 4 * GB

    # found again: still the one waiting, not a second
    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(WantedItem).values(next_search_at=None))
        await s.commit()
    await auto.search(wid, reason="automatic")
    assert [x["id"] for x in (await c.get("/upgrades")).json()] == [o["id"]]

    async def logged() -> bool:
        rows = (await c.get("/activity", params={"limit": 50})).json()["items"]
        return any(
            r["category"] == "upgrade" and r["action"] == "offered"
            and r["message"].startswith(f"Found a better copy of Dune: {BEST} (")
            for r in rows
        )  # fmt: skip

    await until(logged, within=10)

    r = await c.post("/upgrades/confirm", json={"ids": [o["id"], "nope"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["grabbed"]) == 1 and len(body["failed"]) == 1
    [g] = await _grabs(c, wid)
    assert g["release_title"] == BEST and g["reason"] == "upgrade"
    assert (await c.get("/upgrades")).json() == []

    # Another found while that one is downloading: waits, and says so; confirming it now
    # can't download it a second time
    grabs = server.app.state.grabs
    first = Decision.model_validate((await grabs.get(g["id"]))[0].release)
    other = first.candidate.model_copy(update={"title": NEXT, "info_hash": "e" * 40})
    assert await grabs.offer(first.model_copy(update={"candidate": other}), [wid])
    [o2] = (await c.get("/upgrades")).json()
    assert o2["busy"] is True
    body = (await c.post("/upgrades/confirm", json={"ids": [o2["id"]]})).json()
    assert body["grabbed"] == [] and "already being downloaded" in body["failed"][0]
    assert [x["id"] for x in (await c.get("/upgrades")).json()] == [o2["id"]]
    # that very copy offered again (already downloading): confirming it just clears it
    assert await grabs.offer(first, [wid])
    o3 = next(x for x in (await c.get("/upgrades")).json() if x["release_title"] == BEST)
    body = (await c.post("/upgrades/confirm", json={"ids": [o3["id"]]})).json()
    assert body == {"grabbed": [g["id"]], "failed": []}
    assert [x["id"] for x in (await c.get("/upgrades")).json()] == []


async def test_ask_first_dismissed_isnt_offered_again(
    c: httpx.AsyncClient, fakes: Fakes, items: list[Item], server: Running
) -> None:
    wid = await _have_720p(c, server)
    await _mode(c, "ask")
    await _indexer(c, fakes, "one", items)
    auto = server.app.state.autosearch
    await auto.search(wid, reason="automatic")
    [o] = (await c.get("/upgrades")).json()
    r = await c.post("/upgrades/dismiss", json={"ids": [o["id"]]})
    assert r.json() == {"dismissed": 1}
    assert (await c.get("/upgrades")).json() == []
    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(WantedItem).values(next_search_at=None))
        await s.commit()
    await auto.search(wid, reason="automatic")
    assert (await c.get("/upgrades")).json() == []
    assert await _grabs(c, wid) == []
    # dismissing again: nothing left to dismiss
    assert (await c.post("/upgrades/dismiss", json={"ids": [o["id"]]})).json() == {"dismissed": 0}


async def test_a_grab_answers_what_was_waiting(
    c: httpx.AsyncClient, fakes: Fakes, items: list[Item], server: Running
) -> None:
    """Grabbed another way (Choose a release, Automatic meanwhile): the offer goes."""
    wid = await _have_720p(c, server)
    await _mode(c, "ask")
    await _indexer(c, fakes, "one", items)
    auto = server.app.state.autosearch
    await auto.search(wid, reason="automatic")
    assert len((await c.get("/upgrades")).json()) == 1
    await _mode(c, "auto")
    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(WantedItem).values(next_search_at=None))
        await s.commit()
    out = await auto.search(wid, reason="automatic")
    assert out.get("grabbed"), out
    assert (await c.get("/upgrades")).json() == []


async def test_removing_the_title_removes_what_was_waiting(
    c: httpx.AsyncClient, fakes: Fakes, items: list[Item], server: Running
) -> None:
    wid = await _have_720p(c, server)
    await _mode(c, "ask")
    await _indexer(c, fakes, "one", items)
    await server.app.state.autosearch.search(wid, reason="automatic")
    [o] = (await c.get("/upgrades")).json()
    r = await c.delete(f"/titles/{o['title_id']}")
    assert r.status_code in (200, 204), r.text
    assert (await c.get("/upgrades")).json() == []


async def test_automatic_replaces_a_dub_with_the_original_audio_and_says_so(
    c: httpx.AsyncClient, fakes: Fakes, items: list[Item], server: Running
) -> None:
    """A dub you have (here German, of an English film) at the top of the list: looked for
    all the same, the original audio of the same quality downloaded, and Activity says why."""
    movie = await _movie(c, search=False)
    wid: str = movie["wanted"][0]["id"]
    db = server.app.state.fb.db
    node = (await c.get("/storage/nodes")).json()[0]["id"]
    async with db.sessionmaker() as s:
        f = MediaFile(
            storage_node_id=node, relative_path="Dune (2021)/Dune.mkv", size=GB,
            quality={"name": "WEBDL-1080p", "revision": 1},
            original_name="Dune.2021.GERMAN.1080p.WEB-DL.x264-GER",
        )  # fmt: skip
        s.add(f)
        await s.flush()
        s.add(MediaFileItem(media_file_id=f.id, wanted_item_id=wid))
        await s.execute(
            update(WantedItem)
            .where(WantedItem.id == wid)
            .values(state="acquired", lock="acquired", cutoff_met=False, next_search_at=None)
        )
        await s.commit()
    await _mode(c, "auto")
    await _indexer(c, fakes, "one", items)
    out = await server.app.state.autosearch.search(wid, reason="automatic")
    assert out.get("grabbed"), out
    [g] = await _grabs(c, wid)
    assert g["release_title"] == BEST and g["reason"] == "upgrade"

    async def logged() -> bool:
        rows = (await c.get("/activity", params={"limit": 50})).json()["items"]
        return any(
            r["message"] == "Replacing the dubbed copy of Dune with the original audio: "
            f"{BEST} (WEBDL-1080p)"
            for r in rows
        )

    await until(logged, within=10)
