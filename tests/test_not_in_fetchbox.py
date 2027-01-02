"""The Library's Not in Fetchbox: what you still have that Fetchbox doesn't follow. In your
library folders (sure matches only), or only on the media server; an artist's albums by
artist; a plugin kind's by its own file names and search. Added (the folder already there
used), it's gone from the list; removed from Fetchbox with its files kept, it's back."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select

from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_existing_library import _dest, _job, _write
from tests.torrents import until

KB = 1024


async def _list(c: httpx.AsyncClient, kind: str) -> dict[str, Any]:
    out: dict[str, Any] = {}

    async def read() -> bool:
        nonlocal out
        r = await c.get("/library/not-in-fetchbox", params={"kind": kind})
        assert r.status_code == 200, r.text
        out = r.json()
        return not out["reading"]

    await until(read, within=30)
    return out


async def _names(c: httpx.AsyncClient, kind: str, want: list[str]) -> None:
    """The list comes to be these (an add may finish in the background; read again after)."""
    got: list[str] = []

    async def now() -> bool:
        nonlocal got
        got = [i["name"] for i in (await _list(c, kind))["items"]]
        return got == want

    try:
        await until(now, within=30)
    except Exception:
        raise AssertionError(f"{got} != {want}") from None


async def test_in_your_folders_then_added_then_removed(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    dest = await _dest(c, "movie")
    root = Path(dest["path"])
    _write(root, "Dune (2021) {tmdb-438631}/Dune (2021) Bluray-1080p.mkv", 300 * KB)
    _write(root, "Amélie (2001) 720p.mkv")
    _write(root, "Totally Unknown Film (1999)/film.avi")  # (no sure match: not listed)
    got = await _list(c, "movie")
    assert [(i["name"], i["where"], i["tmdb_id"]) for i in got["items"]] == [
        ("Amélie", "disk", 194), ("Dune", "disk", 438631)]  # fmt: skip
    dune = got["items"][1]
    assert dune["library_path"] == dest["path"] and dune["folder"] == "Dune (2021) {tmdb-438631}"
    assert dune["library_folder"] == dest["name"] and got["server"] is None

    # added (Add's dialog: the folder already there), it's no longer listed
    r = await c.post("/titles", json={"kind": "movie", "tmdb_id": 438631, "search": False,
                                      "title_folder": dune["folder"]})  # fmt: skip
    assert r.status_code in (200, 201, 202), r.text
    await _names(c, "movie", ["Amélie"])
    # the import too, with no quality given (Download rules' default)
    r = await c.post("/library/import", json={"destination_id": dest["id"], "items": [
        {"folder": "Amélie (2001) 720p.mkv", "files": ["Amélie (2001) 720p.mkv"],
         "tmdb_id": 194}]})  # fmt: skip
    assert r.status_code == 202, r.text
    res = (await _job(c, r.json()["id"]))["result"]
    assert [a["name"] for a in res["added"]] == ["Amélie"] and res["files"] == 1
    await _names(c, "movie", [])

    # removed from Fetchbox, its files kept: back in the list
    amelie = res["added"][0]["title_id"]
    assert (await c.delete(f"/titles/{amelie}")).status_code == 204
    await _names(c, "movie", ["Amélie"])


async def test_only_on_the_media_server(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """A movie the media server has that's neither in Fetchbox nor in your folders; one in
    your folders is listed once (as there)."""
    root = Path((await _dest(c, "movie"))["path"])
    _write(root, "Dune (2021) {tmdb-438631}/Dune.mkv", 300 * KB)
    outside = server.app.state.outside

    async def plex(kind: str) -> tuple[str, list[dict[str, Any]]]:
        return "Plex", [{"name": "Dune", "year": 2021, "tmdb_id": 438631},
                        {"name": "Amélie", "year": 2001, "tmdb_id": 194},
                        {"name": "No id", "year": 1990, "tmdb_id": None}]  # fmt: skip

    outside.server_titles = plex
    outside.stale()
    got = await _list(c, "movie")
    assert [(i["name"], i["where"]) for i in got["items"]] == [("Amélie", "server"),
                                                               ("Dune", "disk")]  # fmt: skip
    assert got["server"] == "Plex"

    async def down(kind: str) -> tuple[str, list[dict[str, Any]]]:
        raise OSError("unreachable")

    outside.server_titles = down  # (a server down: what's on disk is still listed)
    outside.stale()
    await _names(c, "movie", ["Dune"])


async def test_delete_files_recycled_and_gone(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Delete files: what's listed in your folders goes to the recycle folder (as a title's
    files do), and it's no longer listed; one only on the media server, or not listed, isn't
    touched."""
    dest = await _dest(c, "movie")
    root = Path(dest["path"])
    _write(root, "Dune (2021) {tmdb-438631}/Dune (2021) Bluray-1080p.mkv", 300 * KB)
    _write(root, "Dune (2021) {tmdb-438631}/Dune.en.srt", 1 * KB)
    _write(root, "Amélie (2001) 720p.mkv", 200 * KB)
    outside = server.app.state.outside

    async def plex(kind: str) -> tuple[str, list[dict[str, Any]]]:
        return "Plex", [{"name": "Heat", "year": 1995, "tmdb_id": 949}]

    outside.server_titles = plex
    outside.stale()
    got = await _list(c, "movie")
    by = {i["name"]: i for i in got["items"]}
    assert set(by) == {"Amélie", "Dune", "Heat"}
    assert (by["Dune"]["paths"], by["Dune"]["files"]) == (["Dune (2021) {tmdb-438631}"], 1)
    assert by["Dune"]["size"] == 300 * KB and by["Amélie"]["paths"] == ["Amélie (2001) 720p.mkv"]

    keys = [by["Dune"]["key"], by["Amélie"]["key"], by["Heat"]["key"], "disk:x:../../etc"]
    r = await c.post("/library/not-in-fetchbox/delete", json={"kind": "movie", "keys": keys})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["deleted"] == 2
    assert sorted(f["name"] for f in out["failed"]) == ["Heat", "disk:x:../../etc"]
    assert not (root / "Dune (2021) {tmdb-438631}").exists()
    assert not (root / "Amélie (2001) 720p.mkv").exists()
    recycled = [p.name for p in (root / ".fetchbox-recycle").rglob("*")]
    assert "Dune (2021) {tmdb-438631}" in recycled and "Amélie (2001) 720p.mkv" in recycled
    await _names(c, "movie", ["Heat"])


async def test_a_plugin_kinds_folder_used_when_added(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Books, comics: a folder its plugin reads as a title (its search finding that very
    name) is listed; added with that folder, the files in it count."""
    from tests.test_plugin_pipeline import ZinesPlugin

    await server.app.state.plugins.host.load(ZinesPlugin)
    try:
        dest = await server.app.state.plugin_titles.folder("zines")
        root = Path(dest.path)
        (root / "Saga Collection").mkdir()
        (root / "Saga Collection" / "Saga 001 (2012) (Digital).cbz").write_bytes(b"x" * 10)
        (root / "Saga Collection" / "notes.txt").write_bytes(b"z")
        (root / "Nothing Here").mkdir()  # (none of the kind's files)
        got = await _list(c, "zines")
        [item] = got["items"]
        assert (item["name"], item["where"], item["folder"]) == ("Saga", "disk", "Saga Collection")
        assert item["hit"]["ref"] == "saga" and item["library_path"] == dest.path
        assert (item["paths"], item["files"], item["size"]) == (["Saga Collection"], 1, 10)

        r = await c.post("/plugins/kinds/zines/titles",
                         json={"ref": "saga", "title_folder": "Saga Collection"})  # fmt: skip
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        items = (await c.get(f"/plugins/titles/{tid}/items")).json()
        assert [(i["number"], i["state"]) for i in items] == [(1.0, "acquired"), (2.0, "missing")]
        await _names(c, "zines", [])
        # new issues go in that folder too, named as the naming names them
        from fetchbox.modules.media.models import Title, WantedItem

        async with server.app.state.fb.db.sessionmaker() as s:
            t = await s.get(Title, tid)
            ws = list((await s.execute(
                select(WantedItem).where(WantedItem.title_id == tid))).scalars())  # fmt: skip
        assert t is not None and t.folder == "Saga Collection"
        name = await server.app.state.plugin_pipeline.name_for(t, ws[1:], ".cbz")
        assert name is not None and name.startswith("Saga Collection/") and "/" not in name[16:]
    finally:
        await server.app.state.plugins.host.unload("zines")


async def test_music_by_artist(c: httpx.AsyncClient, server: Running) -> None:
    """An artist's albums in your music folder: one card, the artist's, with how many albums
    are there; once the artist is in Fetchbox, not listed (its own look finds the rest)."""
    import json

    from fetchbox.modules.library.music_files import TagValues, write_tags
    from tests.test_music_files import AUDIO
    from tests.test_musicbrainz import ARTIST, FIX, fake_mb

    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    dest = await _dest(c, "music")
    root = Path(dest["path"])
    tracks = [t["title"] for t in json.loads((FIX / "rels.json").read_text())["releases"][0][
        "media"][0]["tracks"]]  # fmt: skip
    for i, name in enumerate(tracks, 1):
        p = root / "Portishead" / "Dummy (1994)" / f"{i:02d} - {name}.flac"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((AUDIO / "flac16_1s.flac").read_bytes())
        write_tags(p, TagValues(artist="Portishead", album="Dummy", year=1994, title=name,
                                track=i, tracks=len(tracks), disc=1, discs=1, artist_mbid=ARTIST,
                                album_mbid="48140466-cff6-3222-bd55-63c27e43190d"))  # fmt: skip
    third = root / "Portishead" / "Third (2008)" / "01 - Silence.mp3"
    third.parent.mkdir(parents=True)
    third.write_bytes((AUDIO / "mp3_320_1s.mp3").read_bytes())

    [artist] = (await _list(c, "music"))["items"]
    assert (artist["name"], artist["albums"], artist["artist_mbid"]) == ("Portishead", 2, ARTIST)
    assert artist["where"] == "disk" and artist["library_path"] == dest["path"]
    # (what Delete files would delete: their album folders; Add uses the artist's folder)
    assert sorted(artist["paths"]) == ["Portishead/Dummy (1994)", "Portishead/Third (2008)"]
    assert artist["folder"] == "Portishead" and artist["files"] == len(tracks) + 1

    r = await c.post("/library/import", json={"destination_id": dest["id"], "items": [{
        "folder": "Portishead/Dummy (1994)", "files": [
            f"Portishead/Dummy (1994)/{i:02d} - {n}.flac" for i, n in enumerate(tracks, 1)],
        "artist_mbid": ARTIST, "album_mbid": "48140466-cff6-3222-bd55-63c27e43190d"}]})  # fmt: skip
    assert not (await _job(c, r.json()["id"]))["result"]["skipped"]
    await _names(c, "music", [])


async def test_read_again_after_a_change_on_a_fresh_machine(monkeypatch: Any) -> None:
    """A change has the list read again however long the computer has been on (a clock
    since boot, minutes on a fresh machine, is no sign of being stale); one during a read
    too."""
    import asyncio
    from types import SimpleNamespace

    from fetchbox.core.events import EventBus
    from fetchbox.modules.library import outside as mod

    monkeypatch.setattr(mod, "time", SimpleNamespace(monotonic=lambda: 60.0))  # (up a minute)
    reads: list[int] = []
    gate = asyncio.Event()

    class Fake(mod.NotInFetchbox):
        async def read(self, kind: str) -> mod.OutsideOut:
            reads.append(len(reads))
            if len(reads) == 2:
                await gate.wait()
            return mod.OutsideOut(kind=kind, reading=False, items=[])

    svc = Fake(None, EventBus(), None, None, None)  # type: ignore[arg-type]

    async def settled() -> mod.OutsideOut:
        while True:
            got = await svc.get("movie")
            if not got.reading:
                return got
            await asyncio.sleep(0.01)

    await settled()
    assert reads == [0]
    svc.stale()
    await svc.get("movie")  # (read 2 starts, and waits)
    await asyncio.sleep(0.01)
    svc.stale()  # (a change while it reads)
    gate.set()
    await settled()
    assert len(reads) == 3  # (read once more: what read 2 saw was already old)


async def test_read_again_soon_when_musicbrainz_was_too_busy(monkeypatch: Any) -> None:
    """MusicBrainz too busy to look some albums up (it often is): those aren't listed, so
    the list is read again in minutes, not hours; a read where it answered is kept."""
    import asyncio
    from types import SimpleNamespace

    from fetchbox.core.events import EventBus
    from fetchbox.modules.library import outside as mod

    now = [1000.0]
    monkeypatch.setattr(mod, "time", SimpleNamespace(monotonic=lambda: now[0]))
    busy = [True]
    scans: list[int] = []

    class Existing:
        async def scan(self, _dest: str) -> dict[str, Any]:
            scans.append(1)
            album = {"status": "new", "match": None, "confidence": "none", "files": []}
            return {"items": [{**album, "error": "MusicBrainz is busy"} if busy[0] else album]}

    class Storage:
        async def destinations(self, _kind: str) -> list[Any]:
            return [SimpleNamespace(id="d1", status="online", path="/music", name="Music")]

    svc = mod.NotInFetchbox(None, EventBus(), Existing(), Storage(), None)  # type: ignore[arg-type]

    async def settled() -> None:
        while True:
            if not (await svc.get("music")).reading:
                return
            await asyncio.sleep(0.01)

    await settled()
    assert len(scans) == 1
    now[0] += mod.KEEP_UNFINISHED - 1
    await settled()
    assert len(scans) == 1  # (not straight away)
    busy[0] = False
    now[0] += 2
    await settled()
    assert len(scans) == 2  # (minutes later: read again)
    now[0] += mod.KEEP_UNFINISHED * 3
    await settled()
    assert len(scans) == 2  # (everything looked up: kept for hours again)


async def test_compilations_one_card_deleted_never_added() -> None:
    """Various Artists' albums (The Classical Experience 2): nobody's to add, so one card
    for a library folder's compilations, with what Delete files would delete; an artist's
    album beside them is still the artist's."""
    from types import SimpleNamespace

    from fetchbox.core.events import EventBus
    from fetchbox.modules.library import outside as mod

    def album(folder: str, artist: str, files: int, **more: Any) -> dict[str, Any]:
        return {"folder": folder, "artist": artist, "status": "new", "match": None,
                "confidence": "none", "artist_mbid": None,
                "files": [{"path": f"{folder}/{n:02d}.flac", "size": 10} for n in range(files)],
                **more}  # fmt: skip

    class Existing:
        async def scan(self, _dest: str) -> dict[str, Any]:
            return {"items": [
                album("Various Artists/The Classical Experience 2", "Various Artists", 20),
                album("Various Artists/Now That's What I Call Music 50", "VA", 18),
                album("Compilations/Pure Moods", "Compilations", 16),
                album("Tagged/Classic FM Hall of Fame", "Someone",  12,
                      artist_mbid="89ad4ac3-39f7-470e-963a-56509c546377"),
                album("Various Artists/Already in", "Various Artists", 5, status="imported"),
                album("Nobody Known/Some Album", "Nobody Known", 9),  # (not found: not listed)
            ]}  # fmt: skip

    class Storage:
        async def destinations(self, _kind: str) -> list[Any]:
            return [SimpleNamespace(id="d1", status="online", path="/music", name="Music")]

    svc = mod.NotInFetchbox(None, EventBus(), Existing(), Storage(), None)  # type: ignore[arg-type]
    [card] = (await svc.read("music")).items
    assert (card.name, card.compilations, card.albums, card.files) == ("Compilations", True, 4, 66)
    assert card.key == "disk:d1:compilations" and card.artist_mbid is None
    assert sorted(card.paths) == ["Compilations/Pure Moods", "Tagged/Classic FM Hall of Fame",
                                  "Various Artists/Now That's What I Call Music 50",
                                  "Various Artists/The Classical Experience 2"]  # fmt: skip
    assert card.library_path == "/music" and card.destination_id == "d1"
