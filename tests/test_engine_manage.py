"""What Fetchbox's own client is really doing with each finished download, and managing it
from the Queue: pause or resume sharing, check files, list files, delete a copy left in
the download folder, and torrents no download owns. Its torrent list is the truth: a row
that says "stopped" while its torrent runs on is taken through its seeding goal again.
A torrent's folder is found by what it really is on disk, not by the release's name."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from fetchbox.core.db import utcnow
from fetchbox.modules.downloads.models import Download
from fetchbox.providers.download_clients import AddOptions
from fetchbox.providers.download_clients.builtin import BuiltinClient
from fetchbox.providers.storage import StorageError
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_library_api import EXPECTED, MB, NAME, _acquire
from tests.torrents import Made, digest, make_torrent, seeder, until

FOLDER = "Dune 2021 Some Other Folder Name"  # the torrent's own folder, not the release's name


@pytest.fixture
async def made(tmp_path: Path) -> Made:
    files = {f"{NAME}.mkv": 3 * MB, f"{NAME}.nfo": 80}
    return make_torrent(tmp_path / "seedroot", FOLDER, files)


@pytest.fixture
async def seed(made: Made) -> AsyncIterator[BuiltinClient]:
    s = await seeder(made)
    yield s
    await s.stop()


@pytest.fixture(autouse=True)
def fast(server: Running, monkeypatch: pytest.MonkeyPatch) -> None:
    server.app.state.downloads.poll_interval = 0.1
    server.app.state.library.sweep_interval = 0.2
    server.app.state.autosearch.sweep_interval = 0.2

    async def no_link(src: str, dst: str) -> None:  # another drive: the library gets a copy
        raise StorageError("cross_device", "hardlink: another drive")

    monkeypatch.setattr(server.app.state.storage.local, "hardlink", no_link)


def _engine(server: Running) -> BuiltinClient:
    return next(
        x for x in server.app.state.downloads.clients.values() if isinstance(x, BuiltinClient)
    )


async def _one(c: httpx.AsyncClient) -> dict[str, Any]:
    [d] = (await c.get("/downloads")).json()
    return dict(d)


async def _now(c: httpx.AsyncClient, want: str, within: float = 15) -> dict[str, Any]:
    async def there() -> bool:
        return (await _one(c))["now"] == want

    await until(there, within=within)
    return await _one(c)


async def _seeding(c: httpx.AsyncClient, *, on: bool) -> None:
    row = next(x for x in (await c.get("/download-clients")).json() if x["kind"] == "builtin")
    r = await c.patch(f"/download-clients/{row['id']}", json={"policy": {"seed": on}})
    assert r.status_code == 200, r.text


async def _activity(c: httpx.AsyncClient, start: str) -> bool:
    acts = (await c.get("/activity", params={"limit": 50})).json()["items"]
    return any(a["message"].startswith(start) for a in acts)


async def test_a_seeding_download_shows_its_state_and_is_paused_resumed_checked_and_listed(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any,
) -> None:  # fmt: skip
    await _acquire(c, fakes, server, made, seed, seeding=True)
    d = await _now(c, "seeding")
    folder = settings.downloads_dir / "Torrents" / "Movies" / FOLDER
    assert folder.is_dir() and d["files_left"] is False  # (still the engine's)
    async with server.app.state.fb.db.sessionmaker() as s:
        row = await s.get(Download, d["id"])
        assert row is not None and row.content == [FOLDER]  # what it is on disk, noted

    files = (await c.get(f"/downloads/{d['id']}/files")).json()
    assert sorted(Path(f["path"]).name for f in files) == [f"{NAME}.mkv", f"{NAME}.nfo"]
    assert all(Path(f["path"]).parent == folder and f["progress"] == 1 for f in files)

    r = await c.post(f"/downloads/{d['id']}/pause")
    assert r.status_code == 200, r.text
    await _now(c, "paused")
    await until(lambda: _activity(c, f"Paused sharing {NAME}"), within=10)
    r = await c.post(f"/downloads/{d['id']}/resume")
    assert r.status_code == 200, r.text
    await _now(c, "seeding")
    assert (await _one(c))["status"] == "completed"  # (finished all along)
    assert (await c.post(f"/downloads/{d['id']}/recheck")).status_code == 202

    # still the engine's: its files aren't deleted by hand (stop it instead)
    r = await c.post(f"/downloads/{d['id']}/delete-files")
    assert r.status_code == 409 and "stop it first" in r.json()["detail"]
    assert folder.is_dir()


async def test_a_row_saying_stopped_while_its_torrent_runs_on_is_stopped_for_real(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any,
) -> None:  # fmt: skip
    """The Fringe S02 case: a download's row said it had finished seeding, its torrent
    seeded on, its copy kept for good. The engine's list is the truth."""
    await _acquire(c, fakes, server, made, seed, seeding=True)
    d = await _now(c, "seeding")
    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(Download).where(Download.id == d["id"]).values(seeded_at=utcnow()))
        await s.commit()

    async def told_the_truth() -> bool:  # seeding on: it seeds on, plainly
        return (await _one(c))["seeded_at"] is None

    await until(told_the_truth, within=10)
    await _seeding(c, on=False)  # now it stops, and its copy goes
    folder = settings.downloads_dir / "Torrents" / "Movies" / FOLDER
    d = await _now(c, "gone")

    async def emptied() -> bool:
        return not folder.exists()

    await until(emptied, within=10)
    assert d["seeded_at"] and d["files_left"] is False
    placed = settings.downloads_dir / "Movies" / EXPECTED
    assert digest(placed.read_bytes()) == digest(made.payload[f"{NAME}.mkv"])


async def test_the_engine_failing_to_delete_still_leaves_one_copy(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The engine deletes in the background and says nothing when it can't (a file busy
    on an external drive): Fetchbox deletes the copy too, by the torrent's real folder."""
    await _acquire(c, fakes, server, made, seed, seeding=True)
    d = await _now(c, "seeding")
    engine = _engine(server)
    real = engine.remove

    async def keeps_files(ref: str, delete_data: bool) -> None:
        await real(ref, False)

    monkeypatch.setattr(engine, "remove", keeps_files)
    r = await c.delete(f"/downloads/{d['id']}", params={"delete_data": True})
    assert r.status_code == 204, r.text
    assert not (settings.downloads_dir / "Torrents" / "Movies" / FOLDER).exists()
    assert (settings.downloads_dir / "Movies" / EXPECTED).is_file()


async def test_a_torrent_gone_with_its_folder_named_otherwise_still_has_its_copy_go(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any,
) -> None:  # fmt: skip
    await _acquire(c, fakes, server, made, seed, seeding=True)
    d = await _now(c, "seeding")
    folder = settings.downloads_dir / "Torrents" / "Movies" / FOLDER
    await _engine(server).remove(d["info_hash"], False)  # (gone, its files left behind)

    async def emptied() -> bool:
        return not folder.exists()

    await until(emptied, within=15)
    assert (settings.downloads_dir / "Movies" / EXPECTED).is_file()


async def test_a_copy_left_after_its_torrent_went_is_listed_and_deleted_by_hand(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    settings: Any,
) -> None:  # fmt: skip
    await _acquire(c, fakes, server, made, seed)  # (not seeding: stopped once filed)
    d = await _now(c, "gone")
    folder = settings.downloads_dir / "Torrents" / "Movies" / FOLDER

    async def emptied() -> bool:
        return not folder.exists()

    await until(emptied, within=10)
    # say the engine couldn't delete it: the copy is there with no torrent
    (folder / "Sub").mkdir(parents=True)
    (folder / f"{NAME}.mkv").write_bytes(b"x" * 1000)
    (folder / "Sub" / "extra.nfo").write_bytes(b"y" * 10)
    d = await _one(c)
    assert d["files_left"] is True and d["now"] == "gone"
    files = (await c.get(f"/downloads/{d['id']}/files")).json()
    assert sorted(Path(f["path"]).name for f in files) == [f"{NAME}.mkv", "extra.nfo"]
    assert all(f["progress"] is None for f in files)

    r = await c.post(f"/downloads/{d['id']}/delete-files")
    assert r.status_code == 200, r.text
    assert r.json() == {"freed": 1010, "failed": []}
    assert not folder.exists()
    assert (settings.downloads_dir / "Movies" / EXPECTED).is_file()  # the library's stays
    assert (await _one(c))["files_left"] is False
    await until(lambda: _activity(c, f"Deleted the download files of {NAME}"), within=10)
    r = await c.post(f"/downloads/{d['id']}/delete-files")  # nothing left
    assert r.status_code == 409


async def test_a_copy_inside_a_library_folder_is_never_deleted_by_hand(
    c: httpx.AsyncClient, server: Running, settings: Any
) -> None:
    """A download whose save path sits in a library folder: its files are the library's."""
    from fetchbox.modules.releases.models import Grab

    builtin = next(x for x in (await c.get("/download-clients")).json() if x["kind"] == "builtin")
    lib = settings.downloads_dir / "Movies"  # a library folder
    (lib / FOLDER).mkdir(parents=True, exist_ok=True)
    (lib / FOLDER / "a.mkv").write_bytes(b"z")
    async with server.app.state.fb.db.sessionmaker() as s:
        g = Grab(release={}, release_title=FOLDER, reason="manual", actor="t")
        s.add(g)
        await s.flush()
        d = Download(grab_id=g.id, client_id=builtin["id"], client_ref="e" * 40, name=FOLDER,
                     media_kind="movie", status="completed", save_path=str(lib),
                     import_status="imported", seeded_at=utcnow(), content=[FOLDER])  # fmt: skip
        s.add(d)
        await s.commit()
        did = d.id

    async def looked() -> bool:
        return (await c.get(f"/downloads/{did}")).json()["now"] == "gone"

    await until(looked, within=10)
    assert (await c.get(f"/downloads/{did}")).json()["files_left"] is False
    r = await c.post(f"/downloads/{did}/delete-files")
    assert r.status_code == 409
    assert (lib / FOLDER / "a.mkv").is_file()


async def test_torrents_no_download_owns_are_listed_and_removed(
    c: httpx.AsyncClient, server: Running, settings: Any, tmp_path: Path
) -> None:
    engine = _engine(server)
    stray = make_torrent(tmp_path / "s1", "Stray Folder", {"a.mkv": MB})
    inlib = make_torrent(tmp_path / "s2", "In Library", {"b.mkv": MB})
    torrents = settings.downloads_dir / "Torrents" / "Movies"
    lib = settings.downloads_dir / "Movies"
    for m, where in ((stray, torrents), (inlib, lib)):
        await engine.add(m.source(), AddOptions(save_path=str(where), paused=True))
    (torrents / "Stray Folder").mkdir(parents=True, exist_ok=True)
    (torrents / "Stray Folder" / "a.mkv").write_bytes(b"a")
    (lib / "In Library").mkdir(parents=True, exist_ok=True)
    (lib / "In Library" / "b.mkv").write_bytes(b"b")

    async def listed() -> bool:
        return len((await c.get("/downloads/unlinked")).json()) == 2

    await until(listed, within=10)
    got = {x["name"]: x for x in (await c.get("/downloads/unlinked")).json()}
    assert got["Stray Folder"]["can_delete_files"] is True
    assert got["In Library"]["can_delete_files"] is False

    body = {"client_id": got["In Library"]["client_id"], "info_hash": inlib.info_hash}
    r = await c.post("/downloads/unlinked/remove", json={**body, "delete_files": True})
    assert r.status_code == 409  # a library folder's files stay
    r = await c.post("/downloads/unlinked/remove", json=body)
    assert r.status_code == 204, r.text
    assert (lib / "In Library" / "b.mkv").is_file()

    r = await c.post(
        "/downloads/unlinked/remove",
        json={"client_id": body["client_id"], "info_hash": stray.info_hash, "delete_files": True},
    )
    assert r.status_code == 204, r.text
    assert not (torrents / "Stray Folder").exists()
    assert await engine.status() == []
    assert (await c.get("/downloads/unlinked")).json() == []

    async def logged() -> bool:
        return await _activity(c, "Removed Stray Folder from the built-in downloader")

    await until(logged, within=10)
    r = await c.post("/downloads/unlinked/remove", json=body)  # not there any more
    assert r.status_code == 409


async def test_a_running_download_isnt_listed_as_unlinked_nor_its_files_deleted_by_hand(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient
) -> None:
    await _acquire(c, fakes, server, made, seed, seeding=True)
    d = await _now(c, "seeding")
    assert (await c.get("/downloads/unlinked")).json() == []
    assert (await c.post(f"/downloads/{d['id']}/delete-files")).status_code == 409
