"""fetchbox-mcp as a thin adapter: what Fetchbox says (states, "stuck", what's here, the
people across the library, harmless marks) passed on, not worked out again; adding several
at once with progress; following them as they come in; the library, queue and calendar as
resources."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from mcp import Client

from fetchbox_mcp import follow
from fetchbox_mcp.server import Fetchbox, build
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_mcp import DUNE, _assistant, _call, _key

ARRIVAL, SEVERANCE = 329865, 95396


async def test_adding_several_and_following_them(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    await c.post("/titles", json={"kind": "movie", "tmdb_id": DUNE, "search": False})
    progress: list[tuple[float, float | None, str | None]] = []

    async def on_progress(done: float, total: float | None, message: str | None) -> None:
        progress.append((done, total, message))

    fb = Fetchbox("http://test", await _key(c, ["*"]),
                  transport=httpx.ASGITransport(app=server.app))  # fmt: skip
    async with Client(build(fb)) as a:
        r = await a.call_tool("add_many", {"titles": [
            {"kind": "movie", "tmdb_id": DUNE, "name": "Dune"},
            {"kind": "series", "tmdb_id": SEVERANCE, "name": "Severance"},
            {"kind": "movie", "name": "No id"},
        ], "search_now": False}, progress_callback=on_progress)  # fmt: skip
        out = json.loads(r.content[0].text)
        assert not r.is_error, out
        results = {t["name"]: t["result"] for t in out["titles"]}
        assert results == {"Dune": "already in the library", "Severance": "added",
                           "No id": "not added"}  # fmt: skip
        assert out["added"] == 1 and out["acquisition_id"]
        assert progress and progress[-1][:2] == (3, 3)
        # where it is: Fetchbox's own state, relayed
        err, now = await _call(a, "acquisition_status", acquisition_id=out["acquisition_id"])
        assert not err, now
        assert now["of"] == 1 and now["titles"][0]["name"] == "Severance"
        assert now["titles"][0]["stage"] and now["still_following"] is True
        err, said = await _call(a, "acquisition_status", acquisition_id="nope")
        assert err and "No such acquisition" in said
        # the same as a resource, and the library, queue and calendar
        uris = {str(x.uri) for x in (await a.list_resources()).resources}
        assert {"fetchbox://library", "fetchbox://downloads", "fetchbox://calendar"} <= uris
        templates = {
            str(x.uri_template) for x in (await a.list_resource_templates()).resource_templates
        }
        assert "fetchbox://acquisitions/{acquisition_id}" in templates
        lib = json.loads((await a.read_resource("fetchbox://library")).contents[0].text)
        assert {t["name"] for t in lib["titles"]} >= {"Dune", "Severance"}
        assert all(t.get("status") for t in lib["titles"])
        acq = await a.read_resource(f"fetchbox://acquisitions/{out['acquisition_id']}")
        assert json.loads(acq.contents[0].text)["of"] == 1


async def test_following_tells_when_it_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the background: a change is published for listeners; done once all are here."""
    stage = {"n": 0}

    def handle(req: httpx.Request) -> httpx.Response:
        p = req.url.path.removeprefix("/api/v1")
        if p == "/downloads":
            busy = [{"title_id": "t1", "status": "downloading", "progress": 0.5}]
            return httpx.Response(200, json=busy if stage["n"] == 0 else [])
        if p == "/titles/t1":
            tone = "downloading" if stage["n"] == 0 else "acquired"
            return httpx.Response(200, json={"id": "t1", "name": "Dune",
                                             "state": {"tone": tone, "label": tone}})  # fmt: skip
        return httpx.Response(404, json={})

    monkeypatch.setattr(follow, "EVERY", 0.05)
    fb = Fetchbox("http://fb", "fb_x", transport=httpx.MockTransport(handle))
    server = build(fb)
    told: list[str] = []

    class Bus:
        async def publish(self, event: Any) -> None:
            told.append(event.uri)

    monkeypatch.setattr(server, "_subscriptions", Bus())
    async with Client(server) as a:
        r = await a.call_tool("follow_acquisition", {"title_ids": ["t1"]})
        out = json.loads(r.content[0].text)
        assert out["titles"][0]["stage"] == "Downloading, 50%"
        stage["n"] = 1
        r = await a.call_tool("acquisition_status", {"acquisition_id": out["acquisition_id"],
                                                     "wait_seconds": 5})  # fmt: skip
        done = json.loads(r.content[0].text)
    assert done["all_here"] is True and done["titles"][0]["stage"] == "Here"
    import asyncio

    for _ in range(40):
        if f"fetchbox://acquisitions/{out['acquisition_id']}" in told:
            break
        await asyncio.sleep(0.05)
    assert f"fetchbox://acquisitions/{out['acquisition_id']}" in told


async def test_what_fetchbox_says_is_passed_on(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        _, added = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE, search_now=False)
        t = (await c.get(f"/titles/{added['added']['id']}")).json()
        assert added["added"]["status"] == t["state"]["label"].removeprefix("✓ ")
        err, found = await _call(a, "search", query="Dune", kind="movie")
        assert next(m for m in found["movies"] if m["tmdb_id"] == DUNE)["in_library"] == t["id"]
        err, lib = await _call(a, "library", name="dun")
        assert [x["id"] for x in lib["titles"]] == [t["id"]]
        err, people = await _call(a, "people_in_library", job="any")
        assert not err and people["read"] == "1 of 1 titles", people
        # harmless by Fetchbox's own marks; deleting still needs a yes
        err, _ = await _call(a, "api_call", method="POST", path=f"/titles/{t['id']}/search")
        assert not err
        err, said = await _call(a, "api_call", method="DELETE", path=f"/titles/{t['id']}")
        assert err and "say-so" in said
