"""Fetchbox for AI assistants (fetchbox-mcp/): its tools against a real Fetchbox, through an
MCP client, with keys of different scopes: what a key may not do is said, never done."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from mcp import Client

from fetchbox_mcp.server import Fetchbox, build, main
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_musicbrainz import ARTIST, fake_mb

DUNE = 438631


async def _key(c: httpx.AsyncClient, scopes: list[str]) -> str:
    r = await c.post("/auth/keys", json={"name": "assistant", "scopes": scopes})
    assert r.status_code == 201, r.text
    return str(r.json()["key"])


@asynccontextmanager
async def _assistant(server: Running, key: str) -> AsyncIterator[Client]:
    fb = Fetchbox("http://test", key, transport=httpx.ASGITransport(app=server.app))
    async with Client(build(fb)) as client:
        yield client


async def _call(client: Client, tool: str, **args: Any) -> tuple[bool, Any]:
    r = await client.call_tool(tool, args)
    text = "".join(getattr(b, "text", "") for b in r.content)
    try:
        return bool(r.is_error), json.loads(text)
    except ValueError:
        return bool(r.is_error), text


async def test_the_tools_and_what_they_say(server: Running, c: httpx.AsyncClient) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        tools = {t.name: t for t in (await a.list_tools()).tools}
        assert set(tools) == {
            "fetchbox_status", "search", "library", "title", "downloads", "calendar", "activity",
            "requests", "quality_profiles", "recommend", "trending", "browse", "my_requests",
            "request", "add_movie_or_show", "add_artist", "add_album_or_song", "search_for_title",
            "pause_download", "resume_download", "approve_request", "decline_request",
            "details", "person", "episodes", "get_season", "get_episode", "whats_new",
            "allow_bigger_files", "set_quality", "add_version", "keep_forever", "leaving_soon",
            "find_releases", "grab_release", "other_kinds", "search_other", "add_other",
            "watched", "recently_watched", "albums", "get_album", "people_in_library",
            "listened_lately", "artist_connections", "files", "disk_space", "get_another_copy",
            "block_release", "blocked_releases", "unblock_release", "where_to_watch", "watchlist",
            "answer_watchlist", "sync_watchlists", "follow_list", "request_music",
            "request_other", "savable", "save_link", "choose_album_songs", "plugin_actions",
            "plugin_tools", "library_summary", "set_looking", "download_again",
            "cancel_download", "remove_title", "media_server_library", "better_copies",
            "answer_better_copies", "connections", "search_by_subject",
            "complete_collections", "follow_person", "follow_series",
            "run_plugin_action", "mark_notifications_read", "api_endpoints", "api_call",
            "api_call_destructive", "add_many", "follow_acquisition", "acquisition_status",
        }  # fmt: skip
        # what only looks says so; nothing removes or deletes
        does = {"add_movie_or_show", "add_artist", "add_album_or_song", "search_for_title",
                "pause_download", "resume_download", "approve_request", "decline_request",
                "request", "get_season", "get_episode", "allow_bigger_files", "set_quality",
                "add_version", "keep_forever", "grab_release", "add_other",
                "get_album", "get_another_copy", "block_release", "unblock_release",
                "answer_watchlist", "sync_watchlists", "follow_list", "request_music",
                "request_other", "save_link", "choose_album_songs", "run_plugin_action",
                "mark_notifications_read", "api_call", "api_call_destructive",
                "add_many", "set_looking", "download_again", "cancel_download",
                "answer_better_copies", "follow_person", "follow_series",
                "remove_title"}  # fmt: skip
        # what deletes says so, and does nothing without the person's yes
        destroys = {"api_call_destructive", "cancel_download", "remove_title"}
        for name, t in tools.items():
            looks = name not in does
            assert t.annotations is not None and t.annotations.read_only_hint is looks, name
            # (the one that deletes or changes settings says so: assistants ask first)
            assert bool(t.annotations.destructive_hint) is (name in destroys), name
            if name in destroys:
                assert {"what_will_happen", "user_agreed"} <= set(t.input_schema["required"])
        # (a tool named for removing or deleting is one of those)
        assert all(n in destroys for n in tools if "remove" in n or "delete" in n)

        err, status = await _call(a, "fetchbox_status")
        assert not err and status["version"] and status["health"] in ("ok", "warning", "error")
        # the computer Fetchbox runs on (not the assistant's): its own status says
        import socket

        pc = status["computer"]
        assert pc["name"] == socket.gethostname() and pc["system"] and pc["cpus"] >= 1
        assert pc["data_folder"] and pc["memory_gb"] > 0


async def test_find_add_and_look(server: Running, c: httpx.AsyncClient, fakes: Fakes) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        err, found = await _call(a, "search", query="Dune", kind="movie")
        assert not err, found
        dune = next(m for m in found["movies"] if m["tmdb_id"] == DUNE)
        assert "in_library" not in dune

        err, profiles = await _call(a, "quality_profiles", kind="movie")
        hd = next(p for p in profiles["profiles"] if p["name"] == "1080p")
        err, added = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE,
                                 quality_profile_id=hd["id"], search_now=False)  # fmt: skip
        assert not err, added
        tid = added["added"]["id"]
        assert added["added"]["status"] == "Looking for it"
        t = (await c.get(f"/titles/{tid}")).json()
        assert (t["tmdb_id"], t["profile_id"]) == (DUNE, hd["id"])

        # now it says it's here, by its library id
        err, found = await _call(a, "search", query="Dune", kind="movie")
        assert next(m for m in found["movies"] if m["tmdb_id"] == DUNE)["in_library"] == tid
        err, lib = await _call(a, "library", name="dune")
        assert [x["id"] for x in lib["titles"]] == [tid] and lib["more"] is False
        err, lib = await _call(a, "library", name="nothing like it")
        assert lib["titles"] == []
        # "what do I have": only what's downloaded, with how many there are in all
        assert lib["in_all"] == {"titles": 0, "have": 0, "wanted": 0}
        err, lib = await _call(a, "library", kind="movie", have="have")
        assert lib["titles"] == [] and lib["in_all"]["wanted"] >= 1
        from sqlalchemy import update

        from fetchbox.modules.media.models import WantedItem

        async with server.app.state.fb.db.sessionmaker() as s:
            await s.execute(update(WantedItem).where(WantedItem.title_id == tid)
                            .values(state="acquired"))  # fmt: skip
            await s.commit()
        err, lib = await _call(a, "library", kind="movie", have="have")
        assert [x["id"] for x in lib["titles"]] == [tid] and lib["in_all"]["have"] == 1
        err, lib = await _call(a, "library", kind="movie", status="have_it")
        assert [x["id"] for x in lib["titles"]] == [tid] and lib["by_status"]["Have it"] == 1
        err, lib = await _call(a, "library", kind="movie", have="wanted")
        assert tid not in [x["id"] for x in lib["titles"]]
        err, one = await _call(a, "title", title_id=tid)
        assert one["id"] == tid and one["quality_profile_id"] == hd["id"]

        # added twice: Fetchbox's own words, as an error the assistant reads
        err, again = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE)
        assert err and "already in the library" in again
        err, missing = await _call(a, "title", title_id="nope")
        assert err and "does not exist" in missing

        for tool in ("downloads", "calendar", "activity", "requests"):
            err, out = await _call(a, tool)
            assert not err, (tool, out)
        err, act = await _call(a, "activity")
        assert act["activity"], "the add shows in Activity"


async def test_an_artist(server: Running, c: httpx.AsyncClient) -> None:
    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    async with _assistant(server, await _key(c, ["*"])) as a:
        err, added = await _call(a, "add_artist", mbid=ARTIST, albums="none", search_now=False)
        assert not err, added
        assert added["added"]["name"] == "Portishead" and added["added"]["kind"] == "music"


async def test_a_read_only_key_can_look_but_not_add(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    key = await _key(c, ["media:read", "discovery:read", "downloads:read", "profiles:read"])
    async with _assistant(server, key) as a:
        err, found = await _call(a, "search", query="Dune", kind="movie")
        assert not err and found["movies"]
        err, said = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE)
        assert err and "isn't allowed" in said and "media:write" in said
        assert "Settings > Apps & API keys" in said
        err, said = await _call(a, "pause_download", download_id="x")
        assert err and "downloads:write" in said
    assert (await c.get("/titles")).json()["items"] == []  # nothing was added


async def test_a_wrong_key_and_no_fetchbox(server: Running) -> None:
    async with _assistant(server, "fb_wrong_key") as a:
        err, said = await _call(a, "library")
        assert err and "didn't accept the API key" in said

    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    fb = Fetchbox("http://192.0.2.1:8787", "fb_x", transport=httpx.MockTransport(refuse))
    async with Client(build(fb)) as a:
        err, said = await _call(a, "downloads")
        assert err and "Couldn't reach Fetchbox at http://192.0.2.1:8787" in said


def test_it_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FETCHBOX_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="FETCHBOX_API_KEY"):
        main([])


async def test_recommendations(server: Running, client: httpx.AsyncClient) -> None:
    # (no TMDB key: Explore from the built-in sources, offline here)
    async with _assistant(server, await _key(client, ["*"])) as a:
        err, rows = await _call(a, "recommend", kind="movie")
        assert not err, rows
        err, like = await _call(a, "recommend", like_tmdb_id=DUNE, kind="movie")
        assert not err, like
        err, _ = await _call(a, "recommend", like_title_id="nope")
        assert err
        for kind in ("movie", "series", "music"):
            for which in ("popular", "most_downloaded"):
                err, out = await _call(a, "trending", kind=kind, list=which)
                assert not err, (kind, which, out)


async def test_a_friend_signed_in_requests(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    from tests.test_requests import requester

    async def media_server() -> tuple[str, str]:
        return ("plex", "Plex")

    server.app.state.integrations.media_server = media_server  # (requests need one)
    async with requester(server, c, "Sam"):
        fb = Fetchbox("http://test", username="Sam", password="family-pass",
                      transport=httpx.ASGITransport(app=server.app))  # fmt: skip
        async with Client(build(fb)) as a:
            err, found = await _call(a, "search", query="Dune", kind="movie")
            assert not err and any(m["tmdb_id"] == DUNE for m in found["movies"])
            err, asked = await _call(a, "request", kind="movie", name="Dune", tmdb_id=DUNE,
                                     year=2021, note="for the weekend")  # fmt: skip
            assert not err, asked
            assert asked["requested"]["state"] in ("pending", "approved")
            err, mine = await _call(a, "my_requests")
            assert [r["name"] for r in mine["requests"]] == ["Dune"]
            # the library and adding: not theirs
            err, said = await _call(a, "library")
            assert err and "This account isn't allowed" in said
            err, said = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE)
            assert err and "isn't allowed" in said
        # the admin sees it, and answers it through their assistant
        async with _assistant(server, await _key(c, ["*"])) as admin:
            err, pending = await _call(admin, "requests")
            if asked["requested"]["state"] == "pending":
                rid = pending["requests"][0]["id"]
                assert pending["requests"][0]["who"] == "Sam"
                err, out = await _call(admin, "decline_request", request_id=rid, reason="Not now")
                assert not err and out["declined"]["state"] == "declined"

    bad = Fetchbox("http://test", username="Sam", password="wrong",
                   transport=httpx.ASGITransport(app=server.app))  # fmt: skip
    async with Client(build(bad)) as a:
        err, said = await _call(a, "my_requests")
        assert err and "Couldn't sign in to Fetchbox as 'Sam'" in said


async def test_explores_rows_in_words() -> None:
    """Explore's rows as the assistant reads them: what each row is, and what's yours."""

    def fetchbox(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/api/v1/trending/explore"
        item = {"tmdb_id": 1, "name": "Arrival", "year": 2016, "title_id": "t1"}
        return httpx.Response(200, json={"rows": [
            {"key": "trending", "items": [item]},
            {"key": "because", "because": "Dune", "watched": True, "items": [item]},
            {"key": "service", "service": "Netflix", "items": []},
        ]})  # fmt: skip

    fb = Fetchbox("http://fb", "fb_x", transport=httpx.MockTransport(fetchbox))
    async with Client(build(fb)) as a:
        err, out = await _call(a, "recommend", kind="movie")
    assert not err, out
    assert [r["row"] for r in out["rows"]] == [
        "trending", "because you watched Dune", "popular on Netflix",
    ]  # fmt: skip
    assert out["rows"][0]["titles"] == [
        {"tmdb_id": 1, "name": "Arrival", "year": 2016, "in_library": "t1"}
    ]


async def test_browsing_by_mood_and_genre(server: Running, client: httpx.AsyncClient) -> None:
    async with _assistant(server, await _key(client, ["*"])) as a:
        for kind in ("movie", "series", "music"):
            err, choices = await _call(a, "browse", kind=kind)
            assert not err, (kind, choices)
        err, out = await _call(a, "browse", kind="movie", mood="cozy")
        assert not err and out["browsing"] == "cozy", out
        err, said = await _call(a, "browse", kind="movie", genre="no such genre")
        assert err and "To choose from" in said


async def test_browsing_in_words() -> None:
    def fetchbox(req: httpx.Request) -> httpx.Response:
        p, q = req.url.path, req.url.params
        if p == "/api/v1/trending/explore":
            return httpx.Response(200, json={
                "moods": [{"id": 0, "name": "", "mood": "cozy"}],
                "genres": [{"id": 27, "name": "Horror"}],
            })  # fmt: skip
        if p == "/api/v1/trending/explore/genre":
            assert q.get("genre") == "27" and q.get("kind") == "movie"
            return httpx.Response(200, json=[{"tmdb_id": 9, "name": "Alien", "year": 1979}])
        if p == "/api/v1/trending/shelves":
            return httpx.Response(200, json={
                "moods": [{"ref": "m:chill", "mood": "chill"}],
                "genres": [{"ref": "g:jazz", "name": "Jazz"}],
            })  # fmt: skip
        if p == "/api/v1/trending/shelves/tile":
            assert q.get("ref") == "g:jazz"
            return httpx.Response(
                200, json=[{"album": {"name": "Kind of Blue"}, "artist": {"name": "Miles Davis"}}]
            )
        return httpx.Response(404)

    fb = Fetchbox("http://fb", "fb_x", transport=httpx.MockTransport(fetchbox))
    async with Client(build(fb)) as a:
        _, choices = await _call(a, "browse", kind="movie")
        assert choices == {"moods": ["cozy"], "genres": ["Horror"]}
        _, out = await _call(a, "browse", kind="movie", genre="horror")
        assert out["titles"] == [{"tmdb_id": 9, "name": "Alien", "year": 1979}]
        _, out = await _call(a, "browse", kind="music", genre="Jazz")
        assert out["titles"] == [{"album": "Kind of Blue", "artist": "Miles Davis"}]


async def test_adding_while_its_source_is_busy_or_doesnt_know_it(
    server: Running, c: httpx.AsyncClient, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    import fetchbox_mcp.server as srv

    monkeypatch.setattr(srv, "ADD_WAIT", 2.0)
    async with _assistant(server, await _key(c, ["*"])) as a:
        # TMDB down: added in the background (as the Add dialog does), said to be under way
        fakes.tmdb.fail_next = [503] * 50
        err, out = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE,
                               name="Dune", search_now=False)  # fmt: skip
        assert not err and out["adding"] is True and "background" in out["note"], out
        fakes.tmdb.fail_next = []
        # a title its source doesn't know: its words
        monkeypatch.setattr(srv, "ADD_WAIT", 20.0)
        err, said = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=999999,
                                name="Nothing", search_now=False)  # fmt: skip
        assert err and "Couldn't add Nothing" in said, said
