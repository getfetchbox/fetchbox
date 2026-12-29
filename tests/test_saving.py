"""Can save files: someone saves copies from the library to their own device, and can
request without a media server account. Links only theirs, resumable, counted as saved
only once every byte went out; "Until they've saved it"; never "In Plex" for them."""

from __future__ import annotations

import asyncio
import io
import time
import zipfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from fetchbox.core.db import utcnow
from fetchbox.modules.library.models import MediaFile, MediaFileItem
from fetchbox.modules.media.models import Album, Title, WantedItem
from fetchbox.modules.media_requests import saving
from fetchbox.modules.media_requests.models import MediaRequest
from fetchbox.modules.media_requests.saving import covers, merge, parse_range
from fetchbox.modules.profiles.models import QualityProfile
from tests.conftest import Running
from tests.pipeline import Fakes, standard_hd
from tests.test_requests import DUNE, _age, _arrive, _ask

HOST = "http://test"  # (a link is the whole path)
SIZE = 3 * 1024 * 1024 + 17  # (a few chunks, and an odd end)


@pytest.fixture(autouse=True)
def media_server(server: Running) -> Iterator[list[str]]:
    """No media server, unless a test connects one ("Plex")."""
    app = [""]

    async def got() -> tuple[str, str]:
        return ("plex", app[0]) if app[0] else ("", "")

    server.app.state.integrations.media_server = got
    yield app


async def _saver(
    server: Running, c: httpx.AsyncClient, name: str = "Bro", **body: Any
) -> tuple[httpx.AsyncClient, dict[str, Any]]:
    r = await c.post("/users", json={"name": name, **body})
    assert r.status_code == 201, r.text
    user = r.json()
    token = user["invite"].rsplit("/", 1)[1]
    ui = server.client("")
    await ui.__aenter__()
    r = await ui.post(f"/invites/{token}/password", json={"password": "family-pass"})
    assert r.status_code == 200, r.text
    ui.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return ui, user


async def _file(server: Running, title_id: str, data: bytes, rel: str) -> str:
    """A file of the title in its library folder (its wanted items acquired)."""
    st = server.app.state
    dest = await st.storage.default_destination("movie")
    on_disk = Path(dest.path) / rel
    on_disk.parent.mkdir(parents=True, exist_ok=True)
    on_disk.write_bytes(data)
    await _arrive(server, title_id)
    async with st.fb.db.sessionmaker() as s:
        item = await s.scalar(select(WantedItem.id).where(WantedItem.title_id == title_id))
        quality = {"name": "WEBDL-1080p", "resolution": 1080}
        f = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id, relative_path=rel,
                      size=len(data), quality=quality)  # fmt: skip
        s.add(f)
        await s.flush()
        s.add(MediaFileItem(media_file_id=f.id, wanted_item_id=item))
        await s.commit()
        return f.id


def _going(server: Running, user_id: str, title_id: str | None) -> dict[str, Any]:
    """Someone saving one of the title's files right now (as a save under way says)."""
    entry = {"user_id": user_id, "user": "x", "name": "x", "title_id": title_id,
             "started_at": utcnow(), "seen": time.monotonic()}  # fmt: skip
    server.app.state.saves._going.append(entry)
    return entry


async def _until(check: Any) -> None:
    for _ in range(100):
        if await check():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("never happened")


def test_byte_spans() -> None:
    assert merge([], 0, 10) == [[0, 10]]
    assert merge([[0, 10]], 20, 30) == [[0, 10], [20, 30]]
    assert merge([[0, 10], [20, 30]], 10, 20) == [[0, 30]]
    assert covers([[0, 30]], 30) and not covers([[0, 29]], 30) and not covers([[1, 30]], 30)
    assert parse_range(None, 100) is None
    assert parse_range("bytes=10-", 100) == (10, 100)
    assert parse_range("bytes=10-19", 100) == (10, 20)
    assert parse_range("bytes=-5", 100) == (95, 100)
    assert parse_range("bytes=90-500", 100) == (90, 100)
    with pytest.raises(ValueError):
        parse_range("bytes=100-", 100)


async def test_no_media_server_they_request_and_save_it(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    await standard_hd(c)
    bro, user = await _saver(server, c)  # (Can save files: on for someone new)
    assert user["can_save"] and user["media_user"] is None
    got = (await bro.get("/requests/options")).json()
    assert got["cant_request"] is None and got["can_save"] and not got["on_server"]
    assert not got["until_watched"]
    await c.patch(f"/users/{user['id']}", json={"auto_approve": True})
    r = await bro.post("/requests", json=_ask(keep="saved"))
    assert r.status_code == 201, r.text
    req = r.json()
    data = bytes(range(256)) * (SIZE // 256) + b"x" * (SIZE % 256)
    await _file(server, req["title_id"], data, "Dune (2021)/Dune (2021) 1080p.mkv")
    svc = server.app.state.requests
    await svc.tick()
    texts = [n["text"] for n in (await bro.get("/notices")).json()["items"]]
    assert any("Dune is ready to save" in t for t in texts), texts
    files = (await bro.get("/requests/files", params={"title_id": req["title_id"]})).json()
    assert [(f["label"], f["size"], f["saved_at"]) for f in files] == [("1080p", SIZE, None)]
    link = (await bro.post("/requests/files/link", json={
        "title_id": req["title_id"], "target": "file", "id": files[0]["id"]})).json()  # fmt: skip
    assert link["name"] == "Dune (2021) 1080p.mkv"
    async with server.client("") as anyone:  # (the link is enough: a browser's download)
        part = await anyone.get(HOST + link["url"], headers={"Range": "bytes=0-999"})
        assert part.status_code == 206 and part.content == data[:1000]
        assert part.headers["content-range"] == f"bytes 0-999/{SIZE}"
        assert "attachment" in part.headers["content-disposition"]
        await asyncio.sleep(0.1)
        # only part of it went out: not saved yet
        assert (await bro.get("/requests/mine")).json()[0]["saved_at"] is None
        rest = await anyone.get(HOST + link["url"], headers={"Range": "bytes=1000-"})
        assert rest.status_code == 206 and part.content + rest.content == data

    async def saved() -> bool:
        return (await bro.get("/requests/mine")).json()[0]["saved_at"] is not None

    await _until(saved)
    mine = (await bro.get("/requests/mine")).json()[0]
    files = (await bro.get("/requests/files", params={"title_id": req["title_id"]})).json()
    assert files[0]["saved_at"]
    # until they've saved it: removed 2 days after (time to save it again)
    async with server.app.state.fb.db.sessionmaker() as s:
        row = await s.get(MediaRequest, mine["id"])
        assert row is not None and row.expires_at is not None and row.saved_at is not None
        assert abs(row.expires_at - row.saved_at - timedelta(days=2)) < timedelta(seconds=5)
    acts = (await c.get("/activity")).json()
    assert any("Bro saved Dune (2021) 1080p.mkv" in str(a) for a in acts["items"]), acts
    # turned off: the link stops working at once, and they can't make another
    await c.patch(f"/users/{user['id']}", json={"can_save": False})
    async with server.client("") as anyone:
        assert (await anyone.get(HOST + link["url"])).status_code in (403, 410)
    r = await bro.get("/requests/files", params={"title_id": req["title_id"]})
    assert r.status_code == 403


async def test_nothing_is_removed_while_its_being_saved(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    await standard_hd(c)
    bro, user = await _saver(server, c)
    await c.patch(f"/users/{user['id']}", json={"auto_approve": True})
    req = (await bro.post("/requests", json=_ask(keep="days", keep_days=30))).json()
    await _file(server, req["title_id"], b"z" * 1000, "Dune (2021)/Dune (2021).mkv")
    svc = server.app.state.requests
    await svc.tick()
    saves = server.app.state.saves
    entry = _going(server, user["id"], req["title_id"])  # (someone's saving it right now)
    await _age(server, req["id"], expires_at=utcnow() - timedelta(minutes=1))
    await svc.tick()
    mine = (await bro.get("/requests/mine")).json()[0]
    assert mine["state"] == "approved"  # (looked at again in an hour)
    saves._going.remove(entry)
    await _age(server, req["id"], expires_at=utcnow() - timedelta(minutes=1))
    assert (await svc.tick())["removed"] == 1


async def test_two_saves_at_once_per_person(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    await standard_hd(c)
    bro, user = await _saver(server, c)
    await c.patch(f"/users/{user['id']}", json={"auto_approve": True})
    req = (await bro.post("/requests", json=_ask())).json()
    fid = await _file(server, req["title_id"], b"z" * 1000, "Dune (2021)/Dune (2021).mkv")
    link = (await bro.post("/requests/files/link", json={
        "title_id": req["title_id"], "target": "file", "id": fid})).json()  # fmt: skip
    _going(server, user["id"], None)
    _going(server, user["id"], None)
    async with server.client("") as anyone:
        r = await anyone.get(HOST + link["url"])
        assert r.status_code == 429 and "already saving 2" in r.json()["detail"]
    server.app.state.saves._going[:] = []


async def test_a_save_that_cant_start_or_never_gets_going_doesnt_stick(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file gone since its link, or a save that never sent anything: neither keeps
    counting (the person's two at once, the title "being saved")."""
    await standard_hd(c)
    bro, user = await _saver(server, c)
    await c.patch(f"/users/{user['id']}", json={"auto_approve": True})
    req = (await bro.post("/requests", json=_ask())).json()
    rel = "Dune (2021)/Dune (2021).mkv"
    fid = await _file(server, req["title_id"], b"z" * 1000, rel)
    ask = {"title_id": req["title_id"], "target": "file", "id": fid}
    saves = server.app.state.saves
    link = (await bro.post("/requests/files/link", json=ask)).json()
    dest = await server.app.state.storage.default_destination("movie")
    (Path(dest.path) / rel).unlink()  # (gone since)
    async with server.client("") as anyone:
        for _ in range(3):
            assert (await anyone.get(HOST + link["url"])).status_code == 404
    assert saves.now == [] and not saves.busy(req["title_id"])
    # a save started but never sent: counted for a while, then not
    (Path(dest.path) / rel).write_bytes(b"z" * 1000)
    row, who = await saves.by_token(link["url"].rsplit("/", 1)[1])
    body = await saves.send_file(row, who, 0, 1000)  # (never read)
    assert saves.busy(req["title_id"]) and len(saves.now) == 1
    monkeypatch.setattr(saving, "STALE", 0.0)
    await asyncio.sleep(0.01)
    assert saves.now == [] and not saves.busy(req["title_id"])
    del body


async def _album(server: Running) -> tuple[str, Path]:
    """An artist with one album of two tracks in the library; (its id, the folder)."""
    st = server.app.state
    dest = await st.storage.default_destination("music")
    async with st.fb.db.sessionmaker() as s:
        profile = await s.scalar(
            select(QualityProfile.id).where(QualityProfile.media == "music").limit(1)
        )
        t = Title(kind="music", name="Someone", sort_name="someone", mbid="a" * 36,
                  profile_id=profile, destination_id=dest.id)  # fmt: skip
        s.add(t)
        await s.flush()
        album = Album(title_id=t.id, mbid="b" * 36, name="First")
        s.add(album)
        await s.flush()
        w = WantedItem(title_id=t.id, album_id=album.id, state="acquired")
        s.add(w)
        for n in (1, 2):
            rel = f"Someone/First/0{n} Song {n}.flac"
            (Path(dest.path) / rel).parent.mkdir(parents=True, exist_ok=True)
            (Path(dest.path) / rel).write_bytes(bytes([n]) * 5000)
            f = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id,
                          relative_path=rel, size=5000, quality={"name": "FLAC"})  # fmt: skip
            s.add(f)
            await s.flush()
            s.add(MediaFileItem(media_file_id=f.id, wanted_item_id=w.id))
        await s.commit()
        title_id = t.id
    return title_id, Path(dest.path) / "Someone/First"


async def test_an_album_saves_as_one_zip(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    title_id, _ = await _album(server)
    bro, _ = await _saver(server, c)
    files = (await bro.get("/requests/files", params={"title_id": title_id})).json()
    assert [(f["target"], f["label"], f["size"]) for f in files] == [("album", "First", 10000)]
    link = (await bro.post("/requests/files/link", json={
        "title_id": title_id, "target": "album", "id": files[0]["id"]})).json()  # fmt: skip
    assert link["name"] == "Someone - First.zip"
    async with server.client("") as anyone:
        r = await anyone.get(HOST + link["url"])
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.namelist() == ["01 Song 1.flac", "02 Song 2.flac"]
    assert z.read("02 Song 2.flac") == b"\x02" * 5000

    async def saved() -> bool:
        got = (await bro.get("/requests/files", params={"title_id": title_id})).json()
        return bool(got[0]["saved_at"])

    await _until(saved)


async def test_an_album_that_cant_be_zipped_ends_instead_of_hanging(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    title_id, folder = await _album(server)
    bro, _ = await _saver(server, c)
    files = (await bro.get("/requests/files", params={"title_id": title_id})).json()
    link = (await bro.post("/requests/files/link", json={
        "title_id": title_id, "target": "album", "id": files[0]["id"]})).json()  # fmt: skip
    (folder / "02 Song 2.flac").unlink()  # (gone partway through)
    async with server.client("") as anyone:
        r = await asyncio.wait_for(anyone.get(HOST + link["url"]), timeout=20)
    assert r.status_code == 200 and len(r.content) < 10000  # (cut short, not hung)
    saves = server.app.state.saves
    await _until(lambda: asyncio.sleep(0, result=saves.now == []))
    got = (await bro.get("/requests/files", params={"title_id": title_id})).json()
    assert got[0]["saved_at"] is None  # (not counted as saved)


async def test_subtitles_beside_a_video_save_too(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    await standard_hd(c)
    bro, user = await _saver(server, c)
    await c.patch(f"/users/{user['id']}", json={"auto_approve": True})
    req = (await bro.post("/requests", json=_ask())).json()
    await _file(server, req["title_id"], b"v" * 100, "Dune (2021)/Dune (2021).mkv")
    dest = await server.app.state.storage.default_destination("movie")
    (Path(dest.path) / "Dune (2021)/Dune (2021).en.srt").write_bytes(b"1\n00:00 --> 00:01\nhi\n")
    files = (await bro.get("/requests/files", params={"title_id": req["title_id"]})).json()
    [sub] = files[0]["subtitles"]
    assert sub["suffix"] == "en.srt" and sub["name"] == "Dune (2021).en.srt"
    link = (await bro.post("/requests/files/link", json={
        "title_id": req["title_id"], "target": "sub", "id": files[0]["id"],
        "part": "en.srt"})).json()  # fmt: skip
    async with server.client("") as anyone:
        r = await anyone.get(HOST + link["url"])
    assert r.status_code == 200 and r.text.endswith("hi\n")


async def test_who_needs_what_to_be_a_requester(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, media_server: list[str]
) -> None:
    # no media server: a requester needs Can save files
    r = await c.post("/users", json={"name": "Alex", "can_save": False})
    assert r.status_code == 409 and "Can save files" in r.json()["detail"]
    # Plex connected: their Plex account, an invite to Plex, or Can save files
    media_server[0] = "Plex"
    r = await c.post("/users", json={"name": "Jo", "can_save": False})
    assert r.status_code == 409 and "Can save files" in r.json()["detail"]
    r = await c.post("/users", json={"name": "Kim"})
    assert r.status_code == 201 and r.json()["can_save"]


async def test_never_in_plex_for_someone_not_on_it(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, media_server: list[str]
) -> None:
    media_server[0] = "Plex"

    async def have(kind: str, libraries: set[str] | None = None) -> tuple[str, set[str]]:
        return "Plex", {f"tmdb://{DUNE}"}

    server.app.state.integrations.have = have
    bro, _ = await _saver(server, c)  # (saves files; not on Plex)
    got = (await bro.get("/requests/have", params={"kind": "movie"})).json()
    assert got["tmdb_ids"] == []
    r = await bro.post("/requests", json=_ask())
    assert r.status_code == 201, r.text  # (not "already in Plex": it isn't, for them)
    got = (await c.get("/requests/have", params={"kind": "movie"})).json()
    assert got["tmdb_ids"] == [DUNE]  # (the admin: it is)


async def test_the_admin_saves_a_copy_from_a_title_page(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    """Signed in from a browser (away from home, say), the admin saves any title's files
    the same way: no request needed, a link that's only theirs, resumable."""
    from tests.test_auth import ui_session

    await standard_hd(c)
    r = await c.post("/titles", json={"kind": "movie", "tmdb_id": DUNE, "search": False})
    assert r.status_code in (200, 201), r.text
    title_id = r.json()["id"]
    data = b"dune" * 1000
    await _file(server, title_id, data, "Dune (2021)/Dune (2021) 1080p.mkv")
    async with ui_session(server) as ui:
        files = (await ui.get("/requests/files", params={"title_id": title_id})).json()
        assert [(f["label"], f["size"]) for f in files] == [("1080p", len(data))], files
        r = await ui.post("/requests/files/link", json={
            "title_id": title_id, "target": "file", "id": files[0]["id"]})  # fmt: skip
        assert r.status_code == 200, r.text
        async with server.client("") as anyone:
            got = await anyone.get(HOST + r.json()["url"])
            assert got.status_code == 200 and got.content == data
