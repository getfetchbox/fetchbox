"""Settings > Plugins' list to install from: the plugins Fetchbox's releases carry, as their
own code describes them (kept in step with plugins/*), each with its permissions, sites,
what it needs, where to install it from, and whether it's here already."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import httpx

from tests.conftest import Running

ROOT = Path(__file__).resolve().parents[1]


def test_the_list_is_up_to_date() -> None:
    script = ROOT / "scripts" / "plugin_directory.py"
    spec = importlib.util.spec_from_file_location("plugin_directory", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    on_disk = (ROOT / "src" / "fetchbox" / "plugin" / "directory.json").read_text("utf-8")
    assert on_disk == mod.text(), "run: uv run python scripts/plugin_directory.py"


async def test_the_directory(c: httpx.AsyncClient, server: Running, monkeypatch: Any) -> None:
    import fetchbox.plugin.router as r

    async def no_files(request: Any) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(r, "_release_files", no_files)
    got = {d["id"]: d for d in (await c.get("/plugins/directory")).json()}
    assert set(got) == {"subtitles", "comics", "books"}
    subs = got["subtitles"]
    assert subs["needs"] == ["OpenSubtitles API key"] or "API key" in " ".join(subs["needs"])
    assert "api.opensubtitles.com" in subs["hosts"]
    assert {p["id"] for p in subs["permissions"]} == {"network", "library_files"}
    assert subs["applies_to"] == ["movie", "series"] and got["comics"]["kinds"] == ["Comics"]
    assert subs["url"].endswith(f"/fetchbox_subtitles-{subs['version']}-py3-none-any.whl")
    assert all(d["installed"] is None for d in got.values())  # (none installed here)


async def test_a_newer_wheel_in_the_latest_release(
    c: httpx.AsyncClient, server: Running, monkeypatch: Any
) -> None:
    """The latest release's file is used only when it's newer than the one listed (an older
    release's older wheel never replaces it)."""
    import fetchbox.plugin.router as r

    listed = {d["id"]: d for d in (await c.get("/plugins/directory")).json()}["books"]["version"]
    files = [
        {"name": "fetchbox_books-0.1.0-py3-none-any.whl", "url": "https://x/old.whl"},
        {"name": "fetchbox_books-99.0.0-py3-none-any.whl", "url": "https://x/new.whl"},
    ]

    async def release_files(request: Any) -> list[dict[str, Any]]:
        return files

    monkeypatch.setattr(r, "_release_files", release_files)
    books = {d["id"]: d for d in (await c.get("/plugins/directory")).json()}["books"]
    assert (books["version"], books["url"]) == ("99.0.0", "https://x/new.whl")
    files.pop()  # only an older one: the listed version stays
    books = {d["id"]: d for d in (await c.get("/plugins/directory")).json()}["books"]
    assert books["version"] == listed and books["url"].endswith(f"-{listed}-py3-none-any.whl")
