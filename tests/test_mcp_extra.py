"""fetchbox-mcp's fifth round: a copy's files, the drives, another copy and blocking, where
to watch, watchlists, friends' music and plugins' kinds requests and save links, an album's
songs, plugins' actions, notifications, prompts. Nothing it sends deletes a file."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
from mcp import Client

from fetchbox_mcp.server import Fetchbox, build
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_mcp import DUNE, _assistant, _call, _key

Route = Callable[[httpx.Request], Any]


def _fake(routes: dict[str, Route], sent: list[tuple[str, str, Any]] | None = None) -> Fetchbox:
    def handle(req: httpx.Request) -> httpx.Response:
        path = req.url.path.removeprefix("/api/v1")
        if sent is not None and req.method != "GET":
            sent.append((req.method, path, json.loads(req.content) if req.content else None))
        f = routes.get(f"{req.method} {path}") or routes.get(path)
        if f is None:
            return httpx.Response(404, json={"detail": f"no {path}"})
        out = f(req)
        if isinstance(out, httpx.Response):
            return out
        return httpx.Response(200, json=out)

    return Fetchbox("http://fb", "fb_x", transport=httpx.MockTransport(handle))


async def _ask(fb: Fetchbox, tool: str, **args: Any) -> tuple[bool, Any]:
    async with Client(build(fb)) as a:
        r = await a.call_tool(tool, args)
    text = "".join(getattr(b, "text", "") for b in r.content)
    try:
        return bool(r.is_error), json.loads(text)
    except ValueError:
        return bool(r.is_error), text


async def test_against_a_real_fetchbox(server: Running, c: httpx.AsyncClient, fakes: Fakes) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        tools = {t.name: t for t in (await a.list_tools()).tools}
        # (the progress hook isn't something the assistant fills in)
        assert "ctx" not in json.dumps(tools["people_in_library"].input_schema)
        prompts = {p.name for p in (await a.list_prompts()).prompts}
        assert prompts == {"weekly_roundup", "watch_tonight", "tidy_up"}

        _, added = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE, search_now=False)
        tid = added["added"]["id"]
        err, f = await _call(a, "files", title_id=tid)
        assert not err and f["files"] == "none here yet", f
        err, space = await _call(a, "disk_space")
        assert not err and space["folders"], space
        err, w = await _call(a, "where_to_watch", title_id=tid)
        assert not err and "isn't on your media server" in w["found"]
        err, wl = await _call(a, "watchlist", state="all")
        assert not err and wl["items"] == "none", wl
        err, b = await _call(a, "blocked_releases")
        assert not err and b == {"blocked": "none"}
        err, acts = await _call(a, "plugin_actions")
        assert not err and isinstance(acts["actions"], str)
        err, _ = await _call(a, "mark_notifications_read")
        assert not err
        err, new = await _call(a, "whats_new", mark_read=True)
        assert not err, new
        # another copy of something with no file yet: searched for, nothing deleted
        err, again = await _call(a, "get_another_copy", title_id=tid)
        assert not err or "Nothing" in str(again) or "nothing" in str(again), again


async def test_your_copy_in_words() -> None:
    fb = _fake({
        "/titles/t1": lambda r: {"id": "t1", "kind": "series", "name": "Severance"},
        "/titles/t1/episodes": lambda r: [{"number": 1, "episodes": [
            {"number": 1, "wanted": {"id": "w1"}}, {"number": 2, "wanted": {"id": "w2"}}]}],
        "/titles/t1/files": lambda r: [
            {"relative_path": "Severance/Season 01/Severance - S01E02.mkv", "size": 4 * 10**9,
             "wanted_item_ids": ["w2"], "release_group": "NTb",
             "quality": {"name": "WEB 2160p", "resolution": "2160p", "source": "web"},
             "mediainfo": {"video_codec": "hevc", "hdr": ["DV", "HDR10"],
                           "audio_codecs": ["eac3 atmos"], "audio_channels": "5.1",
                           "audio_languages": ["en"], "subtitle_languages": ["en", "fr"],
                           "duration_seconds": 3300},
             "sidecars": [{"name": "Severance - S01E02.en.srt"}]},
            {"relative_path": "Severance/Season 01/Severance - S01E01.mkv", "size": 3 * 10**9,
             "wanted_item_ids": ["w1"], "quality": {"name": "WEB 1080p", "resolution": "1080p"}},
        ],
    })  # fmt: skip
    err, out = await _ask(fb, "files", title_id="t1")
    assert not err
    assert [x["episode"] for x in out["files"]] == ["S01E01", "S01E02"]
    assert out["files"][1] == {
        "file": "Severance - S01E02.mkv", "episode": "S01E02", "size": "4.0 GB",
        "quality": "WEB 2160p", "resolution": "2160p", "source": "web", "video": "hevc",
        "hdr": ["DV", "HDR10"], "audio": ["eac3 atmos"], "audio_channels": "5.1",
        "audio_languages": ["en"], "subtitles_inside": ["en", "fr"],
        "subtitles_beside": ["Severance - S01E02.en.srt"], "minutes": 55, "release_group": "NTb",
    }  # fmt: skip
    assert out["total_size"] == "7.0 GB"


async def test_space_another_copy_and_blocking() -> None:
    sent: list[tuple[str, str, Any]] = []
    fb = _fake({
        "/destinations": lambda r: [
            {"name": "Movies", "media_kind": "movie", "path": "/data/movies", "status": "online"},
            {"name": "TV", "media_kind": "series", "path": "/srv/tv", "status": "low_space",
             "free_bytes": 5 * 10**9, "total_bytes": 100 * 10**9}],
        "/storage/mounts": lambda r: [
            {"path": "/", "free": 10, "total": 100},
            {"path": "/data", "free": 500 * 10**9, "total": 2000 * 10**9, "network": True}],
        "/titles/t1": lambda r: {"id": "t1", "kind": "movie", "name": "Dune",
                                 "wanted": [{"id": "w1"}]},
        "POST /wanted/w1/redownload": lambda r: {"search_job_id": "j1", "wanted": {}},
        "POST /blocklist": lambda r: {"id": "b1", "release_title": "Dune.2021.CAM"},
    }, sent)  # fmt: skip
    _, space = await _ask(fb, "disk_space")
    assert space["folders"] == [{"folder": "Movies", "for": "movie", "path": "/data/movies",
                                 "status": "online", "free": "500 GB", "total": "2.0 TB",
                                 "free_percent": 25, "network_share": True},
                                {"folder": "TV", "for": "series", "path": "/srv/tv",
                                 "status": "low_space", "free": "5.0 GB", "total": "100 GB",
                                 "free_percent": 5}]  # fmt: skip
    _, again = await _ask(fb, "get_another_copy", title_id="t1")
    assert again["kept_your_file_until_replaced"] is True
    _, blocked = await _ask(fb, "block_release", release_id="r9", title_id="t1", reason="a cam")
    assert blocked == {"blocked": {"name": "Dune.2021.CAM", "id": "b1"}}
    assert sent == [
        ("POST", "/wanted/w1/redownload", {"blocklist": True, "delete_file": False}),
        ("POST", "/blocklist", {"release_id": "r9", "title_id": "t1", "reason": "a cam"}),
    ]


async def test_where_to_watch_and_watchlists() -> None:
    sent: list[tuple[str, str, Any]] = []
    fb = _fake({
        "/titles/t1": lambda r: {"id": "t1", "kind": "series", "name": "Severance",
                                 "tmdb_id": 95396},
        "/media-servers/link": lambda r: {"server": "Plex", "app": "Plex", "url": "https://plex/s",
                                          "seasons": {"1": "https://plex/s1"},
                                          "episodes": {"1:2": "https://plex/e2"}},
        "/watchlist/items": lambda r: [{"id": "i1", "name": "Heat", "year": 1995,
                                        "kind": "movie", "account": "Sam", "source": "Plex",
                                        "state": "waiting"}],
        "/watchlist/lists": lambda r: [],
        "POST /watchlist/items/i1/dismiss": lambda r: {"state": "dismissed"},
    }, sent)  # fmt: skip
    _, w = await _ask(fb, "where_to_watch", title_id="t1", season=1, episode=2)
    assert w == {"open": "https://plex/e2", "in": "Plex", "server": "Plex"}
    _, w = await _ask(fb, "where_to_watch", title_id="t1", season=3)
    assert w == {"found": "Season 3 isn't on Plex (yet)"}
    _, wl = await _ask(fb, "watchlist")
    assert wl == {"items": [{"id": "i1", "name": "Heat", "year": 1995, "kind": "movie",
                             "whose": "Sam", "from": "Plex", "state": "waiting"}]}  # fmt: skip
    _, ans = await _ask(fb, "answer_watchlist", item_id="i1", add=False)
    assert ans == {"item": "i1", "skipped": True, "state": "dismissed"}
    assert sent == [("POST", "/watchlist/items/i1/dismiss", None)]


async def test_friends_ask_for_music_and_comics_and_save() -> None:
    sent: list[tuple[str, str, Any]] = []
    fb = _fake({
        "/requests/music-song": lambda r: {"artist": "Blur", "artist_mbid": "a1",
                                           "album": "Blur", "album_mbid": "al1",
                                           "recording": "rec1", "title": "Song 2", "year": 1997},
        "POST /requests": lambda r: {"id": "q1", "name": json.loads(r.content)["name"],
                                     "state": "pending"},
        "/requests/files": lambda r: [{"id": "f1", "target": "version", "label": "1080p",
                                       "size": 2 * 10**9, "subtitles": [{"part": "en"}]}],
        "POST /requests/files/link": lambda r: {"url": "https://fb/save/x", "name": "Dune.mkv",
                                                "size": 2 * 10**9},
        "/music/find": lambda r: httpx.Response(403, json={"detail": "requires scope"}),
        "/requests/music-find": lambda r: {"artists": [{"mbid": "a1", "name": "Blur"}],
                                           "albums": [], "songs": []},
    }, sent)  # fmt: skip
    _, r = await _ask(fb, "request_music", what="song", title="Song 2", artist="Blur")
    assert r == {"requested": {"id": "q1", "name": "Song 2 · Blur", "state": "pending"}}
    _, r = await _ask(fb, "request_other", kind_id="comics", ref="cv:1", name="Saga")
    assert r["requested"]["name"] == "Saga"
    song = {"recording": "rec1", "title": "Song 2"}
    assert sent[0] == ("POST", "/requests", {
        "kind": "music", "name": "Song 2 · Blur", "mbid": "a1", "year": 1997,
        "options": {"album_mbid": "al1", "song": song}})  # fmt: skip
    assert sent[1] == ("POST", "/requests", {"kind": "comics", "name": "Saga",
                                             "options": {"ref": "cv:1"}})  # fmt: skip
    _, files = await _ask(fb, "savable", title_id="t1")
    assert files["files"] == [{"id": "f1", "target": "version", "what": "1080p",
                               "size": "2.0 GB", "subtitles": ["en"]}]  # fmt: skip
    _, link = await _ask(fb, "save_link", title_id="t1", file_id="f1", target="version")
    assert link == {"link": "https://fb/save/x", "name": "Dune.mkv", "size": "2.0 GB",
                    "lasts": "a day"}  # fmt: skip
    # someone who requests: music found through Discover's search
    _, found = await _ask(fb, "search", query="blur", kind="music")
    assert found["artists"] == [{"mbid": "a1", "name": "Blur"}]


async def test_an_albums_songs_chosen() -> None:
    sent: list[tuple[str, str, Any]] = []
    tracks = [
        {"number": n, "disc": 1, "name": name, "recording": f"r{n}", "here": False}
        for n, name in [(1, "Airbag"), (2, "Paranoid Android"), (3, "Subterranean Homesick Alien")]
    ] + [{"number": 1, "disc": 2, "name": "Polyethylene", "recording": "d2r1", "here": False}]
    fb = _fake({
        "/titles/t1/albums": lambda r: [{"id": "a1", "name": "OK Computer", "mbid": "m1",
                                         "songs": ["Airbag"], "tracks": tracks,
                                         "wanted": {"monitored": True}}],
        "PUT /titles/t1/albums/a1/songs": lambda r: None,
    }, sent)  # fmt: skip
    err, out = await _ask(fb, "choose_album_songs", title_id="t1", album="ok computer",
                          songs=["3", "2-1"])  # fmt: skip
    assert not err, out
    assert out["songs_wanted"] == ["Subterranean Homesick Alien", "Polyethylene", "Airbag"]
    body = sent[-1][2]
    assert body["delete_files"] is False and body["search"] is True
    assert [s["recording"] for s in body["songs"]] == ["r3", "d2r1", "r1"]
    err, out = await _ask(fb, "choose_album_songs", title_id="t1", album="OK Computer",
                          songs=["paranoid"], how="only")  # fmt: skip
    assert out["songs_wanted"] == ["Paranoid Android"] and sent[-1][2]["delete_files"] is False
    err, said = await _ask(fb, "choose_album_songs", title_id="t1", album="OK Computer",
                           songs=["Creep"])  # fmt: skip
    assert err and "No song 'Creep'" in said


async def test_plugins_actions_and_watched_by_you() -> None:
    sent: list[tuple[str, str, Any]] = []
    asked: list[str] = []

    def watched(r: httpx.Request) -> Any:
        asked.append(r.url.params.get("mine", ""))
        return {"watched_at": "2026-12-01T20:00:00Z", "episodes": {}, "whose": "you"}

    fb = _fake({
        "/plugins": lambda r: [
            {"id": "subtitles", "name": "Subtitles", "enabled": True, "running": True,
             "actions": [{"addon": "subs", "method": "find_missing",
                          "label": "Find missing subtitles", "on": "title", "needs_file": True}]},
            {"id": "off", "name": "Off", "enabled": False, "running": False, "actions": [
                {"addon": "x", "method": "y", "label": "Nope", "on": "library"}]},
        ],
        "POST /plugins/subtitles/actions/subs/find_missing": lambda r: {"job_id": "j9"},
        "/titles/t1": lambda r: {"id": "t1", "kind": "movie", "name": "Dune", "tmdb_id": 438631},
        "/media-servers/watched": watched,
    }, sent)  # fmt: skip
    _, acts = await _ask(fb, "plugin_actions")
    assert acts == {"actions": [{"plugin_id": "subtitles", "plugin": "Subtitles",
                                 "addon": "subs", "method": "find_missing",
                                 "does": "Find missing subtitles", "on": "title",
                                 "needs_a_file": True}]}  # fmt: skip
    _, ran = await _ask(fb, "run_plugin_action", plugin_id="subtitles", addon="subs",
                        method="find_missing", target_id="t1")  # fmt: skip
    assert ran == {"started": True, "job": "j9"}
    assert sent == [("POST", "/plugins/subtitles/actions/subs/find_missing", {"item": "t1"})]
    _, w = await _ask(fb, "watched", title_id="t1", whose="me")
    assert w["by"] == "you" and asked == ["true"]


async def test_search_finds_everything_at_once_as_adds_box_does() -> None:
    """One search: movies, shows, music, people and the plugins' kinds, side by side; one
    that can't answer is left out with a note, the rest still found."""
    titles = {
        "movie": [{"tmdb_id": 1, "name": "The Matrix", "year": 1999, "in_library": "t1"}],
        "series": [{"tmdb_id": 2, "name": "Matrix", "year": 1993, "in_library": None}],
    }
    fb = _fake({
        "/discovery/search": lambda r: titles[r.url.params["kind"]],
        "/music/find": lambda r: {"artists": [], "songs": [{"title": "Matrix", "artist": "X"}],
                                  "albums": []},
        "/discovery/people": lambda r: [{"tmdb_id": 6384, "name": "Keanu Reeves",
                                         "known_for": "Acting", "known_titles": ["The Matrix"]}],
        "/plugins/kinds": lambda r: [{"id": "comics", "name": "Comics"},
                                     {"id": "books", "name": "Books"}],
        "/plugins/kinds/comics/search": lambda r: [{"ref": "cv:1", "name": "The Matrix Comics",
                                                    "year": 2003, "title_id": None}],
        "/plugins/kinds/books/search": lambda r: httpx.Response(503, json={"detail": "busy"}),
    })  # fmt: skip
    err, found = await _ask(fb, "search", query="matrix")
    assert not err, found
    assert found["movies"][0] == {"tmdb_id": 1, "name": "The Matrix", "year": 1999,
                                  "in_library": "t1"}  # fmt: skip
    assert found["shows"][0]["name"] == "Matrix"
    assert found["songs"] == [{"title": "Matrix", "artist": "X"}]
    assert found["people"][0]["name"] == "Keanu Reeves"
    assert found["other_kinds"] == {"comics": [{"ref": "cv:1", "name": "The Matrix Comics",
                                                "year": 2003}]}  # fmt: skip
    assert "Books" in found["note"]
    # one kind alone, as before
    err, only = await _ask(fb, "search", query="matrix", kind="movie")
    assert set(only) == {"movies"}
    err, other = await _ask(fb, "search", query="matrix", kind="other")
    assert set(other) == {"other_kinds", "note"}
