"""Automatic updates: plugins set to update by themselves take the latest release's newer
version; Fetchbox installs itself (the desktop app) when asked to, not mid-import; both
off by default, and nothing at all while checking for updates is off."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from fetchbox.modules.system import autoupdate
from fetchbox.modules.system.config import UpdatesConfig


class Checker:
    def __init__(self, latest: str = "9.9.9", files: list[dict[str, Any]] | None = None) -> None:
        self.info = SimpleNamespace(latest=latest, update_available=True, downloads=files or [])
        self.asked = 0

    async def check(self, enabled: bool = True, fresh: bool = False) -> Any:
        self.asked += 1
        return self.info


class Plugins:
    def __init__(self, version: str = "1.0.0", fails: bool = False) -> None:
        self.found = {"books": SimpleNamespace(dist="fetchbox-books", version=version)}
        self.installed: list[str] = []
        self.fails = fails

    async def install_url(self, url: str) -> str:
        if self.fails:
            raise RuntimeError("the download failed")
        self.installed.append(url)
        return "books"


WHEEL = {"name": "fetchbox_books-1.1.0-py3-none-any.whl", "url": "https://gh/books-1.1.0.whl"}


def app(
    updates: UpdatesConfig, plugins: Plugins | None = None, checker: Checker | None = None
) -> Any:
    cfg = SimpleNamespace(current=SimpleNamespace(updates=updates))
    state = SimpleNamespace(config=cfg, updates=checker or Checker(files=[WHEEL]),
                            plugins=plugins or Plugins())  # fmt: skip
    return SimpleNamespace(state=state)


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """As the desktop app (its tray can install), and whether an import is under way."""
    s = {"installable": True, "importing": False}
    monkeypatch.setattr(
        "fetchbox.modules.system.router._installable", lambda info: s["installable"]
    )

    async def importing(db: Any) -> bool:
        return s["importing"]

    monkeypatch.setattr(autoupdate, "importing", importing)
    return s


async def test_off_by_default(desktop: dict[str, bool]) -> None:
    a = app(UpdatesConfig())
    assert UpdatesConfig().auto_install is False and UpdatesConfig().plugins == {}
    out = await autoupdate.run(a, None)
    assert out == {"plugins": [], "fetchbox": None}
    assert not a.state.plugins.installed and not getattr(a.state, "install_requested", None)


async def test_a_plugin_set_to_update_itself(desktop: dict[str, bool]) -> None:
    a = app(UpdatesConfig(plugins={"books": True, "comics": False}))
    out = await autoupdate.run(a, None)
    assert a.state.plugins.installed == [WHEEL["url"]] and out["plugins"] == ["books 1.1.0"]
    # already the newest: nothing
    b = app(UpdatesConfig(plugins={"books": True}), Plugins(version="1.1.0"))
    assert (await autoupdate.run(b, None))["plugins"] == [] and not b.state.plugins.installed
    # failing: said, and tried again next time (not raised)
    c = app(UpdatesConfig(plugins={"books": True}), Plugins(fails=True))
    assert (await autoupdate.run(c, None))["plugins"] == ["books: the download failed"]


async def test_fetchbox_installs_itself_but_not_mid_import(desktop: dict[str, bool]) -> None:
    a = app(UpdatesConfig(auto_install=True))
    desktop["importing"] = True
    out = await autoupdate.run(a, None)
    assert out["fetchbox"] == "9.9.9 waits: an import is under way"
    assert not getattr(a.state, "install_requested", None)
    desktop["importing"] = False
    out = await autoupdate.run(a, None)
    assert out["fetchbox"] == "installing 9.9.9" and a.state.install_requested == "9.9.9"
    # not the desktop app (Docker, Linux): never
    desktop["installable"] = False
    d = app(UpdatesConfig(auto_install=True))
    assert (await autoupdate.run(d, None))["fetchbox"] is None
    assert not getattr(d.state, "install_requested", None)


async def test_nothing_while_checking_is_off(desktop: dict[str, bool]) -> None:
    a = app(UpdatesConfig(check=False, auto_install=True, plugins={"books": True}))
    out = await autoupdate.run(a, None)
    assert out["skipped"] == "checking for updates is off"
    assert a.state.updates.asked == 0 and not a.state.plugins.installed


async def test_the_settings_and_the_job(client: httpx.AsyncClient) -> None:
    body = {"updates": {"auto_install": True, "plugins": {"books": True}}}
    r = await client.patch("/system/config", json=body)
    assert r.status_code == 200
    u = (await client.get("/system/config")).json()["config"]["updates"]
    assert u == {"check": True, "auto_install": True, "plugins": {"books": True}}
    # (tests aren't the desktop app)
    assert (await client.get("/system/updates")).json()["can_auto_install"] is False
    schedules = (await client.get("/automation/schedules")).json()
    mine = next(x for x in schedules if x["name"] == "auto_update")
    assert mine["job_type"] == autoupdate.JOB and mine["interval_seconds"] == 3600
