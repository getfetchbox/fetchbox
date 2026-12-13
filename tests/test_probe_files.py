"""A folder check writes its files by fixed names and deletes them, again for a moment
while a share is busy; what earlier versions (or a failed delete) left is swept away; the
recycle folder, partial imports and anyone else's files are never touched."""

from __future__ import annotations

import errno
from pathlib import Path
from typing import Any

import pytest

from fetchbox.providers.storage import local
from fetchbox.providers.storage.local import _check, remove, sweep_probes, write_test


def test_a_check_leaves_nothing_and_sweeps_old_leftovers(tmp_path: Path) -> None:
    lib, dl = tmp_path / "Movies", tmp_path / "Downloads"
    lib.mkdir()
    dl.mkdir()
    old = [".fetchbox-probe-1a2b3c4d", ".fetchbox-probe-1a2b3c4d.link", "._.fetchbox-probe-9f",
           ".fetchbox-write-test", "._.fetchbox-write-test", ".fetchbox-probe"]  # fmt: skip
    for n in old:
        (lib / n).write_bytes(b"x")
    (dl / ".fetchbox-probe-77aa77aa").write_bytes(b"x")
    keep = [
        ".fetchbox-recycle",
        "Dune (2021)",
        ".DS_Store",
        "x.mkv.fetchbox-partial",
        ".fetchboxrc",
    ]
    (lib / keep[0]).mkdir()
    (lib / keep[1]).mkdir()
    for n in keep[2:]:
        (lib / n).write_bytes(b"x")
    r = _check(lib, dl)
    assert r.writable and r.deletable and r.hardlink_with
    assert sorted(p.name for p in lib.iterdir()) == sorted(keep)
    assert list(dl.iterdir()) == []


def test_a_busy_share_is_tried_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local, "UNLINK_TRIES", (0.0, 0.0, 0.0))
    p = tmp_path / ".fetchbox-write-test"
    p.write_bytes(b"")
    real = Path.unlink
    fails = {"n": 2}

    def busy(self: Path, missing_ok: bool = False) -> None:
        if self == p and fails["n"]:
            fails["n"] -= 1
            raise OSError(errno.EBUSY, "Resource busy")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", busy)
    remove(p)
    assert not p.exists()
    fails["n"] = 5  # (never goes: said)
    p.write_bytes(b"")
    with pytest.raises(OSError):
        remove(p)


def test_write_test_and_sweep(tmp_path: Path) -> None:
    (tmp_path / ".fetchbox-probe-deadbeef").write_bytes(b"")
    write_test(tmp_path)
    assert list(tmp_path.iterdir()) == []
    assert sweep_probes(tmp_path / "missing") == []


def test_smbdelete_leftovers_are_swept(tmp_path: Path) -> None:
    """macOS's .smbdelete files (files already deleted, never let go) go in the daily sweep."""
    from fetchbox.core import macfiles

    series = tmp_path / "Saga" / "Volume 1"
    series.mkdir(parents=True)
    (series / ".smbdelete00a1b2c3").write_bytes(b"x")
    (tmp_path / ".smbdeleteffff").write_bytes(b"x")
    (series / "Saga 001.cbz").write_bytes(b"x")
    removed = macfiles.sweep(tmp_path)
    assert len(removed) == 2 and [p.name for p in series.iterdir()] == ["Saga 001.cbz"]


async def test_a_check_writes_a_file_at_most_hourly(server: Any, monkeypatch: Any) -> None:
    """Most checks only look at the folder (no file written, so nothing for a share's
    watchers to keep); a file is written when it's an hour on, or the folder wasn't fine."""
    from datetime import timedelta

    storage = server.app.state.storage

    async def no_background() -> list[Any]:  # (the app's own health check stays out of it)
        return []

    monkeypatch.setattr(storage, "check_all", no_background)
    real = storage.local.check_access
    writes: list[bool] = []

    async def seen(path: str, **kw: Any) -> Any:
        writes.append(kw.get("write", True))
        return await real(path, **kw)

    monkeypatch.setattr(storage.local, "check_access", seen)
    d = (await storage.destinations())[0]
    storage._wrote.pop(d.id, None)
    for _ in range(3):
        assert (await storage.check(d.id)).status == "online"
    assert writes == [True, False, False]
    storage._wrote[d.id] -= timedelta(hours=1)
    await storage.check(d.id)
    assert writes[-1] is True
    assert not any(p.name.startswith(".fetchbox-") for p in Path(d.path).iterdir())
