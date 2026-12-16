"""A removed plugin's library folder: not checked or reported by Health (its path may be
long gone, or "Resource busy"); checked again once its plugin is back."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select

from fetchbox.modules.storage.models import Destination
from tests.conftest import Running


async def _storage(c: httpx.AsyncClient) -> dict[str, Any]:
    health = (await c.get("/system/health")).json()
    return next(x for x in health["checks"] if x["name"] == "storage")


def _broken(tmp_path: Path) -> str:
    """A library folder's path that's broken on every system: a file, not a folder (a
    missing folder would be made: on Windows "/nowhere" is C:\\nowhere, and can be)."""
    p = tmp_path / "zines-not-a-folder"
    p.write_text("x")
    return str(p)


async def test_a_removed_types_folder_isnt_checked(
    c: httpx.AsyncClient, server: Running, tmp_path: Path
) -> None:
    storage = server.app.state.storage
    movies = next(d for d in await storage.destinations() if d.media_kind == "movie")
    async with storage.db.sessionmaker() as s:
        s.add(Destination(
            node_id=movies.node_id, name="Zines", path=_broken(tmp_path), media_kind="zines",
            link_mode=movies.link_mode, recycle=True, is_default=True, status="offline",
            status_message="Resource busy",
        ))  # fmt: skip
        await s.commit()

    # no "zines" plugin running: the folder isn't checked, Health is fine
    got = await _storage(c)
    assert got["status"] in ("ok", "warning") and "Zines" not in got["message"], got
    assert "3 library folders" in got["message"] or got["status"] == "warning"
    checked = {d.name for d in await storage.check_all()}
    assert "Zines" not in checked and "Movies" in checked

    # its plugin back: checked and reported again
    before = storage.kinds_in_use
    storage.kinds_in_use = lambda: {"movie", "series", "music", "zines"}
    try:
        got = await _storage(c)
        assert got["status"] == "error" and "Zines" in got["message"], got
    finally:
        storage.kinds_in_use = before
    # (the record itself stays: Settings, a title naming it)
    async with storage.db.sessionmaker() as s:
        assert await s.scalar(select(Destination).where(Destination.media_kind == "zines"))


async def test_a_turned_off_plugins_folder_isnt_checked(
    c: httpx.AsyncClient, server: Running, tmp_path: Path
) -> None:
    """The app's own wiring: a running plugin's folder is checked; turned off (unloaded, as
    Settings > Plugins does), it isn't; turned on again, it is."""
    from tests.test_plugin_titles import ZinesPlugin

    storage = server.app.state.storage
    host = server.app.state.plugins.host
    movies = next(d for d in await storage.destinations() if d.media_kind == "movie")
    async with storage.db.sessionmaker() as s:
        s.add(Destination(
            node_id=movies.node_id, name="Zines", path=_broken(tmp_path), media_kind="zines",
            link_mode=movies.link_mode, recycle=True, is_default=True, status="offline",
            status_message="Resource busy",
        ))  # fmt: skip
        await s.commit()
    await host.load(ZinesPlugin)
    try:
        assert "Zines" in (await _storage(c))["message"]  # on: reported
        await host.unload("zines")
        got = await _storage(c)
        assert "Zines" not in got["message"] and got["status"] != "error", got  # off: not
        await host.load(ZinesPlugin)
        assert "Zines" in (await _storage(c))["message"]  # on again: reported again
    finally:
        if "zines" in host.loaded:
            await host.unload("zines")
