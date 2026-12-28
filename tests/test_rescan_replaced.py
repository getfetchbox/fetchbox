"""Rescan, when a file was deleted or swapped by hand (a bad copy for a good one): the record
of the gone file is dropped and the file found takes its place, rather than being called a
"second copy". A file deleted with nothing in its place is left alone (never searched for
again by itself), and a real second copy (both files there) is still just listed."""

from __future__ import annotations

from pathlib import Path

import httpx

from tests.conftest import Running
from tests.pipeline import Fakes, standard_hd

DUNE = 438631


async def _film(c: httpx.AsyncClient) -> tuple[dict, Path]:
    hd = await standard_hd(c)
    t = (await c.post("/titles", json={"tmdb_id": DUNE, "profile_id": hd, "search": False})).json()
    folder = Path((await c.get(f"/titles/{t['id']}/folder")).json()["path"])
    folder.mkdir(parents=True, exist_ok=True)
    return t, folder


async def test_a_film_whose_file_was_swapped_by_hand_takes_the_new_one(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    t, folder = await _film(c)
    bad = folder / "Dune (2021) - WEBDL-1080p.mkv"
    bad.write_bytes(b"x" * 5000)
    assert (await c.post(f"/titles/{t['id']}/rescan")).json()["adopted"] == 1

    # the bad copy deleted, the good one put back under its own name
    bad.unlink()
    (folder / "Dune (2021) - Bluray-1080p.mkv").write_bytes(b"y" * 9000)
    out = (await c.post(f"/titles/{t['id']}/rescan")).json()
    assert out["adopted"] == 1 and out["copies"] == []
    files = (await c.get(f"/titles/{t['id']}/files")).json()
    assert [f["relative_path"].split("/")[-1] for f in files] == ["Dune (2021) - Bluray-1080p.mkv"]
    w = (await c.get(f"/titles/{t['id']}")).json()["wanted"][0]
    assert w["state"] == "acquired"


async def test_a_real_second_copy_is_still_only_listed(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    t, folder = await _film(c)
    (folder / "Dune (2021) - WEBDL-1080p.mkv").write_bytes(b"x" * 9000)
    assert (await c.post(f"/titles/{t['id']}/rescan")).json()["adopted"] == 1
    (folder / "Dune (2021) - Bluray-1080p.mkv").write_bytes(b"y" * 8000)
    out = (await c.post(f"/titles/{t['id']}/rescan")).json()
    assert out["adopted"] == 0 and [x["resolution"] for x in out["copies"]] == [1080]
    assert len((await c.get(f"/titles/{t['id']}/files")).json()) == 1


async def test_a_file_deleted_with_nothing_in_its_place_is_left_alone(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    t, folder = await _film(c)
    f = folder / "Dune (2021) - WEBDL-1080p.mkv"
    f.write_bytes(b"x" * 9000)
    assert (await c.post(f"/titles/{t['id']}/rescan")).json()["adopted"] == 1
    f.unlink()  # (deleted on purpose: to free space, say)
    out = (await c.post(f"/titles/{t['id']}/rescan")).json()
    assert out["adopted"] == 0
    w = (await c.get(f"/titles/{t['id']}")).json()["wanted"][0]
    assert w["state"] == "acquired"  # not wanted again, not searched for by itself


async def test_an_episode_swapped_by_hand_takes_the_new_file(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    folder = Path((await c.get(f"/titles/{t['id']}/folder")).json()["path"])
    (folder / "Season 01").mkdir(parents=True, exist_ok=True)
    bad = folder / "Season 01" / "Severance - S01E01 - WEBDL-1080p.mkv"
    bad.write_bytes(b"x" * 5000)
    assert (await c.post(f"/titles/{t['id']}/rescan")).json()["adopted"] == 1
    bad.unlink()
    good = folder / "Season 01" / "Severance - S01E01 - Bluray-1080p.mkv"
    good.write_bytes(b"y" * 7000)
    out = (await c.post(f"/titles/{t['id']}/rescan")).json()
    assert out["adopted"] == 1 and out["copies"] == []
    files = (await c.get(f"/titles/{t['id']}/files")).json()
    assert [f["relative_path"].split("/")[-1] for f in files] == [good.name]


async def test_an_episode_swapped_while_fetchbox_looks_for_a_better_copy(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Its record of the gone file is dropped whatever the episode is doing (here: being
    searched for an upgrade), so the file put in its place is taken in."""
    from sqlalchemy import update

    from fetchbox.modules.media.models import WantedItem

    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    folder = Path((await c.get(f"/titles/{t['id']}/folder")).json()["path"])
    (folder / "Season 01").mkdir(parents=True, exist_ok=True)
    bad = folder / "Season 01" / "Severance - S01E01 - WEBDL-1080p.mkv"
    bad.write_bytes(b"x" * 5000)
    assert (await c.post(f"/titles/{t['id']}/rescan")).json()["adopted"] == 1
    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(WantedItem).where(WantedItem.title_id == t["id"],
                                                 WantedItem.state == "acquired")
                        .values(state="searching"))  # fmt: skip
        await s.commit()
    bad.unlink()
    good = folder / "Season 01" / "Severance - S01E01 - Bluray-1080p.mkv"
    good.write_bytes(b"y" * 7000)
    out = (await c.post(f"/titles/{t['id']}/rescan")).json()
    assert out["adopted"] == 1 and out["copies"] == []
    files = (await c.get(f"/titles/{t['id']}/files")).json()
    assert [f["relative_path"].split("/")[-1] for f in files] == [good.name]
