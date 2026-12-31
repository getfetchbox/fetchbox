"""fetchbox-mcp's everyday basics: how big the library is, the library by name or year,
stop and start looking for a movie, and removing a title or cancelling a download only
with the person's yes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_mcp import DUNE, _key
from tests.test_mcp_general import _assistant, _call, _dune
from tests.test_media_servers import PLEX_TOKEN, FakeServers, _add, servers  # noqa: F401


async def test_the_basics(server: Running, c: httpx.AsyncClient, fakes: Fakes) -> None:
    tid = await _dune(c)
    key = await _key(c, ["*"])
    asked: list[str] = []
    async with _assistant(server, key, answer="accept", asked=asked) as a:
        err, s = await _call(a, "library_summary")
        assert not err and s["library"]["movies"]["titles"] >= 1, s
        assert s["library"]["movies"]["here"] == 0
        err, lib = await _call(a, "library", kind="movie", sort="name", year_from=2021,
                               year_to=2021)  # fmt: skip
        assert not err and tid in [x["id"] for x in lib["titles"]]
        err, lib = await _call(a, "library", kind="movie", year_to=1990)
        assert tid not in [x["id"] for x in lib["titles"]]
        # stop looking, start again (it stays in the library either way)
        err, got = await _call(a, "set_looking", title_id=tid, looking=False)
        assert not err and got["changed"] == 1, got
        t = (await c.get(f"/titles/{tid}")).json()
        assert [w["monitored"] for w in t["wanted"]] == [False]
        err, got = await _call(a, "set_looking", title_id=tid, looking=True)
        assert (await c.get(f"/titles/{tid}")).json()["wanted"][0]["monitored"] is True
        # cancelling and removing: only with a yes
        err, got = await _call(a, "cancel_download", download_id="nope",
                               what_will_happen="Cancel the Dune download",
                               user_agreed=False)  # fmt: skip
        assert err and "ask the person first" in str(got)
        err, got = await _call(a, "remove_title", title_id=tid,
                               what_will_happen="Remove Dune, keeping its files",
                               user_agreed=True)  # fmt: skip
        assert not err and got == {"removed": "Dune", "files_deleted": False}, got
        assert "Remove Dune, keeping its files" in asked[-1]
        assert (await c.get(f"/titles/{tid}")).status_code == 404
    tid = await _dune(c)
    async with _assistant(server, key, answer="decline") as a:
        err, got = await _call(a, "remove_title", title_id=tid,
                               what_will_happen="Remove Dune and its files", user_agreed=True,
                               delete_files=True)  # fmt: skip
        assert err and "didn't confirm" in str(got)
        assert (await c.get(f"/titles/{tid}")).status_code == 200
    assert DUNE


async def test_whats_on_the_media_server(server: Running, c: httpx.AsyncClient, fakes: Fakes,
                                         servers: FakeServers) -> None:  # noqa: F811  # fmt: skip
    """What's in Plex, by name, through Fetchbox; and every answer naming a movie Plex has
    says so (as the web app's "In Plex"), whether or not Fetchbox manages it."""
    servers.plex_library = [
        {"type": "movie", "title": "Dune", "year": 2021, "ratingKey": "1",
         "Guid": [{"id": f"tmdb://{DUNE}"}]},
    ]  # fmt: skip
    await _add(c, {"kind": "plex", "name": "Plex", "settings": {
        "url": "http://plex:32400", "token": PLEX_TOKEN}})  # fmt: skip
    async with _assistant(server, await _key(c, ["*"])) as a:
        err, lib = await _call(a, "media_server_library")
        assert not err and lib["server"] == "Plex" and lib["has_in_all"] == 1, lib
        assert [(t["name"], t["year"], t["tmdb_id"]) for t in lib["titles"]] == [
            ("Dune", 2021, DUNE)]  # fmt: skip
        assert "title_id" not in lib["titles"][0]  # (not in Fetchbox)
        err, found = await _call(a, "search", query="Dune", kind="movie")
        dune = next(m for m in found["movies"] if m["tmdb_id"] == DUNE)
        assert dune["on_media_server"] == "Plex" and "in_library" not in dune


async def test_downloadable_and_connections(
    server: Running, c: httpx.AsyncClient, fakes: Fakes, monkeypatch: Any
) -> None:
    """Every answer naming a movie that's downloadable now says so (the poster's violet
    Downloadable: its quality, seeders, when seen); `connections` gives Settings' statuses."""
    from fetchbox.modules.trending.ready import Mark, ReadyOut

    seen = datetime.now(UTC)

    async def known() -> ReadyOut:
        return ReadyOut(movie={str(DUNE): Mark(quality="2160p", seeders=50, checked_at=seen)})

    monkeypatch.setattr(server.app.state.ready, "known", known)
    async with _assistant(server, await _key(c, ["*"])) as a:
        err, found = await _call(a, "search", query="Dune", kind="movie")
        dune = next(m for m in found["movies"] if m["tmdb_id"] == DUNE)
        assert dune["downloadable_now"]["quality"] == "2160p"
        assert dune["downloadable_now"]["seeders"] == 50
        err, conn = await _call(a, "connections")
        assert not err, conn
        assert any(p["role"] == "Admin" for p in conn["people"])
        err, status = await _call(a, "fetchbox_status")
        assert not err and "computer" in status


def test_request_words_as_the_requests_page() -> None:
    from fetchbox_mcp.server import keep_words, request_words

    soon = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    later = (datetime.now(UTC) + timedelta(days=20)).isoformat()
    assert request_words({"state": "pending"}, admin=True) == "Waiting for you"
    assert request_words({"state": "pending"}, admin=False) == "Waiting for approval"
    assert request_words({"state": "declined"}, admin=True) == "Declined"
    assert request_words({"state": "done"}, admin=True) == "Ended (still in the library)"
    assert request_words({"state": "approved"}, admin=True) == "Approved"
    leaving = {"state": "approved", "available_at": "2026-01-01", "expires_at": soon}
    assert request_words(leaving, admin=False) == "Leaving soon"
    here = {"state": "approved", "available_at": "2026-01-01", "expires_at": later,
            "title": {"label": "✓ Have it"}}  # fmt: skip
    assert request_words(here, admin=False) == "Have it"
    assert keep_words({"owned_before": True}) == "Kept (was here before)"
    assert keep_words({"keep": "forever"}) == "Kept for good"
    assert keep_words({"state": "approved", "expires_at": later}) in ("20 days left",
                                                                      "19 days left")  # fmt: skip
    assert keep_words({"keep": "watched"}) == "Keep until watched"
