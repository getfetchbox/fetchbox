"""Every open page checks /system/state: the server's version and start, an update or a
restart on its way; and Settings asks /system/presence who else has Fetchbox open."""

from __future__ import annotations

import pytest

import fetchbox
from fetchbox.modules.auth.deps import TRAY_ENV, TRAY_HEADER
from fetchbox.modules.system import router as system_router
from tests.conftest import Running
from tests.test_requests import requester


async def test_state_says_the_version_and_this_start(server: Running) -> None:
    async with server.client() as c:
        s = (await c.get("/system/state")).json()
        assert s == {"version": fetchbox.__version__, "boot": system_router.BOOT,
                     "updating_to": None, "restarting": False,
                     "automatic_search": True, "upgrades": "auto"}  # fmt: skip
    async with server.client("") as anon:
        assert (await anon.get("/system/state")).status_code == 401


async def test_who_else_has_fetchbox_open(server: Running, monkeypatch: pytest.MonkeyPatch) -> None:
    async def media_server() -> tuple[str, str]:
        return ("plex", "Plex")  # (friends are invited once there's a media server)

    server.app.state.integrations.media_server = media_server
    async with server.client() as c, requester(server, c, "Sam") as (sam, _user):
        # an API key (the admin's tools) isn't somebody with a page open
        await c.get("/system/state")
        assert (await c.get("/system/presence")).json() == {"others": []}
        assert (await sam.get("/system/state")).status_code == 200
        assert (await c.get("/system/presence")).json() == {"others": ["Sam"]}
        # a friend can't ask who's here
        assert (await sam.get("/system/presence")).status_code == 403
        # gone a minute: not here any more
        monkeypatch.setattr(system_router, "HERE_FOR", -1.0)
        assert (await c.get("/system/presence")).json() == {"others": []}


async def test_an_update_on_its_way_is_said_and_unsaid_by_the_tray(
    server: Running, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TRAY_ENV, "tray-token")
    tray = {TRAY_HEADER: "tray-token"}
    async with server.client() as c:
        assert (await c.post("/system/tray/updating", json={"version": "9.0.0"})).status_code == 403
        r = await c.post("/system/tray/updating", json={"version": "9.0.0"}, headers=tray)
        assert r.status_code == 204, r.text
        assert (await c.get("/system/state")).json()["updating_to"] == "9.0.0"
        # said too long ago (its download failed and nobody said so): not any more
        monkeypatch.setattr(system_router, "UPDATING_FOR", -1.0)
        assert (await c.get("/system/state")).json()["updating_to"] is None
        monkeypatch.setattr(system_router, "UPDATING_FOR", 900.0)
        await c.post("/system/tray/updating", json={"version": "9.0.0"}, headers=tray)
        await c.post("/system/tray/updating", json={"version": None}, headers=tray)
        assert (await c.get("/system/state")).json()["updating_to"] is None
