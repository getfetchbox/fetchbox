"""Notifications on this computer (the desktop app's tray): "This computer" is a
notification target like Discord or email, offered only when the tray started Fetchbox,
set up once telling of new versions (more can be ticked; removed, it stays removed). A
new version is told of once; the tray takes what's waiting and shows it."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from asgi_lifespan import LifespanManager

from fetchbox.app import create_app
from fetchbox.config import Settings
from fetchbox.plugin import autoupdate
from fetchbox.providers.notifiers import desktop
from fetchbox.tray import note_text, show_notes
from tests.conftest import Running, running

TRAY = {"X-Fetchbox-Supervisor": "tray-secret"}
RELEASES = "https://github.com/getfetchbox/fetchbox/releases"


@pytest.fixture(autouse=True)
def _nothing_waiting() -> Iterator[None]:
    desktop.WAITING.clear()
    yield
    desktop.WAITING.clear()


@pytest.fixture
def tray(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCHBOX_SUPERVISOR_TOKEN", "tray-secret")


async def waiting(anon: Any) -> list[dict[str, Any]]:
    """What the tray takes when it checks in."""
    r = await anon.post("/system/tray/requests", headers=TRAY)
    return list(r.json()["notifications"])


@asynccontextmanager
async def again(settings: Settings, key: str) -> AsyncIterator[Running]:
    """Fetchbox started again (its admin key from the first start)."""
    app = create_app(settings)
    async with LifespanManager(app, startup_timeout=60, shutdown_timeout=60):
        yield Running(app, key)


class Checker:
    def __init__(self) -> None:
        self.info = SimpleNamespace(latest="v9.9.9", update_available=True, downloads=[],
                                    url=f"{RELEASES}/v9.9.9")  # fmt: skip

    async def check(self, enabled: bool = True, fresh: bool = False) -> Any:
        return self.info


async def test_not_the_desktop_app_no_this_computer(settings: Settings) -> None:
    async with running(settings) as srv, srv.client() as c:
        assert "desktop" not in (await c.get("/notifications/kinds")).json()
        assert (await c.get("/notifications/targets")).json() == []


async def test_the_desktop_app_tells_of_new_versions_by_default_once_set_up(
    settings: Settings, tray: None
) -> None:
    async with running(settings) as srv, srv.client() as c:
        key = srv.root_key
        assert "desktop" in (await c.get("/notifications/kinds")).json()
        [t] = (await c.get("/notifications/targets")).json()
        assert (t["kind"], t["name"], t["events"]) == (
            "desktop", "This computer", ["system.update_available"])  # fmt: skip
        r = await c.delete(f"/notifications/targets/{t['id']}", headers={"If-Match": t["etag"]})
        assert r.status_code == 204
    async with again(settings, key) as srv, srv.client() as c:
        assert (await c.get("/notifications/targets")).json() == []  # (removed stays removed)


async def test_a_new_version_pops_up_once(
    settings: Settings, tray: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fetchbox.modules.system.router._installable", lambda info: True)
    async with running(settings) as srv, srv.client(key="") as anon:
        key, app = srv.root_key, srv.app
        app.state.updates = Checker()
        out = await autoupdate.run(app, app.state.fb.db)
        assert out["announced"] == "v9.9.9"
        await asyncio.sleep(0.2)  # (sent in the background)
        notes = await waiting(anon)
        assert notes == [{
            "event": "system.update_available", "title": "Fetchbox 9.9.9 is out",
            "body": "Install it from Fetchbox's icon by the clock, or in Settings > This computer.",
        }]  # fmt: skip
        # taken once; and the same version isn't told of again
        assert await waiting(anon) == []
        assert "announced" not in await autoupdate.run(app, app.state.fb.db)
        await asyncio.sleep(0.2)
        assert await waiting(anon) == []
    async with again(settings, key) as srv:  # (nor after a restart)
        srv.app.state.updates = Checker()
        assert "announced" not in await autoupdate.run(srv.app, srv.app.state.fb.db)
        srv.app.state.updates.info.latest = "v9.9.10"
        assert (await autoupdate.run(srv.app, srv.app.state.fb.db))["announced"] == "v9.9.10"


async def test_more_can_be_ticked_and_other_targets_word_it_for_where_they_are(
    settings: Settings, tray: None
) -> None:
    async with running(settings) as srv, srv.client() as c, srv.client(key="") as anon:
        [t] = (await c.get("/notifications/targets")).json()
        both = ["system.update_available", "import.completed"]
        r = await c.patch(f"/notifications/targets/{t['id']}", headers={"If-Match": t["etag"]},
                          json={"events": both})  # fmt: skip
        assert r.status_code == 200
        await srv.app.state.fb.bus.emit("import.completed", name="Dune", year=2021,
                                        path="/m/Dune.mkv", quality="2160p")  # fmt: skip
        srv.app.state.updates = Checker()  # (not installable from here: the release page)
        await autoupdate.run(srv.app, srv.app.state.fb.db)
        await asyncio.sleep(0.2)
        notes = await waiting(anon)
        assert [n["title"] for n in notes] == ["Downloaded Dune (2021)", "Fetchbox 9.9.9 is out"]
        assert notes[1]["body"] == f"What's new: {RELEASES}/v9.9.9"


async def test_send_a_test_needs_the_tray_there(settings: Settings, tray: None) -> None:
    async with running(settings) as srv, srv.client() as c, srv.client(key="") as anon:
        monkey_away = desktop._last_seen
        desktop._last_seen = 0.0
        [t] = (await c.get("/notifications/targets")).json()
        r = (await c.post(f"/notifications/targets/{t['id']}/test")).json()
        assert not r["ok"] and "tray icon isn't running" in r["message"]
        await anon.post("/system/tray/requests", headers=TRAY)  # (the tray checks in)
        r = (await c.post(f"/notifications/targets/{t['id']}/test")).json()
        assert r["ok"], r
        notes = await waiting(anon)
        assert [n["title"] for n in notes] == ["Fetchbox test"]
        desktop._last_seen = monkey_away


def test_the_pop_up_text() -> None:
    assert note_text([{"title": "Fetchbox 1.2.3 is out", "body": "Install it"}]) == (
        "Fetchbox 1.2.3 is out", "Install it")  # fmt: skip
    assert note_text([{"title": "Downloaded Dune", "body": ""}]) == (
        "Downloaded Dune",
        "Downloaded Dune",
    )  # fmt: skip (Windows needs a message)
    title, body = note_text([{"title": "A"}, {"title": "B"}])
    assert (title, body) == ("Fetchbox: 2 notifications", "A\nB")
    title, body = note_text([{"title": "x" * 100, "body": "y" * 400}])
    assert (len(title), len(body)) == (63, 255)


def test_the_tray_shows_them_and_offers_install_at_once() -> None:
    shown: list[tuple[str, str]] = []
    checked: list[bool] = []
    icon = SimpleNamespace(HAS_NOTIFICATION=True, notify=lambda m, t: shown.append((t, m)))
    new = {"event": "system.update_available", "title": "Fetchbox 9 is out", "body": "Install it"}
    updates = SimpleNamespace(notes=[new], maybe_check=lambda force: checked.append(force))
    show_notes(icon, updates)  # type: ignore[arg-type]
    assert shown == [("Fetchbox 9 is out", "Install it")] and checked == [True]
    assert updates.notes == []
    show_notes(icon, updates)  # type: ignore[arg-type]
    assert len(shown) == 1  # (nothing new)
    # a system that can't show them (Linux without a notification service): no error
    quiet = SimpleNamespace(HAS_NOTIFICATION=False)
    updates.notes = [{"event": "import.completed", "title": "Downloaded Dune"}]
    show_notes(quiet, updates)  # type: ignore[arg-type]
    assert updates.notes == []


def test_the_same_variable_as_the_tray_s_sign_in() -> None:
    from fetchbox.modules.auth.deps import TRAY_ENV

    assert desktop.TRAY_ENV == TRAY_ENV
