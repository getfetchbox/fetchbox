"""TV import: a season pack, a multi-episode file, a missing episode, episode naming."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from fetchbox.modules.library.service import file_episodes, release_episodes
from fetchbox.modules.releases.parser import parse_release
from fetchbox.providers.download_clients import DownloadClientError
from fetchbox.providers.download_clients.builtin import BuiltinClient
from tests.conftest import Running
from tests.fake_torznab import Item
from tests.pipeline import Fakes, _indexer, standard_hd
from tests.torrents import Made, digest, make_torrent, seeder, until

PACK = "Severance.S01.1080p.WEB-DL.DDP5.1.H.264-NTb"
KB = 1024


def _files() -> dict[str, int]:
    files = {
        f"Severance.S01E0{n}.1080p.WEB-DL.DDP5.1.H.264-NTb.mkv": (100 + n) * KB
        for n in (1, 2, 3, 4, 7, 8)
    }
    files["Severance.S01E05E06.1080p.WEB-DL.DDP5.1.H.264-NTb.mkv"] = 300 * KB
    files["Sample/severance.s01e01.sample.mkv"] = 20 * KB
    files[f"{PACK}.nfo"] = 1 * KB
    return files  # no E09: it isn't in this pack


@pytest.fixture
def made(tmp_path: Path) -> Made:
    return make_torrent(tmp_path / "seedroot", PACK, _files())


@pytest.fixture
async def seed(made: Made) -> AsyncIterator[BuiltinClient]:
    s = await seeder(made)
    yield s
    await s.stop()


@pytest.fixture(autouse=True)
def fast(server: Running) -> None:
    server.app.state.downloads.poll_interval = 0.1
    server.app.state.library.sweep_interval = 0.2


def test_episode_numbers_from_file_names() -> None:
    assert file_episodes("Pack/Show.S01E05E06.720p.mkv", {}, {}) == [(1, 5), (1, 6)]
    assert file_episodes("S02E03.mkv", {}, {}) == [(2, 3)]
    assert file_episodes("Show - 1x04 - Title.mkv", {}, {}) == [(1, 4)]
    assert file_episodes(
        "Show.2024.05.17.mkv", {parse_release("x.2024.05.17").air_date: (3, 9)}, {}
    ) == [(3, 9)]
    assert file_episodes("[Group] Show - 13 [1080p].mkv", {}, {13: (1, 13)}) == [(1, 13)]
    assert file_episodes("Extras/Behind the scenes.mkv", {}, {}) == []
    assert release_episodes(parse_release("Show.S01E02.720p-G"), {}, {}) == [(1, 2)]


async def test_season_pack_import(
    c: httpx.AsyncClient,
    fakes: Fakes,
    server: Running,
    made: Made,
    seed: BuiltinClient,
    settings: Any,
) -> None:
    await _indexer(c, fakes, "one", [Item(PACK, magnet=made.magnet, infohash=made.info_hash,
                                         size=2_000_000_000, category=5040)])  # fmt: skip
    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    r = await c.post("/titles", json=body)
    t = r.json()
    res = (await c.get("/releases", params={"title_id": t["id"], "season": 1})).json()
    [rel] = [x for x in res["releases"] if x["candidate"]["title"] == PACK]
    assert rel["accepted"], rel["rejections"]
    assert (await c.post("/grabs", json={"release_id": rel["release_id"]})).status_code == 201

    async def downloading() -> bool:
        return any(d["status"] == "downloading" for d in (await c.get("/downloads")).json())

    await until(downloading, within=20)
    engine = next(x for x in server.app.state.downloads.clients.values()
                  if isinstance(x, BuiltinClient))  # fmt: skip
    engine.connect_peer(made.info_hash, "127.0.0.1", seed.listen_port or 0)

    async def imported() -> bool:
        # A single loopback connect sometimes fails on Windows: keep offering the seeder.
        with contextlib.suppress(DownloadClientError):  # gone once filed (no seeding)
            engine.connect_peer(made.info_hash, "127.0.0.1", seed.listen_port or 0)
        imports = (await c.get("/imports")).json()
        return bool(imports) and imports[0]["status"] == "imported"

    await until(imported, within=90)
    seasons = (await c.get(f"/titles/{t['id']}/episodes")).json()
    s1 = {e["number"]: e["wanted"] for e in seasons[0]["episodes"]}
    assert all(s1[n]["state"] == "acquired" and s1[n]["lock"] == "acquired" for n in range(1, 9))
    assert s1[9]["state"] == "missing" and s1[9]["next_search_at"] is None  # search again

    files = {f["relative_path"]: f for f in (await c.get(f"/titles/{t['id']}/files")).json()}
    base = "Severance (2022) {tvdb-371980}/Season 01/"
    assert sorted(files) == sorted(
        [
            base + "Severance - S01E01 - Ep 1 [WEBDL-1080p].mkv",
            base + "Severance - S01E02 - Ep 2 [WEBDL-1080p].mkv",
            base + "Severance - S01E03 - Ep 3 [WEBDL-1080p].mkv",
            base + "Severance - S01E04 - Ep 4 [WEBDL-1080p].mkv",
            base + "Severance - S01E05-E06 - Ep 5 + Ep 6 [WEBDL-1080p].mkv",
            base + "Severance - S01E07 - Ep 7 [WEBDL-1080p].mkv",
            base + "Severance - S01E08 - Ep 8 [WEBDL-1080p].mkv",
        ]
    )
    multi = files[base + "Severance - S01E05-E06 - Ep 5 + Ep 6 [WEBDL-1080p].mkv"]
    assert sorted(multi["wanted_item_ids"]) == sorted([s1[5]["id"], s1[6]["id"]])
    library = settings.downloads_dir / "TV"
    placed = library / base / "Severance - S01E03 - Ep 3 [WEBDL-1080p].mkv"
    assert digest(placed.read_bytes()) == digest(
        made.payload["Severance.S01E03.1080p.WEB-DL.DDP5.1.H.264-NTb.mkv"]
    )
    # the pack's episodes were filed in place: nothing of them is left in .incomplete,
    # and only the extras (sample, .nfo) wait there, out of sight
    left = [p.name for p in (library / ".incomplete").rglob("*") if p.is_file()]
    assert not [n for n in left if n.endswith(".mkv") and "sample" not in n.lower()], left
    visible = [p for p in library.rglob("*") if p.is_file() and ".incomplete" not in p.parts]
    assert not [p for p in visible if "sample" in p.name.lower() or p.suffix == ".nfo"]
    hist = (await c.get("/history", params={"type": "failed"})).json()["items"]
    assert [h["data"]["reason"] for h in hist] == ["not in the download"]


async def test_replacing_one_episode_of_a_multi_episode_file(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, settings: Any
) -> None:
    """An upgrade for E05 alone must not delete the old E05E06 file: E06 still needs it."""
    from types import SimpleNamespace

    from sqlalchemy import select

    from fetchbox.modules.library.models import MediaFile, MediaFileItem
    from fetchbox.modules.releases.parser import parse_release

    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    seasons = (await c.get(f"/titles/{t['id']}/episodes")).json()
    e5, e6 = (seasons[0]["episodes"][4]["wanted"]["id"], seasons[0]["episodes"][5]["wanted"]["id"])
    lib = server.app.state.library
    dest = await server.app.state.storage.default_destination("series")
    old_rel = "Severance/Season 01/Severance - S01E05-E06.mkv"
    old_path = Path(dest.path) / old_rel
    old_path.parent.mkdir(parents=True, exist_ok=True)
    old_path.write_bytes(b"old")
    async with server.app.state.fb.db.sessionmaker() as s:
        mf = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id,
                       relative_path=old_rel, size=3, quality={"name": "HDTV-720p"})  # fmt: skip
        s.add(mf)
        await s.flush()
        s.add_all([MediaFileItem(media_file_id=mf.id, wanted_item_id=w) for w in (e5, e6)])
        await s.commit()
        old_id = mf.id
    new_rel = "Severance/Season 01/Severance - S01E05.mkv"
    new_path = Path(dest.path) / new_rel
    new_path.write_bytes(b"new")
    item5 = await server.app.state.media.get_wanted(e5)
    parsed = parse_release("Severance.S01E05.1080p.WEB-DL-NTb")
    await lib._record(
        SimpleNamespace(id="d"), SimpleNamespace(release_title="x"), await
        server.app.state.media.get_title(t["id"]), dest, [item5], new_rel, new_path,
        "hardlink", parsed, "WEBDL-1080p", 0, None, "x.mkv",
    )  # fmt: skip
    assert old_path.exists()  # still E06's file
    async with server.app.state.fb.db.sessionmaker() as s:
        q = select(MediaFileItem.wanted_item_id).where(MediaFileItem.media_file_id == old_id)
        serves = set((await s.execute(q)).scalars())
        assert serves == {e6}
        assert await s.get(MediaFile, old_id) is not None


async def test_an_upgrade_removes_the_old_file_only_once_saved(
    c: httpx.AsyncClient, server: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old file goes after the new one is saved, never before: when saving fails, the
    old file and its record both stay (not a record of a file that's gone)."""
    from types import SimpleNamespace

    from sqlalchemy import select

    from fetchbox.modules.library import service as library_service
    from fetchbox.modules.library.models import MediaFile, MediaFileItem

    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    seasons = (await c.get(f"/titles/{t['id']}/episodes")).json()
    e1 = seasons[0]["episodes"][0]["wanted"]["id"]
    lib, media = server.app.state.library, server.app.state.media
    dest = await server.app.state.storage.default_destination("series")
    old_rel = "Severance/Season 01/Severance - S01E01 - WEBRip.mkv"
    old_path = Path(dest.path) / old_rel
    old_path.parent.mkdir(parents=True, exist_ok=True)
    old_path.write_bytes(b"old")
    async with server.app.state.fb.db.sessionmaker() as s:
        mf = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id,
                       relative_path=old_rel, size=3, quality={"name": "WEBRip-1080p"})  # fmt: skip
        s.add(mf)
        await s.flush()
        s.add(MediaFileItem(media_file_id=mf.id, wanted_item_id=e1))
        await s.commit()
        old_id = mf.id
    new_rel = "Severance/Season 01/Severance - S01E01 - WEBDL.mkv"
    new_path = Path(dest.path) / new_rel
    new_path.write_bytes(b"new")

    async def record() -> Any:
        return await lib._record(
            SimpleNamespace(id="d"), SimpleNamespace(release_title="x"),
            await media.get_title(t["id"]), dest, [await media.get_wanted(e1)], new_rel,
            new_path, "hardlink", parse_release("Severance.S01E01.1080p.WEB-DL-NTb"),
            "WEBDL-1080p", 0, None, "x.mkv",
        )  # fmt: skip

    def save_fails(**_: Any) -> Any:
        raise RuntimeError("the save failed")

    with monkeypatch.context() as m:  # the save fails partway (as a locked database would)
        m.setattr(library_service, "HistoryEvent", save_fails)
        with pytest.raises(RuntimeError, match="the save failed"):
            await record()
    assert old_path.read_bytes() == b"old"  # still there, and still the episode's file
    async with server.app.state.fb.db.sessionmaker() as s:
        q = select(MediaFileItem.wanted_item_id).where(MediaFileItem.media_file_id == old_id)
        assert set((await s.execute(q)).scalars()) == {e1}

    _, replaced, _ = await record()  # saved: now the old one goes (to the recycle folder)
    assert replaced == [old_rel] and not old_path.exists() and new_path.exists()
    async with server.app.state.fb.db.sessionmaker() as s:
        assert await s.get(MediaFile, old_id) is None


async def _own_file(server: Running, c: httpx.AsyncClient) -> tuple[Any, Any, Any, Path, str]:
    """Severance S01E01 with its file in the library (recorded), as after an import."""
    from fetchbox.modules.library.models import MediaFile, MediaFileItem
    from fetchbox.providers.storage.local import quick_hash

    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    seasons = (await c.get(f"/titles/{t['id']}/episodes")).json()
    e1 = seasons[0]["episodes"][0]["wanted"]["id"]
    dest = await server.app.state.storage.default_destination("series")
    rel = "Severance/Season 01/Severance - S01E01 - Good News About Hell [WEBDL-1080p].mkv"
    path = Path(dest.path) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"the old copy")
    async with server.app.state.fb.db.sessionmaker() as s:
        mf = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id,
                       relative_path=rel, size=12, quality={"name": "WEBDL-1080p"},
                       quick_hash=quick_hash(path))  # fmt: skip
        s.add(mf)
        await s.flush()
        s.add(MediaFileItem(media_file_id=mf.id, wanted_item_id=e1))
        await s.commit()
    item = await server.app.state.media.get_wanted(e1)
    return t, dest, item, path, rel


async def test_a_replacement_named_like_the_old_file_replaces_it(
    c: httpx.AsyncClient, server: Running, tmp_path: Path
) -> None:
    """Replace on an episode, a release of the same quality: the new file has the old
    one's name. The old one (the episode's own) goes to the recycle folder and the new
    one takes its place, rather than the import stopping on "a different file"."""
    t, dest, item, path, rel = await _own_file(server, c)
    src = tmp_path / "Severance.S01E01.1080p.WEB-DL-OTHER.mkv"
    src.write_bytes(b"the new copy, a bit longer")
    lib = server.app.state.library
    await lib._place(src, path, dest, None, None, items=[item])
    assert path.read_bytes() == b"the new copy, a bit longer"
    recycled = [p for p in (Path(dest.path) / ".fetchbox-recycle").rglob("*") if p.is_file()]
    assert [(p.name, p.read_bytes()) for p in recycled] == [(path.name, b"the old copy")]
    # its record says it replaced the old copy (history: upgraded, not imported)
    from types import SimpleNamespace

    _, replaced, _ = await lib._record(
        SimpleNamespace(id="d"), SimpleNamespace(release_title="x"),
        await server.app.state.media.get_title(t["id"]), dest, [item], rel, path, "copy",
        parse_release("Severance.S01E01.1080p.WEB-DL-OTHER"), "WEBDL-1080p", 0, None, "x.mkv",
    )  # fmt: skip
    assert replaced == [rel]


async def test_a_file_that_isnt_the_episodes_is_never_replaced(
    c: httpx.AsyncClient, server: Running, tmp_path: Path
) -> None:
    """A different file Fetchbox doesn't know as these episodes' own stays: the import
    stops and says so, as ever."""
    from fetchbox.modules.library.service import ImportProblem

    _, dest, item, path, _ = await _own_file(server, c)
    stranger = path.with_name("Severance - S01E02 - Half Loop [WEBDL-1080p].mkv")
    stranger.write_bytes(b"someone else's")
    src = tmp_path / "new.mkv"
    src.write_bytes(b"new")
    with pytest.raises(ImportProblem, match="a different file already exists"):
        await server.app.state.library._place(src, stranger, dest, None, None, items=[item])
    assert stranger.read_bytes() == b"someone else's"


async def test_a_replacement_that_fails_puts_the_old_file_back(
    c: httpx.AsyncClient, server: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fetchbox.modules.library.service import ImportProblem

    _, dest, item, path, _ = await _own_file(server, c)
    lib = server.app.state.library
    src = tmp_path / "new.mkv"
    src.write_bytes(b"new and different")

    async def fails(*_: Any, **__: Any) -> str:
        raise ImportProblem("could not place the file: disk full")

    monkeypatch.setattr(lib, "_put", fails)
    with pytest.raises(ImportProblem, match="disk full"):
        await lib._place(src, path, dest, None, None, items=[item])
    assert path.read_bytes() == b"the old copy"
    assert not [p for p in Path(dest.path).rglob("*") if p.is_file() and p != path]


async def test_imports_stopped_on_their_own_file_are_tried_again(server: Running) -> None:
    """Imports that stopped on "a different file already exists" before this fix are tried
    once more when Fetchbox starts; other stopped imports stay as they are."""
    from fetchbox.modules.downloads.models import Download
    from fetchbox.modules.releases.models import Grab

    db = server.app.state.fb.db
    async with db.sessionmaker() as s:
        g = Grab(release={}, release_title="X", reason="manual", actor="t")
        s.add(g)
        await s.flush()
        stopped = "a different file already exists at /TV/x.mkv"
        mine = Download(grab_id=g.id, client_ref="a" * 40, media_kind="series",
                        name="3 Body Problem S01E01", status="completed",
                        import_status="skipped", import_error=stopped)  # fmt: skip
        other = Download(grab_id=g.id, client_ref="b" * 40, media_kind="series",
                         name="Other", status="completed",
                         import_status="skipped", import_error="the title was removed")  # fmt: skip
        s.add_all([mine, other])
        await s.commit()
        ids = mine.id, other.id
    assert await server.app.state.library.retry_replacements() == 1
    async with db.sessionmaker() as s:
        a, b = await s.get(Download, ids[0]), await s.get(Download, ids[1])
        assert a is not None and b is not None
        assert a.import_status in ("pending", "importing", "needs_attention", "skipped")
        assert a.import_status != "skipped" or a.import_error != mine.import_error
        assert b.import_status == "skipped"


async def test_delete_and_download_a_season_again(
    c: httpx.AsyncClient, server: Running, settings: Any
) -> None:
    """A season's "Delete and download again": the release its files came from (a pack:
    one release for them all) is blocklisted once, its files go to the recycle folder, its
    episodes are missing again, and one season search is queued (packs first). The other
    seasons are left alone; a season with nothing downloaded is a 409."""
    from fetchbox.modules.downloads.models import Download
    from fetchbox.modules.library.models import MediaFile, MediaFileItem
    from fetchbox.modules.media.models import HistoryEvent, WantedItem
    from fetchbox.modules.releases.models import Grab, GrabItem

    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    seasons = {s["number"]: s for s in (await c.get(f"/titles/{t['id']}/episodes")).json()}
    s1 = [e["wanted"]["id"] for e in seasons[1]["episodes"][:2]]
    s2 = seasons[2]["episodes"][0]["wanted"]["id"]
    dest = await server.app.state.storage.default_destination("series")
    db = server.app.state.fb.db
    paths = []
    async with db.sessionmaker() as s:
        g = Grab(release={"candidate": {"guid": "pack-guid"}}, release_title=PACK,
                 info_hash="c" * 40, reason="manual", actor="t")  # fmt: skip
        s.add(g)
        await s.flush()
        d = Download(grab_id=g.id, client_ref="c" * 40, media_kind="series", name=PACK,
                     status="completed", import_status="imported")  # fmt: skip
        s.add(d)
        await s.flush()
        for n, wid in enumerate([*s1, s2], start=1):
            rel = f"Severance/Season 0{1 if wid != s2 else 2}/E{n}.mkv"
            path = Path(dest.path) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * n)
            paths.append(path)
            mf = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id,
                           relative_path=rel, size=n, quality={"name": "WEBDL-1080p"})  # fmt: skip
            s.add(mf)
            await s.flush()
            s.add(MediaFileItem(media_file_id=mf.id, wanted_item_id=wid))
            s.add(GrabItem(grab_id=g.id, wanted_item_id=wid))
            s.add(HistoryEvent(wanted_item_id=wid, title_id=t["id"], type="imported",
                               data={"download_id": d.id}))  # fmt: skip
            w = await s.get(WantedItem, wid)
            assert w is not None
            w.state, w.lock = "acquired", "acquired"
        await s.commit()

    r = await c.post(f"/titles/{t['id']}/seasons/1/redownload")
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["episodes"] == 2 and out["search_job_id"]
    listed = (await c.get(f"/titles/{t['id']}/episodes")).json()
    now = {e["wanted"]["id"]: e["wanted"] for x in listed for e in x["episodes"]}
    assert all(now[w]["state"] == "missing" and now[w]["lock"] is None for w in s1)
    assert not paths[0].exists() and not paths[1].exists() and paths[2].exists()
    [b] = (await c.get("/blocklist")).json()  # one entry for the pack, not one per episode
    assert b["release_title"] == PACK and b["reason"] == "redownload"
    assert now[s2]["state"] == "acquired"
    # nothing downloaded in it (any more): nothing to do again
    assert (await c.post(f"/titles/{t['id']}/seasons/1/redownload")).status_code == 409
    assert (await c.post(f"/titles/{t['id']}/seasons/9/redownload")).status_code == 404


async def test_choose_a_release_for_a_whole_show(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """The title page's Choose a release for a series: the indexers are asked for the
    show (no season), so complete-series packs come back beside season packs; each is
    judged against every episode still to get."""
    host = await _indexer(c, fakes, "one", [
        Item("Severance.S01-S02.COMPLETE.1080p.WEB-DL.DDP5.1.H.264-NTb", size=40 * 2**30,
             infohash="a" * 40, category=5040),
        Item(PACK, size=20 * 2**30, infohash="b" * 40, category=5040),
    ])  # fmt: skip
    assert host
    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    r = await c.get("/releases", params={"title_id": t["id"]})
    assert r.status_code == 200, r.text
    titles = {x["candidate"]["title"] for x in r.json()["releases"]}
    assert "Severance.S01-S02.COMPLETE.1080p.WEB-DL.DDP5.1.H.264-NTb" in titles and PACK in titles
    q = fakes.torznab["one"].last("tvsearch")
    assert "season" not in q and "ep" not in q  # the show, not one season of it
    movie = {"kind": "movie", "tmdb_id": 438631, "search": False}
    m = (await c.post("/titles", json=movie)).json()
    assert (await c.get("/releases", params={"title_id": m["id"]})).status_code == 200
