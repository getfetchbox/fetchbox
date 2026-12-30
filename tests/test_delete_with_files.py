"""Removing a title with its files (the title page's "Delete with its files"): each file to
its library folder's recycle folder, the title gone; without asking, files are kept."""

from __future__ import annotations

from pathlib import Path

import httpx

from tests.pipeline import Fakes, standard_hd
from tests.test_existing_library import _dest, _job

RELS = ["Dune (2021) {tmdb-438631}/Dune (2021) Bluray-1080p.mkv",
        "Amélie (2001)/Amelie.2001.720p.BluRay.x264-GRP.mkv"]  # fmt: skip


async def _two(c: httpx.AsyncClient) -> tuple[Path, dict[str, str]]:
    dest = await _dest(c, "movie")
    root = Path(dest["path"])
    for n, rel in enumerate(RELS):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(bytes([n + 1]) * 1000)
        (root / rel).with_suffix(".en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n")
    profile = await standard_hd(c)
    items = [
        {"folder": "Dune (2021) {tmdb-438631}", "tmdb_id": 438631, "profile_id": profile,
         "files": [RELS[0]]},
        {"folder": "Amélie (2001)", "tmdb_id": 194, "profile_id": profile, "files": [RELS[1]]},
    ]  # fmt: skip
    await _job(c, (await c.post("/library/import", json={
        "destination_id": dest["id"], "items": items})).json()["id"])  # fmt: skip
    titles = (await c.get("/titles", params={"limit": 50})).json()["items"]
    return root, {t["name"]: t["id"] for t in titles}


async def test_delete_with_files_recycles_them_and_removes_the_title(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    root, ids = await _two(c)
    dune = root / RELS[0]
    assert dune.is_file() and len((await c.get(f"/titles/{ids['Dune']}/files")).json()) == 1

    r = await c.delete(f"/titles/{ids['Dune']}", params={"delete_files": True})
    assert r.status_code == 204, r.text
    assert not dune.exists() and not dune.with_suffix(".en.srt").exists()
    assert not dune.parent.exists()  # (its emptied folder goes too)
    assert [p.name for p in (root / ".fetchbox-recycle").rglob("*.mkv")] == [dune.name]
    assert (await c.get(f"/titles/{ids['Dune']}")).status_code == 404
    # the other title: untouched
    assert (root / RELS[1]).is_file()
    assert (await c.get(f"/titles/{ids['Amélie']}")).status_code == 200


async def test_remove_without_asking_keeps_the_files(c: httpx.AsyncClient, fakes: Fakes) -> None:
    root, ids = await _two(c)
    assert (await c.delete(f"/titles/{ids['Amélie']}")).status_code == 204
    assert (root / RELS[1]).is_file()  # (kept: only Fetchbox's records go)
    assert not (root / ".fetchbox-recycle").exists()


async def test_a_stale_etag_deletes_nothing(c: httpx.AsyncClient, fakes: Fakes) -> None:
    root, ids = await _two(c)
    r = await c.delete(f"/titles/{ids['Dune']}", params={"delete_files": True},
                       headers={"If-Match": '"not-this-one"'})  # fmt: skip
    assert r.status_code == 412
    assert (root / RELS[0]).is_file()
    assert (await c.get(f"/titles/{ids['Dune']}")).status_code == 200
    assert (await c.delete("/titles/nope", params={"delete_files": True})).status_code == 404


async def test_a_show_with_its_episodes_files(c: httpx.AsyncClient, fakes: Fakes) -> None:
    """A show's every episode file (a double episode's once), its seasons' folders and the
    show's folder emptied go; something else in its folder stays (and so does the folder)."""
    from tests.test_existing_library import _write

    dest = await _dest(c, "series")
    root = Path(dest["path"])
    show = "Severance (2022) {tvdb-371980}"
    _write(root, f"{show}/Season 01/Severance - S01E01 - Good News.mkv")
    _write(root, f"{show}/Season 01/Severance.S01E02.1080p.WEB-DL-NTb.mkv")
    _write(root, f"{show}/Season 02/Severance.S02E01E02.720p.HDTV.x264-GRP.mkv")
    _write(root, f"{show}/notes.txt", size=10)  # (not Fetchbox's: stays)
    scan = (await _job(c, (await c.post("/library/scan",
            json={"destination_id": dest["id"]})).json()["id"]))["result"]  # fmt: skip
    [item] = scan["items"]
    body = {"destination_id": dest["id"], "items": [
        {"folder": item["folder"], "files": [f["path"] for f in item["files"]],
         "tmdb_id": 95396, "profile_id": await standard_hd(c), "monitor_mode": "all"}]}  # fmt: skip
    res = (await _job(c, (await c.post("/library/import", json=body)).json()["id"]))["result"]
    tid = res["added"][0]["title_id"]
    assert len((await c.get(f"/titles/{tid}/files")).json()) == 3

    r = await c.delete(f"/titles/{tid}", params={"delete_files": True})
    assert r.status_code == 204, r.text
    assert sorted(p.name for p in (root / ".fetchbox-recycle").rglob("*.mkv")) == sorted(
        ["Severance - S01E01 - Good News.mkv", "Severance.S01E02.1080p.WEB-DL-NTb.mkv",
         "Severance.S02E01E02.720p.HDTV.x264-GRP.mkv"])  # fmt: skip
    assert not (root / show / "Season 01").exists() and not (root / show / "Season 02").exists()
    assert (root / show / "notes.txt").is_file()
    assert (await c.get(f"/titles/{tid}")).status_code == 404


async def test_several_titles_removed_at_once_in_the_background(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    """The Library's Select: several titles removed by one job (its progress, and what it
    removed); files kept unless asked, then recycled; an id that isn't a title: 404, and
    nothing queued."""
    root, ids = await _two(c)
    assert (await c.post("/titles/remove", json={"ids": [ids["Dune"], "nope"]})).status_code == 404
    assert (await c.get(f"/titles/{ids['Dune']}")).status_code == 200
    assert (await c.post("/titles/remove", json={"ids": []})).status_code == 422

    r = await c.post("/titles/remove", json={"ids": [ids["Dune"], ids["Amélie"], ids["Dune"]],
                                             "delete_files": True})  # fmt: skip
    assert r.status_code == 202, r.text
    job = await _job(c, r.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["result"] == {"removed": 2, "failed": []}
    assert job["progress"] == 1
    for name in ("Dune", "Amélie"):
        assert (await c.get(f"/titles/{ids[name]}")).status_code == 404
    assert not (root / RELS[0]).exists() and not (root / RELS[1]).exists()
    recycled = sorted(p.name for p in (root / ".fetchbox-recycle").rglob("*.mkv"))
    assert recycled == sorted(Path(rel).name for rel in RELS)


async def test_several_titles_removed_keeping_their_files(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    root, ids = await _two(c)
    r = await c.post("/titles/remove", json={"ids": list(ids.values())})
    job = await _job(c, r.json()["job_id"])
    assert job["result"]["removed"] == 2
    assert (root / RELS[0]).is_file() and (root / RELS[1]).is_file()
    assert not (root / ".fetchbox-recycle").exists()
