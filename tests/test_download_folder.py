"""The download folder: Fetchbox's own downloads (built-in torrents, direct files) stay
there while they download and seed, never in the library, which only gets the finished
files (a hard link on the same drive, else a copy). Once a download is done (filed, and
its seeding goal met) its copy there goes. And what older versions left behind in the
library folders' .incomplete folders is listed (Health, Settings) and cleaned up on
request, never anything a download still has."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from fetchbox.modules.downloads import service as dl_service
from fetchbox.providers.download_clients.builtin import BuiltinClient
from fetchbox.providers.storage import StorageError
from tests.conftest import Running
from tests.fake_torznab import Item
from tests.pipeline import Fakes, _indexer, _movie
from tests.test_library_api import EXPECTED, MB, NAME, _acquire, _engine
from tests.torrents import Made, digest, make_torrent, seeder, until

OLD = time.time() - 3600  # an hour ago: not "just written"


@pytest.fixture
async def made(tmp_path: Path) -> Made:
    files = {f"{NAME}.mkv": 3 * MB, "Sample/dune.sample.mkv": MB // 2, f"{NAME}.nfo": 80}
    return make_torrent(tmp_path / "seedroot", NAME, files)


@pytest.fixture
async def seed(made: Made) -> AsyncIterator[BuiltinClient]:
    s = await seeder(made)
    yield s
    await s.stop()


@pytest.fixture(autouse=True)
def fast(server: Running) -> None:
    server.app.state.downloads.poll_interval = 0.1
    server.app.state.library.sweep_interval = 0.2
    server.app.state.autosearch.sweep_interval = 0.2


def _old(p: Path) -> Path:
    os.utime(p, (OLD, OLD))
    return p


async def _health(c: httpx.AsyncClient, name: str = "download_folder") -> dict[str, Any]:
    checks = (await c.get("/system/health")).json()["checks"]
    return next(x for x in checks if x["name"] == name)


async def test_another_drive_gets_a_copy_shown_as_it_goes_then_seeding_ends_it(
    c: httpx.AsyncClient,
    fakes: Fakes,
    server: Running,
    made: Made,
    seed: BuiltinClient,
    settings: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A library on another drive (no hard link possible) gets a copy, made under a
    temporary name and told as it goes ("Copying to library"); the torrent seeds on from
    the download folder, and stopping it deletes that copy, never the library's."""
    local = server.app.state.storage.local

    async def no_link(src: str, dst: str) -> None:
        raise StorageError("cross_device", "hardlink: another drive")

    monkeypatch.setattr(local, "hardlink", no_link)
    told: list[float] = []

    class Spy(dict[str, float]):
        def __setitem__(self, key: str, value: float) -> None:
            told.append(value)
            super().__setitem__(key, value)

    server.app.state.downloads.copying = Spy()
    movie = await _acquire(c, fakes, server, made, seed, seeding=True)
    placed = settings.downloads_dir / "Movies" / EXPECTED
    staged = settings.downloads_dir / "Torrents" / "Movies" / NAME / f"{NAME}.mkv"
    assert placed.is_file() and staged.is_file()
    assert placed.stat().st_ino != staged.stat().st_ino  # a copy: its own file
    assert digest(placed.read_bytes()) == digest(made.payload[f"{NAME}.mkv"])
    assert told and told[-1] == 1.0 and all(0 < x <= 1 for x in told)
    assert dict(server.app.state.downloads.copying) == {}  # done: no longer "copying"
    assert not list(placed.parent.glob("*.fetchbox-partial"))
    [f] = (await c.get(f"/titles/{movie['id']}/files")).json()
    assert f["link_mode"] == "copy"
    [dl] = (await c.get("/downloads")).json()
    assert dl["imported_as"] == "copy" and dl["copying"] is None

    r = await c.delete(f"/downloads/{dl['id']}", params={"delete_data": False})
    assert r.status_code == 204

    async def emptied() -> bool:
        return not staged.parent.exists()

    await until(emptied, within=10)
    assert digest(placed.read_bytes()) == digest(made.payload[f"{NAME}.mkv"])


async def test_a_library_set_to_symlinks_still_gets_the_file_itself(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any,
) -> None:  # fmt: skip
    """A library folder set to symlink: a link into the download folder would break once
    it's emptied, so Fetchbox's own downloads go in as the file itself (a hard link)."""
    movies = next(d for d in (await c.get("/destinations")).json() if d["media_kind"] == "movie")
    r = await c.patch(f"/destinations/{movies['id']}", json={"link_mode": "symlink"},
                      headers={"If-Match": movies["etag"]})  # fmt: skip
    assert r.status_code == 200, r.text
    movie = await _acquire(c, fakes, server, made, seed)
    placed = settings.downloads_dir / "Movies" / EXPECTED
    assert placed.is_file() and not placed.is_symlink()
    [f] = (await c.get(f"/titles/{movie['id']}/files")).json()
    assert f["link_mode"] == "hardlink"

    async def emptied() -> bool:  # (not seeding: the torrent's copy goes once it's filed)
        return not (settings.downloads_dir / "Torrents" / "Movies" / NAME).exists()

    await until(emptied, within=15)
    assert digest(placed.read_bytes()) == digest(made.payload[f"{NAME}.mkv"])


async def test_a_download_waits_for_room_on_its_drive(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """Not enough room on the download folder's drive: the download stays queued, saying
    why, instead of failing halfway; it starts once there's room."""
    free = {"bytes": 100 * MB}  # less than the release and the margin

    def drive(folder: Path) -> tuple[int, int]:
        return free["bytes"], 1

    monkeypatch.setattr(dl_service, "_drive_of", drive)

    async def says(self: Any, d: Any) -> int:  # what the release says (the tests' skip it)
        return 4 * 1024**3

    monkeypatch.setattr(dl_service.DownloadsService, "_release_size", says)
    # (the release says 4 GB: the torrent itself is smaller, but its size isn't known
    # until it starts)
    await _indexer(c, fakes, "one", [Item(NAME, magnet=made.magnet, infohash=made.info_hash)])
    movie = await _movie(c)
    wid = movie["wanted"][0]["id"]
    rel = (await c.get("/releases", params={"wanted_item_id": wid})).json()["releases"][0]
    assert (await c.post("/grabs", json={"release_id": rel["release_id"]})).status_code == 201

    async def waiting() -> bool:
        ds = (await c.get("/downloads")).json()
        return bool(ds and ds[0]["waiting"])

    await until(waiting, within=20)
    d = (await c.get("/downloads")).json()[0]
    assert d["status"] == "queued" and d["waiting"].startswith("waiting for space: needs ")
    assert "free on the drive of" in d["waiting"]
    await asyncio.sleep(0.5)
    assert (await c.get("/downloads")).json()[0]["status"] == "queued"  # still waiting

    free["bytes"] = 100 * 1024**3

    async def started() -> bool:
        d = (await c.get("/downloads")).json()[0]
        return bool(d["status"] == "downloading" and d["waiting"] is None)

    await until(started, within=20)


async def test_removing_a_title_with_its_files_stops_its_seeding(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any,
) -> None:  # fmt: skip
    """Its library files deleted, a torrent still seeding them has nothing to keep a copy
    for: it's stopped and its copy in the download folder deleted."""
    movie = await _acquire(c, fakes, server, made, seed, seeding=True)
    staged = settings.downloads_dir / "Torrents" / "Movies" / NAME
    assert staged.exists() and await _engine(server).status()
    r = await c.delete(f"/titles/{movie['id']}", params={"delete_files": True})
    assert r.status_code == 204, r.text
    assert not (settings.downloads_dir / "Movies" / EXPECTED).exists()

    async def gone() -> bool:
        return not staged.exists() and await _engine(server).status() == []

    await until(gone, within=15)


async def _download_row(server: Running, c: httpx.AsyncClient, **values: Any) -> str:
    from fetchbox.modules.downloads.models import Download
    from fetchbox.modules.releases.models import Grab

    builtin = next(x for x in (await c.get("/download-clients")).json() if x["kind"] == "builtin")
    async with server.app.state.fb.db.sessionmaker() as s:
        g = Grab(release={}, release_title=values["name"], reason="manual", actor="t")
        s.add(g)
        await s.flush()
        d = Download(grab_id=g.id, client_id=builtin["id"], media_kind="movie", **values)
        s.add(d)
        await s.commit()
        return str(d.id)


async def test_leftovers_are_listed_and_cleaned_never_what_a_download_still_has(
    c: httpx.AsyncClient, server: Running, settings: Any
) -> None:
    # (its downloads are rows only, not in the downloader: the downloader's own check would
    # fail the queued one as gone midway; leftovers are what's tested here)
    async def no_poll() -> None:
        return None

    server.app.state.downloads.poll = no_poll
    movies = settings.downloads_dir / "Movies"
    inc = movies / ".incomplete"
    staging = settings.downloads_dir / "Torrents" / "Movies"
    library_file = movies / "Dune (2021)" / "Dune (2021).mkv"
    library_file.parent.mkdir(parents=True)
    library_file.write_bytes(b"the library's own")
    old = inc / "Old.Release.1080p"
    (old / "Sample").mkdir(parents=True)
    (old / "Sample" / "s.mkv").write_bytes(b"x" * 1000)
    (old / "old.nfo").write_bytes(b"y" * 24)
    _old(old)
    parts = _old(_write(inc / ".0123456789abcdef.parts", b"z" * 10))
    fresh = _write(inc / "Just.Starting", b"new")  # written a moment ago: left alone
    busy = inc / "Busy.Release"
    busy.mkdir()
    _write(busy / "a.mkv", b"downloading")
    _old(busy)
    await _download_row(server, c, client_ref="b" * 40, name="Busy.Release", status="queued",
                        save_path=str(inc))  # fmt: skip
    unfiled = _old(_write(staging / "Not.Filed.Yet.mkv", b"only copy"))
    await _download_row(server, c, client_ref="c" * 40, name="Not.Filed.Yet.mkv",
                        status="completed", import_status="needs_attention",
                        save_path=str(staging))  # fmt: skip
    done = staging / "Done.Release"
    done.mkdir(parents=True)
    _write(done / "x.jpg", b"p" * 5)
    _old(done)
    await _download_row(server, c, client_ref="d" * 40, name="Done.Release",
                        status="completed", import_status="imported",
                        save_path=str(staging), seeded_at=_now())  # fmt: skip

    listed = {x["path"]: x["size"] for x in (await c.get("/downloads/leftovers")).json()}
    assert listed == {str(old): 1024, str(parts): 10, str(done): 5}, listed
    h = await _health(c)
    assert h["status"] == "warning" and "3 leftover download" in h["message"], (
        h,
        (await c.get("/downloads/leftovers")).json(),
    )
    assert h["fix_url"] == "/queue#unlinked"  # (the Queue: "Not linked to anything")

    # only what's still a leftover goes, whatever is asked (a library file, a busy one)
    r = await c.post("/downloads/leftovers/clean", json={"paths": [
        *listed, str(library_file), str(busy), str(fresh), str(unfiled), str(movies)]})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": 3, "freed": 1039, "failed": []}
    assert not old.exists() and not parts.exists() and not done.exists()
    assert library_file.read_bytes() == b"the library's own"
    assert (busy / "a.mkv").exists() and fresh.exists() and unfiled.exists()
    assert (await c.get("/downloads/leftovers")).json() == []
    assert (await _health(c))["status"] == "ok"
    acts = (await c.get("/activity", params={"limit": 20})).json()["items"]
    assert any(a["message"].startswith("Cleaned up 3 leftover download files") for a in acts)

    # the last leftover in an .incomplete folder: the folder goes with it
    fresh.unlink()
    from sqlalchemy import update

    from fetchbox.modules.downloads.models import Download

    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(Download).where(Download.name == "Busy.Release")
                        .values(status="removed"))  # fmt: skip
        await s.commit()
    assert [x["path"] for x in (await c.get("/downloads/leftovers")).json()] == [str(busy)]
    await c.post("/downloads/leftovers/clean", json={"paths": [str(busy)]})
    assert not inc.exists() and library_file.exists()


async def test_leftovers_are_left_alone_while_the_engine_cant_say_what_it_has(
    c: httpx.AsyncClient, server: Running, settings: Any
) -> None:
    inc = settings.downloads_dir / "Movies" / ".incomplete"
    _old(_write(inc / "Old.Release" / "x.nfo", b"1"))
    _old(inc / "Old.Release")
    assert len((await c.get("/downloads/leftovers")).json()) == 1
    svc = server.app.state.downloads
    builtin = next(x for x in (await c.get("/download-clients")).json() if x["kind"] == "builtin")
    real = svc.clients.pop(builtin["id"])  # not running
    try:
        assert (await c.get("/downloads/leftovers")).json() == []
        r = await c.post("/downloads/leftovers/clean", json={"paths": [str(inc / "Old.Release")]})
        assert r.json()["deleted"] == 0 and (inc / "Old.Release").exists()
    finally:
        svc.clients[builtin["id"]] = real


async def test_health_tells_of_little_room_and_a_folder_inside_a_container(
    c: httpx.AsyncClient, server: Running, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await _health(c)
    assert h["status"] == "ok" and str(settings.downloads_dir / "Torrents") in h["message"]
    monkeypatch.setattr(dl_service, "_drive_total", lambda folder: 1000 * 1024**3)
    monkeypatch.setattr(dl_service, "_floor", lambda total: 20 * 1024**3)  # (tests lower it)
    monkeypatch.setattr(dl_service, "_drive_of", lambda folder: (2 * 1024**3, 1))
    h = await _health(c)
    assert h["status"] == "warning" and h["message"].startswith("only 2.1 GB free for downloads"), h
    monkeypatch.setattr(dl_service, "_drive_of", lambda folder: (500 * 1024**3, 1))
    monkeypatch.setattr(dl_service, "in_container", lambda: True)
    monkeypatch.setattr(dl_service, "_own_mount", lambda folder: False)
    h = await _health(c)
    assert h["status"] == "warning" and "inside the container, not a mapped volume" in h["message"]
    monkeypatch.setattr(dl_service, "_own_mount", lambda folder: True)
    assert (await _health(c))["status"] == "ok"


async def test_setup_and_settings_say_where_downloads_go(
    c: httpx.AsyncClient, settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = (await c.get("/downloads/folder")).json()
    assert folder["path"] == str(settings.downloads_dir / "Torrents")
    assert isinstance(folder["free"], int) and folder["free"] > 0
    assert folder["separate_drives"] is False
    devices = {str(settings.downloads_dir / "Torrents"): 1}
    monkeypatch.setattr(
        dl_service, "_drive_of", lambda f: (10**12, devices.get(str(f), 2))
    )  # the library on another drive
    assert (await c.get("/downloads/folder")).json()["separate_drives"] is True


def test_old_incomplete_leftovers_go_with_the_engines_part_file(tmp_path: Path) -> None:
    """A download from before (in a library folder's .incomplete) once it stops: what it
    left there goes, its part file too, then the emptied .incomplete folder; never a file
    outside it."""
    inc = tmp_path / "Movies" / ".incomplete"
    files = [_write(inc / "Rel" / "Sample" / "s.mkv", b"1"), _write(inc / "Rel" / "r.nfo", b"2"),
             _write(inc / ".abc.parts", b"3")]  # fmt: skip
    outside = _write(tmp_path / "Movies" / "Film" / "f.mkv", b"4")
    dl_service._remove_leftovers([*files, outside], str(inc))
    assert not inc.exists() and outside.exists()
    other = _write(inc / "Another" / "a.mkv", b"5")  # another download still there
    dl_service._remove_leftovers([_write(inc / ".def.parts", b"6")], str(inc))
    assert other.exists() and inc.exists()


def _write(p: Path, data: bytes) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _now() -> Any:
    from fetchbox.core.db import utcnow

    return utcnow()


async def test_another_clients_folder_is_never_looked_at(
    c: httpx.AsyncClient, server: Running, settings: Any
) -> None:
    """qBittorrent set to download into a folder that looks like Fetchbox's own (its
    Movies folder): what's there is qBittorrent's, never a leftover."""
    theirs = settings.downloads_dir / "Torrents" / "Movies"
    _old(_write(theirs / "Their.Release.mkv", b"qbittorrent's"))
    assert len((await c.get("/downloads/leftovers")).json()) == 1
    r = await c.post("/download-clients", json={
        "kind": "qbittorrent", "name": "qBittorrent",
        "settings": {"url": "http://127.0.0.1:9", "username": "u", "password": "p"},
        "policy": {"save_path": str(theirs)}})  # fmt: skip
    assert r.status_code in (200, 201), r.text
    assert (await c.get("/downloads/leftovers")).json() == []
    await c.post("/downloads/leftovers/clean", json={"paths": [str(theirs / "Their.Release.mkv")]})
    assert (theirs / "Their.Release.mkv").exists()


async def test_another_drive_not_seeding_the_download_folders_copy_goes_once_filed(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """A library on another drive gets a copy; with seeding off (the default) the
    download folder's copy is deleted as soon as the library has its own: one copy."""
    local = server.app.state.storage.local

    async def no_link(src: str, dst: str) -> None:
        raise StorageError("cross_device", "hardlink: another drive")

    monkeypatch.setattr(local, "hardlink", no_link)
    await _acquire(c, fakes, server, made, seed)
    placed = settings.downloads_dir / "Movies" / EXPECTED
    folder = settings.downloads_dir / "Torrents" / "Movies" / NAME

    async def emptied() -> bool:
        return not folder.exists()

    await until(emptied, within=15)
    assert digest(placed.read_bytes()) == digest(made.payload[f"{NAME}.mkv"])


async def test_a_torrent_gone_from_the_engine_after_import_still_leaves_one_copy(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """Fetchbox stopping just after an import (an update) can leave a finished torrent
    the engine no longer has once it's back: its copy in the download folder still goes
    (the library has its own), said in Activity, never the library's."""
    local = server.app.state.storage.local

    async def no_link(src: str, dst: str) -> None:
        raise StorageError("cross_device", "hardlink: another drive")

    monkeypatch.setattr(local, "hardlink", no_link)
    await _acquire(c, fakes, server, made, seed, seeding=True)  # (kept: still seeding)
    placed = settings.downloads_dir / "Movies" / EXPECTED
    folder = settings.downloads_dir / "Torrents" / "Movies" / NAME
    assert folder.is_dir()
    [dl] = (await c.get("/downloads")).json()
    engine = next(x for x in server.app.state.downloads.clients.values()
                  if isinstance(x, BuiltinClient))  # fmt: skip
    await engine.remove(dl["info_hash"], False)  # (gone, its files left behind)

    async def emptied() -> bool:
        return not folder.exists()

    await until(emptied, within=15)
    assert digest(placed.read_bytes()) == digest(made.payload[f"{NAME}.mkv"])
    acts = (await c.get("/activity", params={"limit": 50})).json()["items"]
    assert any(a["message"].startswith(f"Finished seeding {NAME}") for a in acts)
