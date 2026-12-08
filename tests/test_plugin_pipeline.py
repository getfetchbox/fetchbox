"""A plugin media kind through the whole pipeline: a real torrent of an issue is searched
for in the kind's categories, chosen by the kind's parser, grabbed, downloaded by the
built-in engine from a local seeder, picked by the kind, named by its naming and filed."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from fetchbox.providers.download_clients.builtin import BuiltinClient
from fetchbox_plugin import (
    Hit,
    Item,
    MediaKind,
    Naming,
    Parsed,
    Plugin,
    Qualities,
    TitleDetails,
)
from tests.conftest import Running
from tests.fake_torznab import Item as Release
from tests.pipeline import Fakes, _indexer
from tests.test_library_api import _engine
from tests.torrents import Made, make_torrent, seeder, until

NAME = "Saga 001 (2012) (Digital)"
ISSUE = re.compile(r"^(?P<t>.+?) (?P<n>\d{3}) \((?P<y>\d{4})\)")


class Zines(MediaKind):
    id = "zines"
    name = "Zines"
    levels = ("series", "issue")
    file_types = frozenset({".cbz"})
    qualities = Qualities(["CBZ", "CBR"])
    naming = Naming("{series} #{issue}", tokens={"series", "issue"})
    categories = (7030,)

    async def search(self, ctx: Any, text: str) -> list[Hit]:
        return [Hit("saga", "Saga", 2012)]

    async def title(self, ctx: Any, ref: str) -> TitleDetails:
        return TitleDetails(ref, "Saga", 2012, items=[
            Item("i1", 1, "Chapter One", date(2012, 3, 14)),
            Item("i2", 2, "Chapter Two", date(2012, 4, 11)),
        ])  # fmt: skip

    def parse(self, release_name: str) -> Parsed | None:
        m = ISSUE.match(release_name)
        if not m:
            return None
        return Parsed(m["t"], (float(m["n"]),), year=int(m["y"]),
                      quality="CBZ" if "Digital" in release_name else "CBR")  # fmt: skip

    def name_tokens(self, title: TitleDetails, item: Item) -> dict[str, object]:
        return {"series": title.name, "issue": int(item.number or 0)}


class ZinesPlugin(Plugin):
    id = "zines"
    name = "Zines"
    contributes: ClassVar[list[type[Any]]] = [Zines]


@pytest.fixture
def issue(tmp_path: Path) -> Made:
    return make_torrent(tmp_path / "seedroot", NAME, {f"{NAME}.cbz": 300_000, "cover.jpg": 5_000})


@pytest.fixture
async def issue_seed(issue: Made) -> Any:
    s = await seeder(issue)
    yield s
    await s.stop()


async def test_an_issue_from_search_to_the_library(
    c: httpx.AsyncClient,
    fakes: Fakes,
    server: Running,
    issue: Made,
    issue_seed: BuiltinClient,
    settings: Any,
) -> None:
    await server.app.state.plugins.host.load(ZinesPlugin)
    try:
        ixr = await _indexer(c, fakes, "comics", [
            Release(NAME, magnet=issue.magnet, infohash=issue.info_hash),
            Release("Saga 001 (2012) (Scan)", infohash="b" * 40),  # worse quality: not chosen
            Release("Paper Girls 001 (2015) (Digital)", infohash="c" * 40),  # another series
        ])  # fmt: skip
        assert ixr["id"]
        tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
        r = await c.post(f"/plugins/titles/{tid}/search")
        assert r.status_code == 200, r.text
        assert r.json()["grabbed"] == 1 and r.json()["results"] == 3
        asked = [q for q in fakes.torznab["comics"].requests if q.url.params.get("t") == "search"]
        assert {q.url.params["q"] for q in asked} == {"Saga 1", "Saga 2"}  # the default queries
        assert all(q.url.params.get("cat") == "7030" for q in asked)  # in the kind's category

        first = (await c.get(f"/plugins/titles/{tid}/items")).json()[0]["id"]
        [g] = (await c.get("/grabs", params={"wanted_item_id": first})).json()
        assert g["release_title"] == NAME

        async def downloading() -> bool:
            return any(d["status"] == "downloading" for d in (await c.get("/downloads")).json())

        await until(downloading, within=20)

        async def acquired() -> bool:
            _engine(server).connect_peer(issue.info_hash, "127.0.0.1", issue_seed.listen_port or 0)
            items = (await c.get(f"/plugins/titles/{tid}/items")).json()
            return items[0]["state"] == "acquired"

        await until(acquired, within=60)
        items = (await c.get(f"/plugins/titles/{tid}/items")).json()
        assert [(i["number"], i["state"]) for i in items] == [(1.0, "acquired"), (2.0, "missing")]
        [f] = (await c.get(f"/titles/{tid}/files")).json()
        assert f["relative_path"] == "Saga #1.cbz" and f["quality"]["name"] == "CBZ"
        dest = next(d for d in (await c.get("/destinations")).json() if d["media_kind"] == "zines")
        assert (Path(dest["path"]) / "Saga #1.cbz").stat().st_size == 300_000
        assert not (Path(dest["path"]) / "cover.cbz").exists()  # only the issue was picked
    finally:
        await server.app.state.plugins.host.unload("zines")


async def test_choose_a_release_for_one_issue(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Choose a release (an issue): every release found, as a search judges them: the one
    it would take first, the others with why; any can be grabbed by hand."""
    await server.app.state.plugins.host.load(ZinesPlugin)
    try:
        await _indexer(c, fakes, "comics", [
            Release(NAME, infohash="a" * 40),
            Release("Saga 001 (2012) (Scan)", infohash="b" * 40),  # CBR: taken too, ranked lower
            Release("Saga 002 (2012) (Digital)", infohash="d" * 40),  # another issue
            Release("Paper Girls 001 (2015) (Digital)", infohash="c" * 40),  # another series
        ])  # fmt: skip
        tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
        first = (await c.get(f"/plugins/titles/{tid}/items")).json()[0]["id"]
        r = await c.get(f"/plugins/titles/{tid}/releases", params={"wanted_item_id": first})
        assert r.status_code == 200, r.text
        out = r.json()
        got = {x["candidate"]["title"]: x for x in out["releases"]}
        assert out["releases"][0]["candidate"]["title"] == NAME  # the best first
        assert got[NAME]["accepted"] and out["picks"] == [got[NAME]["release_id"]]
        assert got["Saga 001 (2012) (Scan)"]["accepted"]
        assert [x["code"] for x in got["Saga 002 (2012) (Digital)"]["rejections"]] == [
            "wrong_episode"
        ]
        assert [x["code"] for x in got["Paper Girls 001 (2015) (Digital)"]["rejections"]] == [
            "wrong_title"
        ]
        assert out["indexers_searched"] == 1 and out["failures"] == []
        # grabbed by hand, as a movie's is
        rid = got["Saga 001 (2012) (Scan)"]["release_id"]
        g = await c.post("/grabs", json={"release_id": rid})
        assert g.status_code in (200, 201), g.text
        [grab] = (await c.get("/grabs", params={"wanted_item_id": first})).json()
        assert grab["release_title"] == "Saga 001 (2012) (Scan)"
        bad = await c.get(f"/plugins/titles/{tid}/releases", params={"wanted_item_id": "nope"})
        assert bad.status_code == 404
    finally:
        await server.app.state.plugins.host.unload("zines")


async def test_files_already_there_count(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Rescan folder (and the Library check) for a plugin kind: files already in its title's
    folder that its plugin reads as its items count as in the library, where they are;
    others are left alone and listed."""
    await server.app.state.plugins.host.load(ZinesPlugin)
    try:
        tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
        dest = next(d for d in (await c.get("/destinations")).json() if d["media_kind"] == "zines")
        root = Path(dest["path"])
        (root / "Saga 001 (2012) (Digital).cbz").write_bytes(b"x" * 10)  # (the folder: root)
        (root / "Other 003 (2019).cbz").write_bytes(b"y")  # not Saga
        (root / "notes.txt").write_bytes(b"z")  # not the kind's file type
        r = await c.post(f"/titles/{tid}/rescan")
        assert r.status_code == 200, r.text
        assert r.json()["adopted"] == 1 and r.json()["unplaced"] == ["Other 003 (2019).cbz"]
        items = (await c.get(f"/plugins/titles/{tid}/items")).json()
        assert [(i["number"], i["state"]) for i in items] == [(1.0, "acquired"), (2.0, "missing")]
        [f] = (await c.get(f"/titles/{tid}/files")).json()
        assert (
            f["relative_path"] == "Saga 001 (2012) (Digital).cbz" and f["quality"]["name"] == "CBZ"
        )
        assert (await c.post(f"/titles/{tid}/rescan")).json()["adopted"] == 0  # (once)
        # the scheduled check looks at plugin kinds' titles too
        out = await server.app.state.existing.rescan_all()
        assert out["titles"] >= 1
    finally:
        await server.app.state.plugins.host.unload("zines")


async def test_a_kinds_folder_and_naming(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, tmp_path: Path
) -> None:
    """Settings > Library for a plugin kind: its folder and its naming (its plugin's, or
    another with its tokens), examples; files already there renamed to it when asked; a
    title's own folder chosen when adding it."""
    await server.app.state.plugins.host.load(ZinesPlugin)
    try:
        tid = (await c.post("/plugins/kinds/zines/titles", json={"ref": "saga"})).json()["id"]
        n = (await c.get("/plugins/kinds/zines/naming")).json()
        assert (n["pattern"], n["default"], n["chosen"]) == (
            "{series} #{issue}",
            "{series} #{issue}",
            False,
        )
        assert n["tokens"] == ["issue", "series"] and n["samples"][0] == "Saga #1.cbz"
        bad = await c.post(
            "/plugins/kinds/zines/naming/preview", json={"pattern": "{series} {nope}"}
        )
        assert bad.status_code == 422 and "{nope}" in bad.json()["detail"]
        p = (await c.post("/plugins/kinds/zines/naming/preview",
                          json={"pattern": "{series}/{series} - {issue:03}"})).json()  # fmt: skip
        assert p["samples"][0] == "Saga/Saga - 001.cbz" and not p["chosen"]
        # a file already there, counted; renamed to the new naming when asked
        root = Path(n["folder"]["path"])
        (root / "Saga 001 (2012) (Digital).cbz").write_bytes(b"x")
        assert (await c.post(f"/titles/{tid}/rescan")).json()["adopted"] == 1
        assert [x["new"] for x in (await c.get("/plugins/kinds/zines/rename")).json()] == [
            "Saga #1.cbz"
        ]
        r = await c.put(
            "/plugins/kinds/zines/naming", json={"pattern": "{series}/{series} - {issue:03}"}
        )
        assert r.status_code == 200 and r.json()["chosen"], r.text
        [step] = (await c.get("/plugins/kinds/zines/rename")).json()
        assert step["new"] == "Saga/Saga - 001.cbz"
        assert (await c.post("/plugins/kinds/zines/rename", json={})).status_code == 409  # (off)
        await c.patch("/system/config", json={"storage": {"rename_existing": True}})
        out = (await c.post("/plugins/kinds/zines/rename", json={})).json()
        assert [x["new"] for x in out["renamed"]] == ["Saga/Saga - 001.cbz"]
        assert (root / "Saga" / "Saga - 001.cbz").exists()
        # back to the plugin's own
        r = await c.put("/plugins/kinds/zines/naming", json={"pattern": None})
        assert not r.json()["chosen"] and r.json()["pattern"] == "{series} #{issue}"
        # a title's own folder, chosen adding it
        await c.delete(f"/titles/{tid}")
        mine = tmp_path / "My Zines"
        mine.mkdir()
        t2 = (await c.post("/plugins/kinds/zines/titles",
                           json={"ref": "saga", "folder": str(mine)})).json()["id"]  # fmt: skip
        folder = (await c.get(f"/titles/{t2}/folder")).json()
        assert Path(folder["library_folder_path"]) == mine and folder["own"]
    finally:
        await server.app.state.plugins.host.unload("zines")
