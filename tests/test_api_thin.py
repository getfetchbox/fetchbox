"""What Fetchbox's API works out itself, so apps (and AI assistants) don't each work it out
their own way: a title's, episode's and album's state in the words used everywhere, name
search, a download's "stuck", search results in the library, adding songs to those wanted,
the people across the library, and which changes are harmless."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

from fetchbox.modules.auth.harmless import SAFE as FETCHBOX_SAFE
from fetchbox.modules.auth.harmless import harmless, mark
from fetchbox_mcp.general import SAFE as MCP_SAFE
from tests.conftest import Running
from tests.pipeline import Fakes

DUNE, SEVERANCE = 438631, 95396


async def _add(c: httpx.AsyncClient, kind: str, tmdb_id: int, **kw: Any) -> dict[str, Any]:
    r = await c.post("/titles", json={"kind": kind, "tmdb_id": tmdb_id, "search": False, **kw})
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_states_said_by_fetchbox(c: httpx.AsyncClient, fakes: Fakes) -> None:
    dune = await _add(c, "movie", DUNE)
    assert dune["state"]["tone"] in ("missing", "upcoming") and dune["state"]["label"]
    show = await _add(c, "series", SEVERANCE)
    listed = {t["id"]: t for t in (await c.get("/titles")).json()["items"]}
    assert listed[show["id"]]["state"]["label"]
    seasons = (await c.get(f"/titles/{show['id']}/episodes")).json()
    first = seasons[1]["episodes"][0]
    assert first["state"]["tone"] in ("missing", "waiting", "upcoming")
    # not wanted: said so
    r = await c.patch(f"/titles/{show['id']}/seasons/1", json={"monitored": False})
    assert r.status_code == 200
    seasons = (await c.get(f"/titles/{show['id']}/episodes")).json()
    s1 = next(s for s in seasons if s["number"] == 1)
    assert {e["state"]["tone"] for e in s1["episodes"]} == {"unmonitored"}


async def test_name_search(c: httpx.AsyncClient, fakes: Fakes) -> None:
    await _add(c, "movie", DUNE)
    await _add(c, "series", SEVERANCE)
    got = (await c.get("/titles", params={"q": "sever"})).json()
    assert [t["tmdb_id"] for t in got["items"]] == [SEVERANCE] and got["next_cursor"] is None
    got = (await c.get("/titles", params={"q": "nothing like it"})).json()
    assert got["items"] == []
    both = (await c.get("/titles", params={"q": "e", "limit": 1})).json()
    assert len(both["items"]) == 1


async def test_search_results_say_whats_here(c: httpx.AsyncClient, fakes: Fakes) -> None:
    dune = await _add(c, "movie", DUNE)
    hits = (await c.get("/discovery/search", params={"q": "Dune", "kind": "movie"})).json()
    mine = next(h for h in hits if h["tmdb_id"] == DUNE)
    assert mine["in_library"] == dune["id"]
    assert all(h["in_library"] is None for h in hits if h["tmdb_id"] != DUNE)


async def test_a_downloads_stuck(server: Running, client: httpx.AsyncClient) -> None:
    from types import SimpleNamespace

    svc = server.app.state.downloads
    d = SimpleNamespace(id="d1", status="downloading", attempts=2, error=None, client_id="c1")
    svc.live["d1"] = SimpleNamespace(seeds=0, peers=0, download_rate=0)
    try:
        said = svc.stuck(d)
        assert said.startswith("No one to download from right now (stalled 2 times")
        assert "fails after 3" in said
        svc.live["d1"] = SimpleNamespace(seeds=4, peers=1, download_rate=1000)
        d.attempts = 0
        assert svc.stuck(d) is None
        d.status, d.error = "failed", "stalled 3 times with no peers"
        assert svc.stuck(d) == "Failed: stalled 3 times with no peers"
    finally:
        svc.live.pop("d1", None)
    rows = (await client.get("/downloads")).json()
    assert all("stuck" in r for r in rows)


async def test_songs_added_to_those_wanted(server: Running, c: httpx.AsyncClient) -> None:
    from tests.test_musicbrainz import ARTIST, DUMMY, fake_mb

    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    tracks = (await c.get("/music/album-tracks", params={"album_mbid": DUMMY})).json()
    song = [{"recording": t["recording"], "title": t["title"]} for t in tracks]
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "songs": [song[0]], "search": False})  # fmt: skip
    assert r.status_code == 201, r.text
    base = f"/titles/{r.json()['id']}/albums"

    async def dummy() -> dict[str, Any]:
        return next(a for a in (await c.get(base)).json() if a["mbid"] == DUMMY)

    a = await dummy()
    url = f"{base}/{a['id']}/songs"
    put = await c.put(url, json={"songs": [song[1]], "search": False, "add": True})
    assert put.status_code == 204, put.text
    a = await dummy()
    assert a["songs"] == [song[0]["title"], song[1]["title"]]
    assert a["state"]["tone"] in ("missing", "waiting")
    # without add: just those
    put = await c.put(url, json={"songs": [song[2]], "search": False})
    assert put.status_code == 204
    assert (await dummy())["songs"] == [song[2]["title"]]


async def test_the_people_across_the_library(c: httpx.AsyncClient, fakes: Fakes) -> None:
    await _add(c, "movie", DUNE)
    r = await c.get("/titles/people", params={"job": "any", "missing_for_top": 1})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["read"] == 1 and out["of"] == 1
    assert all(p["count"] == 1 and p["titles"] for p in out["people"])
    # a requester can't read the library through it
    r = await c.post("/auth/keys", json={"name": "k", "scopes": ["discovery:read"]})
    async with httpx.AsyncClient(transport=c._transport, base_url=str(c.base_url),
                                 headers={"X-Api-Key": r.json()["key"]}) as k:  # fmt: skip
        assert (await k.get("/titles/people")).status_code == 403


def test_harmless_changes_are_marked_in_the_api_description() -> None:
    spec = json.loads((Path(__file__).parent.parent / "web" / "openapi.json").read_text("utf-8"))
    marked = {(m.upper(), p) for p, ops in spec["paths"].items() for m, op in ops.items()
              if isinstance(op, dict) and op.get("x-fetchbox-harmless")}  # fmt: skip
    assert ("POST", "/api/v1/titles") in marked
    assert ("DELETE", "/api/v1/titles/{title_id}") not in marked
    assert ("PATCH", "/api/v1/system/config") not in marked
    assert all(m != "GET" for m, _ in marked)
    # every marked one is on the list, every listed one marked (the description is current)
    again = mark(json.loads(json.dumps(spec)))
    assert {(m.upper(), p) for p, ops in again["paths"].items() for m, op in ops.items()
            if isinstance(op, dict) and op.get("x-fetchbox-harmless")} == marked  # fmt: skip
    assert harmless("GET", "/anything") and not harmless("DELETE", "/blocklist/x1")


def test_one_list_of_whats_harmless() -> None:
    """fetchbox-mcp keeps a copy for older Fetchboxes (whose API description has no marks):
    the same list, so the two never disagree."""
    assert list(MCP_SAFE) == list(FETCHBOX_SAFE)
    for _, pattern in FETCHBOX_SAFE:
        re.compile(pattern)
