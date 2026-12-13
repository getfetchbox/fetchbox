"""NAS shares and other mounts: an unmounted share is detected, never written into."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from fetchbox.modules.storage import service as storage_service
from fetchbox.modules.storage.service import mount_of
from tests.conftest import Running


async def test_unmounted_share_is_detected_and_left_alone(
    c: httpx.AsyncClient, server: Running, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nas = tmp_path / "nas"
    folder = nas / "Movies"
    folder.mkdir(parents=True)
    mounted = {str(nas): True}
    real = os.path.ismount

    def fake_ismount(p: Any) -> bool:
        return mounted.get(str(p), real(p))

    monkeypatch.setattr(storage_service.os.path, "ismount", fake_ismount)
    r = await c.post("/destinations", json={"name": "NAS movies", "path": str(folder),
                                            "media_kind": "movie"})  # fmt: skip
    assert r.status_code == 201, r.text
    d = (await c.post(f"/destinations/{r.json()['id']}/check")).json()
    assert d["status"] == "online" and d["mount_point"] == str(nas)  # learned while mounted

    mounted[str(nas)] = False  # the NAS goes away; the empty mount folder is still there
    d = (await c.post(f"/destinations/{d['id']}/check")).json()
    assert d["status"] == "unmounted" and "isn't mounted" in d["status_message"]
    assert not list(folder.iterdir())  # no probe files written underneath
    health = (await c.get("/system/health")).json()
    assert health["status"] == "error"

    mounted[str(nas)] = True
    d = (await c.post(f"/destinations/{d['id']}/check")).json()
    assert d["status"] == "online"


def test_mount_of(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(storage_service.os.path, "ismount",
                        lambda p: str(p) in (str(tmp_path), os.path.abspath(os.sep)))  # fmt: skip
    assert mount_of(tmp_path / "a" / "not-yet" / "deeper") == str(tmp_path)


async def test_recycle_retention(server: Running, settings: Any) -> None:
    storage = server.app.state.storage
    dest = await storage.default_destination("movie")
    bin_ = Path(dest.path) / ".fetchbox-recycle"
    for day in ("2020-01-01", "2999-01-01", "not-a-day"):
        (bin_ / day).mkdir(parents=True)
        (bin_ / day / "x.mkv").write_bytes(b"x")
    assert await storage.purge_recycle(7) == 1
    assert sorted(p.name for p in bin_.iterdir()) == ["2999-01-01", "not-a-day"]


async def test_mounts_listed(c: httpx.AsyncClient) -> None:
    r = await c.get("/storage/mounts")
    assert r.status_code == 200 and isinstance(r.json(), list)


def test_native_folders_only() -> None:
    """In WSL, whatever WSL opens (the Windows drives under /mnt included); on Windows
    only Windows folders."""
    from fetchbox.core.paths import native_folder_problem

    wsl = {"wsl": True, "windows": False}
    for path in (r"C:\Users\me\Media", "D:/TV", r"\\nas\media", "//nas/media"):
        assert native_folder_problem(path, **wsl), path  # WSL can't open these as written
    assert "/mnt/c/Users/me/Media" in (native_folder_problem(r"C:\Users\me\Media", **wsl) or "")
    for path in (
        "/home/me/Media",
        "/srv/media",
        "/mnt/nas/media",
        "/mnt/c/Users/me/Media",
        "/mnt/d",
    ):
        assert native_folder_problem(path, **wsl) is None, path
    win = {"wsl": False, "windows": True}
    for path in (r"\\wsl.localhost\Debian\home\me", r"\\wsl$\Ubuntu\srv", "//wsl.localhost/x"):
        assert native_folder_problem(path, **win), path
    assert native_folder_problem(r"C:\Media", **win) is None
    assert native_folder_problem(r"\\nas\media", **win) is None
    # neither: anything goes (Linux, macOS)
    assert native_folder_problem("/mnt/c/x", wsl=False, windows=False) is None


@pytest.mark.skipif(sys.platform == "win32", reason="WSL is Linux: /mnt/c isn't a path on Windows")
async def test_in_wsl_windows_drives_are_fine_as_wsl_sees_them(
    c: httpx.AsyncClient, server: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In WSL, /mnt/c/... is a folder WSL opens: accepted. C:\\... as written isn't, and
    the answer says what to use instead."""
    from fetchbox.core import paths

    monkeypatch.setattr(paths, "under_wsl", lambda: True)
    movies = next(d for d in (await c.get("/destinations")).json() if d["media_kind"] == "movie")
    r = await c.patch(f"/destinations/{movies['id']}", json={"path": r"C:\Users\me\Movies"},
                      headers={"If-Match": movies["etag"]})  # fmt: skip
    assert r.status_code == 422 and "use /mnt/c/Users/me/Movies" in r.text
    assert "Value error" not in r.text  # pydantic's prefix isn't shown
    r = await c.patch(f"/destinations/{movies['id']}", json={"path": "/mnt/c/Users/me/Movies"},
                      headers={"If-Match": movies["etag"]})  # fmt: skip
    assert r.status_code == 200, r.text
    assert "WSL" not in (r.json()["status_message"] or "")  # missing maybe, but not refused
    clients = (await c.get("/download-clients")).json()
    builtin = next(x for x in clients if x["kind"] == "builtin")
    r = await c.patch(f"/download-clients/{builtin['id']}",
                      json={"policy": {"save_path": "/home/me/torrents"}})  # fmt: skip
    assert r.status_code == 422 and "library folders" in r.text  # no separate folder at all
    # one stored as C:\\... (from before): flagged, with the path to use
    from sqlalchemy import update

    from fetchbox.modules.storage.models import Destination

    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(Destination).where(Destination.id == movies["id"])
                        .values(path=r"C:\Users\me\Movies"))  # fmt: skip
        await s.commit()
    d = (await c.post(f"/destinations/{movies['id']}/check")).json()
    assert d["status"] == "offline" and "/mnt/c/Users/me/Movies" in d["status_message"]


async def test_fetchboxs_own_default_folders_on_the_other_system_move_while_empty(
    c: httpx.AsyncClient,
    server: Running,
    settings: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An earlier version under WSL made its default folders in the Windows Downloads
    folder. At startup an empty one moves to this system's default; one with files in it
    stays (flagged), since changing its path wouldn't bring the files along."""
    from sqlalchemy import update

    from fetchbox.modules.storage import service as storage_service
    from fetchbox.modules.storage.models import Destination

    other = tmp_path / "windows-side"  # stands in for /mnt/c/... under WSL
    monkeypatch.setattr(
        storage_service,
        "native_folder_problem",
        lambda p, **_: "the other system" if p.startswith(str(other)) else None,
    )
    dests = {d["name"]: d for d in (await c.get("/destinations")).json()}
    (other / "TV" / "Show").mkdir(parents=True)
    (other / "TV" / "Show" / "ep.mkv").write_bytes(b"x")  # someone's file: leave it
    async with server.app.state.fb.db.sessionmaker() as s:
        for name in ("Movies", "TV", "Music"):
            await s.execute(update(Destination).where(Destination.id == dests[name]["id"])
                            .values(path=str(other / name)))  # fmt: skip
        await s.commit()

    await server.app.state.storage.seed(None)  # what startup does
    now = {d["name"]: d["path"] for d in (await c.get("/destinations")).json()}
    assert now["Movies"] == str(settings.downloads_dir / "Movies")
    assert now["Music"] == str(settings.downloads_dir / "Music")
    assert now["TV"] == str(other / "TV")  # has a file in it: stays, for you to decide


async def test_a_folder_can_be_tested_before_choosing_it(
    c: httpx.AsyncClient, tmp_path: Path
) -> None:
    """The Test button: nothing is created, nothing is left behind."""
    there = tmp_path / "Movies"
    there.mkdir()
    r = await c.post("/storage/test-folder", json={"path": str(there)})
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["ok"] and t["exists"] and not t["network"] and t["free"] > 0
    assert "can write" in t["message"] and "GB free" in t["message"]
    assert not list(there.iterdir())  # the probe file is gone

    new = tmp_path / "Media" / "TV"
    t = (await c.post("/storage/test-folder", json={"path": str(new)})).json()
    assert t["ok"] and not t["exists"] and "will create it" in t["message"]
    assert not (tmp_path / "Media").exists()  # only saving creates it

    afile = tmp_path / "file.txt"
    afile.write_text("x")
    t = (await c.post("/storage/test-folder", json={"path": str(afile)})).json()
    assert not t["ok"] and "is a file" in t["message"]

    t = (await c.post("/storage/test-folder", json={"path": "Movies"})).json()
    assert not t["ok"] and "full path" in t["message"]


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="POSIX permissions")
async def test_a_read_only_folder_fails_the_test(c: httpx.AsyncClient, tmp_path: Path) -> None:
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o555)
    try:
        t = (await c.post("/storage/test-folder", json={"path": str(ro)})).json()
        assert not t["ok"] and "can't write" in t["message"]
        t = (await c.post("/storage/test-folder", json={"path": str(ro / "Movies")})).json()
        assert not t["ok"] and "can't create it" in t["message"]
    finally:
        ro.chmod(0o755)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX mount folders")
def test_a_share_that_isnt_connected_is_named() -> None:
    """macOS /Volumes/<share>, Linux /mnt/<share>: missing means not connected."""
    from fetchbox.modules.storage.service import test_folder as probe

    root = "/Volumes" if os.path.isdir("/Volumes") else "/mnt"
    t = probe(f"{root}/NoSuchShare/Media/Movies")
    assert not t["ok"] and f"Nothing is connected at {root}/NoSuchShare" in t["message"]


async def test_a_passing_hiccup_isnt_an_outage(server: Running, monkeypatch: Any) -> None:
    """ "Resource busy" (a NAS waking its disks, another client in the folder): tried again,
    and called offline (and told) only if it's still failing a couple of minutes on."""
    import errno
    from datetime import timedelta

    from fetchbox.providers.storage import AccessReport

    storage = server.app.state.storage
    storage.retry_delay = 0

    async def no_background() -> list[Any]:  # (the app's own health check stays out of it)
        return []

    monkeypatch.setattr(storage, "check_all", no_background)
    events: list[str] = []

    @server.app.state.fb.bus.on("storage.offline", "storage.online")
    async def seen(ev: Any) -> None:
        events.append(ev.type)

    busy = AccessReport(exists=True, is_dir=True, readable=True, error="Resource busy",
                        errno=errno.EBUSY)  # fmt: skip
    real = storage.local.check_access
    tries: list[int] = []

    async def flaky(path: str, **kw: Any) -> AccessReport:
        tries.append(1)
        return busy if len(tries) <= 2 else await real(path, **kw)

    d = (await storage.destinations())[0]
    assert (await storage.check(d.id)).status == "online"
    events.clear()
    monkeypatch.setattr(storage.local, "check_access", flaky)
    assert (await storage.check(d.id)).status == "online"  # (third try passed)
    assert len(tries) == 3 and not events

    async def always(path: str, **kw: Any) -> AccessReport:
        return busy

    monkeypatch.setattr(storage.local, "check_access", always)
    assert (await storage.check(d.id)).status == "online"  # (just started: not yet)
    assert not events
    storage._hiccups[d.id] -= timedelta(minutes=3)  # still failing minutes on
    assert (await storage.check(d.id)).status == "offline"
    assert events == ["storage.offline"]
    # a folder that's gone is reported at once, as before
    monkeypatch.setattr(storage.local, "check_access", real)
    assert (await storage.check(d.id)).status == "online"


async def test_a_dropped_share_connection_is_a_hiccup_and_one_outage_is_told_once(
    server: Running, monkeypatch: Any
) -> None:
    """ "Bad file descriptor" (macOS's handle to a share gone stale): a passing hiccup too.
    A folder that keeps dropping out is told once; again only after it was back a while, or
    a day on. Each change is still recorded (Activity)."""
    import errno
    from datetime import timedelta

    from fetchbox.core.db import utcnow
    from fetchbox.modules.storage import service as svc
    from fetchbox.providers.storage import AccessReport

    storage = server.app.state.storage
    storage.retry_delay = 0

    async def no_background() -> list[Any]:
        return []

    monkeypatch.setattr(storage, "check_all", no_background)
    seen: list[tuple[str, bool]] = []

    @server.app.state.fb.bus.on("storage.offline", "storage.online")
    async def watch(ev: Any) -> None:
        seen.append((ev.type, bool(ev.data.get("quiet"))))

    stale = AccessReport(exists=True, is_dir=True, readable=True, error="Bad file descriptor",
                         errno=errno.EBADF)  # fmt: skip
    real = storage.local.check_access
    state = {"bad": False}

    async def share(path: str, **kw: Any) -> AccessReport:
        return stale if state["bad"] else await real(path, **kw)

    monkeypatch.setattr(storage.local, "check_access", share)
    d = (await storage.destinations())[0]
    assert (await storage.check(d.id)).status == "online"

    async def outage() -> str:
        state["bad"] = True
        assert (await storage.check(d.id)).status == "online"  # (a hiccup at first)
        storage._hiccups[d.id] -= timedelta(minutes=3)
        st = (await storage.check(d.id)).status
        state["bad"] = False
        assert (await storage.check(d.id)).status == "online"
        return st

    seen.clear()
    assert await outage() == "offline"
    assert await outage() == "offline"  # flapping: recorded, not told again
    assert seen == [("storage.offline", False), ("storage.online", False),
                    ("storage.offline", True), ("storage.online", False)]  # fmt: skip
    seen.clear()
    storage._back[d.id] -= svc.TOLD_AGAIN_AFTER_STABLE  # back a good while: a new outage
    assert await outage() == "offline"
    assert seen[0] == ("storage.offline", False)
    seen.clear()
    await outage()  # (flapping again: quiet)
    storage._told[d.id] = utcnow() - svc.TOLD_AGAIN_AFTER  # a day on: told again
    await outage()
    assert [q for t, q in seen if t == "storage.offline"] == [True, False]


async def test_a_quiet_event_sends_nothing(server: Running) -> None:
    """The notifications skip an event marked quiet (already told)."""

    sent: list[Any] = []
    notes = server.app.state.notifications

    async def capture(t: Any, n: Any) -> None:
        sent.append(n)

    notes._send = capture  # type: ignore[method-assign]

    async def everyone() -> list[Any]:
        from types import SimpleNamespace

        return [SimpleNamespace(enabled=True, events=["storage.offline"], name="mail")]

    notes.all = everyone  # type: ignore[method-assign]
    bus = server.app.state.fb.bus
    await bus.emit("storage.offline", name="Comics", path="/x", message="Bad file descriptor",
                   quiet=True)  # fmt: skip
    await bus.emit("storage.offline", name="Comics", path="/x", message="Bad file descriptor",
                   quiet=False)  # fmt: skip
    import asyncio

    await asyncio.sleep(0.05)
    assert len(sent) == 1


async def test_folders_are_checked_together_and_health_never_times_out(
    server: Running, monkeypatch: Any
) -> None:
    """All library folders are checked at once (the slowest sets the pace, not their sum);
    a check still running near health's limit gives each folder's last known state rather
    than "check timed out", and carries on, recording what it finds."""
    import asyncio
    import time

    from fetchbox.modules.storage import service as svc

    storage = server.app.state.storage
    real = storage.check
    rows = await storage.destinations()
    assert len(rows) >= 2
    started: list[float] = []

    async def slow(dest_id: str) -> Any:
        started.append(time.monotonic())
        await asyncio.sleep(0.3)
        return await real(dest_id)

    monkeypatch.setattr(storage, "check", slow)
    t0 = time.monotonic()
    got = await storage.check_all()
    assert len(got) == len(rows)
    assert time.monotonic() - t0 < 0.3 * len(rows)  # together, not one after another
    assert max(started) - min(started) < 0.2

    monkeypatch.setattr(svc, "HEALTH_BUDGET", 0.1)
    calls: list[str] = []

    async def stuck(dest_id: str) -> Any:
        calls.append(dest_id)
        await asyncio.sleep(0.5)
        return await real(dest_id)

    monkeypatch.setattr(storage, "check", stuck)
    t0 = time.monotonic()
    h = await storage.health()
    assert time.monotonic() - t0 < 0.4 and h.status == "ok"  # (the last known: online)
    again = await storage.health()  # (the same check, still running: not a second one)
    assert again.status == "ok" and len(calls) == len(rows)
    await asyncio.sleep(0.6)  # it finished in the background
    assert storage._checking.done() and not storage._checking.exception()
