"""fetchbox-mcp's second round of tools: details and people, episodes and seasons, what's
new, a title's sizes, quality, versions and keeping, choosing a release, plugins' kinds and
watching. Against a real Fetchbox where it can be (its sources faked), else Fetchbox's
answers as they come, to check what the assistant reads of them."""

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

SEVERANCE = 95396


async def _profile(c: httpx.AsyncClient, name: str, kind: str = "movie") -> str:
    profiles = (await c.get("/quality-profiles", params={"kind": kind})).json()
    return str(next(p["id"] for p in profiles if p["name"] == name))


async def test_details_and_a_movies_choices(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        err, d = await _call(a, "details", kind="movie", tmdb_id=DUNE)
        assert not err, d
        assert d["tmdb_id"] == DUNE and d["overview"] and "in_library" not in d
        hd, uhd = await _profile(c, "1080p"), await _profile(c, "2160p")
        _, added = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE,
                               quality_profile_id=hd, search_now=False)  # fmt: skip
        tid = added["added"]["id"]
        err, d = await _call(a, "details", title_id=tid)
        assert not err and d["in_library"] == tid

        # its quality, a second copy, how long it's kept
        err, q = await _call(a, "set_quality", title_id=tid, quality_profile_id=uhd,
                             search_now=False)  # fmt: skip
        assert not err and q["quality_profile_id"] == uhd
        hd_again = await _profile(c, "1080p")
        err, v = await _call(a, "add_version", title_id=tid, quality_profile_id=hd_again,
                             search_now=False)  # fmt: skip
        assert not err, v
        assert len((await c.get(f"/titles/{tid}/versions")).json()["versions"]) == 2
        # leaving after some days (set in Fetchbox), then kept for good by the assistant
        r = await c.put(f"/titles/{tid}/keep", json={"mode": "days", "days": 10})
        assert r.status_code == 200, r.text
        err, k = await _call(a, "keep_forever", title_id=tid)
        assert not err and k == {"keep": "forever"}
        assert (await c.get(f"/titles/{tid}/keep")).json()["mode"] == "forever"
        err, leaving = await _call(a, "leaving_soon")
        assert not err and leaving == {"leaving": "nothing"}

        # bigger files: any size, back to the usual; "needed" only after a refusal
        err, b = await _call(a, "allow_bigger_files", title_id=tid, size="any", search_now=False)
        assert not err and b["any_size"] is True
        assert (await c.get(f"/titles/{tid}")).json()["any_size"] is True
        err, b = await _call(a, "allow_bigger_files", title_id=tid, size=1.5, search_now=False)
        assert not err and b["times_the_usual_size"] == 1.5
        err, b = await _call(a, "allow_bigger_files", title_id=tid, size="default")
        t = (await c.get(f"/titles/{tid}")).json()
        assert not err and (t["any_size"], t["size_allowance"]) == (False, None)
        err, said = await _call(a, "allow_bigger_files", title_id=tid, size="needed")
        assert err and "too large" in said

        # releases: no indexers here, so none (and not an error)
        err, rel = await _call(a, "find_releases", title_id=tid)
        assert not err and rel["releases"] == "none found", rel

        # nothing watched: no media server
        err, w = await _call(a, "watched", title_id=tid)
        assert not err and w["watched"] is False
        err, w = await _call(a, "recently_watched")
        assert not err and isinstance(w["watched"], str)
        err, new = await _call(a, "whats_new")
        assert not err, new
        err, kinds = await _call(a, "other_kinds")
        assert not err and kinds == {"kinds": "none (no plugin adds one)"}


async def test_a_shows_seasons_and_episodes(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        err, d = await _call(a, "details", kind="series", tmdb_id=SEVERANCE)
        assert not err and d["seasons"], d
        # just season 1
        err, added = await _call(a, "add_movie_or_show", kind="series", tmdb_id=SEVERANCE,
                                 only_season=1, search_now=False)  # fmt: skip
        assert not err, added
        tid = added["added"]["id"]
        seasons = {s["number"]: s for s in (await c.get(f"/titles/{tid}/episodes")).json()}
        assert seasons[1]["monitored"] and not seasons[2]["monitored"]
        err, eps = await _call(a, "episodes", title_id=tid)
        one = next(s for s in eps["seasons"] if s["season"] == 1)
        two = next(s for s in eps["seasons"] if s["season"] == 2)
        assert one["getting_it"] and not two["getting_it"]
        assert one["episodes"] == len(seasons[1]["episodes"])
        err, eps = await _call(a, "episodes", title_id=tid, season=2)
        assert [e["status"] for e in eps["seasons"][0]["list"]] == ["Not monitored"] * len(
            seasons[2]["episodes"]
        )
        err, said = await _call(a, "episodes", title_id=tid, season=9)
        assert err and "no season 9" in said
        # season 2 too, then one episode of it off again
        err, s2 = await _call(a, "get_season", title_id=tid, season=2, search_now=False)
        assert not err and s2["getting_it"] is True
        err, e = await _call(a, "get_episode", title_id=tid, season=2, episode=1, get=False)
        assert not err and e["getting_it"] is False
        seasons = {s["number"]: s for s in (await c.get(f"/titles/{tid}/episodes")).json()}
        assert [ep["wanted"]["monitored"] for ep in seasons[2]["episodes"]][:2] == [False, True]
        err, said = await _call(a, "get_episode", title_id=tid, season=2, episode=99)
        assert err and "No season 2 episode 99" in said


def _fake(routes: dict[str, Callable[[httpx.Request], Any]]) -> Fetchbox:
    """A Fetchbox answering these paths (each: a function of the request -> its JSON)."""

    def handle(req: httpx.Request) -> httpx.Response:
        f = routes.get(req.url.path.removeprefix("/api/v1"))
        return httpx.Response(200, json=f(req)) if f else httpx.Response(404, json={})

    return Fetchbox("http://fb", "fb_x", transport=httpx.MockTransport(handle))


async def _ask(fb: Fetchbox, tool: str, **args: Any) -> Any:
    async with Client(build(fb)) as a:
        r = await a.call_tool(tool, args)
    text = "".join(getattr(b, "text", "") for b in r.content)
    assert not r.is_error, text
    return json.loads(text)


async def test_a_person_in_words() -> None:
    fb = _fake({
        "/discovery/people": lambda r: [
            {"tmdb_id": 1, "name": "Kyle MacLachlan", "known_for": "Acting", "popularity": 9,
             "known_titles": ["Dune"]},
            {"tmdb_id": 2, "name": "Kyle Mac", "known_for": "Acting", "popularity": 1,
             "known_titles": []},
        ],
        "/trending/explore/person/1": lambda r: {
            "person": {"tmdb_id": 1, "name": "Kyle MacLachlan", "birthday": "1959-02-22",
                       "biography": "An American actor.", "known_for": "Acting"},
            "rows": [
                {"key": "person_library", "items": [
                    {"tmdb_id": 841, "kind": "movie", "name": "Dune", "year": 1984,
                     "part": "Paul", "title_id": "t1"}]},
                {"key": "person_acting", "items": []},
            ],
        },
        "/titles": lambda r: {"items": [], "next_cursor": None},
    })  # fmt: skip
    out = await _ask(fb, "person", name="kyle maclachlan")
    assert out["name"] == "Kyle MacLachlan" and out["born"] == "1959-02-22"
    assert out["work"] == [{"row": "in the library", "titles": [
        {"tmdb_id": 841, "kind": "movie", "name": "Dune", "year": 1984, "part": "Paul",
         "in_library": "t1"}]}]  # fmt: skip
    assert [o["name"] for o in out["others_with_that_name"]] == ["Kyle Mac"]


async def test_releases_in_words_and_grabbing_one() -> None:
    grabbed: list[Any] = []

    def grab(req: httpx.Request) -> Any:
        grabbed.append(json.loads(req.content))
        return {"release_title": "Dune.2021.2160p.WEB", "created_at": "2026-12-30T10:00:00Z"}

    fb = _fake({
        "/titles/t1": lambda r: {"id": "t1", "kind": "movie", "name": "Dune",
                                 "wanted": [{"id": "w1", "state": "missing", "monitored": True}]},
        "/releases": lambda r: {"indexers_searched": 2, "failures": [
            {"indexer_name": "Slow one", "error": "timed out"}], "releases": [
            {"release_id": "r1", "quality": "WEB 2160p", "accepted": True, "rejections": [],
             "candidate": {"title": "Dune.2021.2160p.WEB", "size": 8 * 10**9, "seeders": 120,
                           "source_name": "Indexer A", "protocol": "torrent"}},
            {"release_id": "r2", "quality": "Remux 2160p", "accepted": False,
             "rejections": [{"code": "size", "message": "Too large (60 GB)"}],
             "candidate": {"title": "Dune.2021.Remux", "size": 60 * 10**9, "seeders": 30,
                           "source_name": "Indexer B", "protocol": "torrent"}},
        ]} if r.url.params.get("wanted_item_id") == "w1" else {"releases": []},
        "/grabs": grab,
    })  # fmt: skip
    out = await _ask(fb, "find_releases", title_id="t1")
    assert out["releases"][0] == {
        "release_id": "r1", "name": "Dune.2021.2160p.WEB", "quality": "WEB 2160p",
        "size": "8.0 GB", "seeders": 120, "indexer": "Indexer A", "fetchbox_would_take_it": True,
    }  # fmt: skip
    assert out["releases"][1]["why_not"] == ["Too large (60 GB)"]
    assert out["indexers_that_failed"] == ["Slow one"]
    got = await _ask(fb, "grab_release", release_id="r2", even_if_turned_down=True)
    assert got == {"grabbed": {"name": "Dune.2021.2160p.WEB", "when": "2026-12-30T10:00:00Z"}}
    assert grabbed == [{"release_id": "r2", "allow_rejected": True}]


async def test_whats_new_and_leaving_in_words() -> None:
    import datetime as dt

    now = dt.datetime.now(dt.UTC)
    recent, old = (
        (now - dt.timedelta(days=1)).isoformat(),
        (now - dt.timedelta(days=30)).isoformat(),
    )

    def history(req: httpx.Request) -> Any:
        if req.url.params["type"] == "imported":
            return {"items": [
                {"created_at": recent, "title_id": "t1", "type": "imported",
                 "data": {"path": "Dune (2021)/Dune (2021) WEB-2160p.mkv", "quality": "WEB 2160p"}},
                {"created_at": old, "title_id": "t1", "type": "imported", "data": {}},
            ], "next_cursor": "more"}  # fmt: skip
        return {"items": [], "next_cursor": None}

    fb = _fake({
        "/titles": lambda r: {"items": [{"id": "t1", "name": "Dune", "year": 2021}],
                              "next_cursor": None},
        "/history": history,
        "/notices": lambda r: {"unread": 1, "items": [
            {"created_at": recent, "text": "Dune is ready", "read": False},
            {"created_at": old, "text": "Old news", "read": True}]},
        "/keep/leaving": lambda r: [{"title_id": "t1", "expires_at": "2027-01-02T00:00:00Z"}],
    })  # fmt: skip
    out = await _ask(fb, "whats_new", days=7)
    assert out["arrived"] == [{
        "when": recent, "title": "Dune (2021)", "file": "Dune (2021) WEB-2160p.mkv",
        "quality": "WEB 2160p",
    }]  # fmt: skip
    assert out["notifications"] == [{"when": recent, "what": "Dune is ready"}]
    assert "failed" not in out
    leaving = await _ask(fb, "leaving_soon")
    assert leaving == {"leaving": [{"title": "Dune (2021)", "title_id": "t1",
                                    "on": "2027-01-02T00:00:00Z"}]}  # fmt: skip


async def test_watching_and_plugin_kinds_in_words() -> None:
    fb = _fake({
        "/titles/t1": lambda r: {"id": "t1", "kind": "series", "name": "Severance",
                                 "year": 2022, "tmdb_id": SEVERANCE},
        "/media-servers/watched": lambda r: {"watched_at": "2026-12-01T20:00:00Z", "episodes": {
            "1:9": "2026-11-01T20:00:00Z", "2:3": "2026-12-01T20:00:00Z"}}
            if r.url.params["tmdb_id"] == str(SEVERANCE) else {"watched_at": None, "episodes": {}},
        "/media-servers/recently-watched": lambda r: [
            {"name": "Severance", "tmdb_id": SEVERANCE, "when": "2026-12-01T20:00:00Z"}],
        "/titles": lambda r: {"items": [{"id": "t1", "tmdb_id": SEVERANCE}], "next_cursor": None},
        "/plugins/kinds": lambda r: [{"id": "comics", "name": "Comic", "plural": "Comics",
                                      "qualities": ["CBZ"]}],
        "/plugins/kinds/comics/search": lambda r: [
            {"ref": "cv:1", "name": "Saga", "year": 2012, "byline": "Brian K. Vaughan",
             "overview": "Space opera.", "title_id": None}],
    })  # fmt: skip
    w = await _ask(fb, "watched", title_id="t1")
    assert w == {"name": "Severance", "watched": True, "last_watched": "2026-12-01T20:00:00Z",
                 "episodes_watched": 2, "latest_episode_watched": "S2E3",
                 "by": "anyone on the server"}  # fmt: skip
    r = await _ask(fb, "recently_watched", kind="series")
    assert r["watched"][0]["in_library"] == "t1"
    k = await _ask(fb, "other_kinds")
    assert k == {"kinds": [{"kind_id": "comics", "name": "Comics", "qualities": ["CBZ"]}]}
    s = await _ask(fb, "search_other", kind_id="comics", query="saga")
    assert s["found"][0] == {"ref": "cv:1", "name": "Saga", "year": 2012,
                             "by": "Brian K. Vaughan", "overview": "Space opera."}  # fmt: skip


async def test_an_artists_albums(server: Running, c: httpx.AsyncClient) -> None:
    from tests.test_musicbrainz import ARTIST, fake_mb
    from tests.torrents import until

    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    async with _assistant(server, await _key(c, ["*"])) as a:
        _, added = await _call(a, "add_artist", mbid=ARTIST, albums="none", search_now=False)
        tid = added["added"]["id"]

        async def catalogue() -> bool:
            return len((await c.get(f"/titles/{tid}/albums")).json()) == 91

        await until(catalogue)
        err, out = await _call(a, "albums", title_id=tid)
        assert not err and out["count"] == 91, out
        dummy = next(x for x in out["albums"] if x["name"] == "Dummy")
        assert dummy["status"] == "Not monitored" and dummy["year"] == 1994
        err, out = await _call(a, "albums", title_id=tid, only="wanted")
        assert out == {"albums": "none", "count": 0}
        # get one: by its name, any case
        err, got = await _call(a, "get_album", title_id=tid, album="dummy", search_now=False)
        assert not err and got == {"album": "Dummy", "getting_it": True}
        err, out = await _call(a, "albums", title_id=tid, only="missing")
        assert [x["name"] for x in out["albums"]] == ["Dummy"]
        err, one = await _call(a, "albums", title_id=tid, album="Dummy")
        assert not err and one["name"] == "Dummy" and one["status"] == "Looking for it"
        err, said = await _call(a, "get_album", title_id=tid, album="Nothing Like It")
        assert err and "No album 'Nothing Like It'" in said and "Dummy" in said
        err, got = await _call(a, "get_album", title_id=tid, album="Dummy", get=False)
        assert not err and got["getting_it"] is False
        # Activity: the artist's add among it, by title and by days
        err, act = await _call(a, "activity", days=1, title_id=tid)
        assert not err and act["activity"], act
        err, act = await _call(a, "activity", limit=2)
        assert not err and len(act["activity"]) == 2


async def test_an_albums_songs_in_words() -> None:
    fb = _fake({
        "/titles/t1/albums": lambda r: [
            {"id": "a1", "name": "OK Computer", "kind": "album", "secondary_types": [],
             "release_date": "1997-05-21", "songs": ["Airbag", "Paranoid Android"],
             "wanted": {"id": "w1", "state": "missing", "monitored": True},
             "tracks": [{"number": 1, "disc": 1, "name": "Airbag", "here": True},
                        {"number": 2, "disc": 1, "name": "Paranoid Android", "here": False},
                        {"number": 3, "disc": 1, "name": "Subterranean Homesick Alien",
                         "here": False}]},
            {"id": "a2", "name": "Live at the Astoria", "kind": "album",
             "secondary_types": ["live"], "release_date": "1995-05-27",
             "wanted": {"id": "w2", "state": "acquired", "monitored": True}, "tracks": []},
        ],
    })  # fmt: skip
    out = await _ask(fb, "albums", title_id="t1")
    assert out["albums"] == [
        {"album_id": "a1", "name": "OK Computer", "type": "album", "year": 1997,
         "status": "Looking for it", "songs_here": "1 of 3",
         "only_these_songs": ["Airbag", "Paranoid Android"]},
        {"album_id": "a2", "name": "Live at the Astoria", "type": "album live", "year": 1995,
         "status": "Have it"},
    ]  # fmt: skip
    here = await _ask(fb, "albums", title_id="t1", only="here")
    assert [x["name"] for x in here["albums"]] == ["OK Computer", "Live at the Astoria"]
    one = await _ask(fb, "albums", title_id="t1", album="ok comp")
    assert one["songs"] == [
        {"number": 1, "name": "Airbag", "here": True},
        {"number": 2, "name": "Paranoid Android", "here": False},
        {"number": 3, "name": "Subterranean Homesick Alien", "here": False},
    ]


async def test_stuck_downloads_in_words() -> None:
    fb = _fake({
        "/downloads": lambda r: [
            {"id": "d1", "name": "Dune.2021", "status": "downloading", "progress": 0.4,
             "stalls": 2, "live": {"seeds": 0, "peers": 0, "download_rate": 0}},
            {"id": "d2", "name": "Arrival.2016", "status": "downloading", "progress": 0.9,
             "stalls": 0, "live": {"seeds": 12, "seeds_total": 80, "peers": 3,
                                   "download_rate": 2 * 10**6, "eta_seconds": 120}},
            {"id": "d3", "name": "Heat.1995", "status": "queued", "progress": 0,
             "waiting": "Not enough room on its drive"},
        ],
    })  # fmt: skip
    out = (await _ask(fb, "downloads"))["downloads"]
    assert out[0]["looks_stuck"].startswith("No one to download from right now (stalled 2 times")
    assert (out[0]["seeders"], out[0]["peers"], out[0]["stalled_times"]) == (0, 0, 2)
    assert "looks_stuck" not in out[1] and out[1]["seeders_in_swarm"] == 80
    assert out[1]["speed"] == "2.0 MB/s" and out[1]["minutes_left"] == 2
    assert out[2]["looks_stuck"] == "Waiting: Not enough room on its drive"


async def test_people_across_the_library_in_words() -> None:
    def credits(name: str) -> Any:
        return lambda r: {"cast": [
            {"name": "Amy Adams", "tmdb_id": 9273, "character": "x"},
            {"name": "Denis Villeneuve", "tmdb_id": 137427, "job": "director"},
            *([{"name": "Timothée Chalamet", "tmdb_id": 1190668, "character": "Paul"}]
              if name == "dune" else []),
        ]}  # fmt: skip

    fb = _fake({
        "/titles": lambda r: {"items": [
            {"id": "t1", "kind": "movie", "name": "Dune", "year": 2021, "tmdb_id": 438631,
             "added_at": "2026-12-02"},
            {"id": "t2", "kind": "movie", "name": "Arrival", "year": 2016, "tmdb_id": 329865,
             "added_at": "2026-12-01"},
        ], "next_cursor": None} if r.url.params.get("filter[kind]") == "movie" else
            {"items": [], "next_cursor": None},
        "/discovery/movies/438631": credits("dune"),
        "/discovery/movies/329865": credits("arrival"),
        "/trending/explore/person/9273": lambda r: {"rows": [
            {"key": "person_library", "items": [{"tmdb_id": 329865, "title_id": "t2"}]},
            {"key": "person_acting", "items": [
                {"tmdb_id": 329865, "kind": "movie", "name": "Arrival", "title_id": "t2"},
                {"tmdb_id": 59436, "kind": "movie", "name": "Enchanted", "year": 2007,
                 "part": "Giselle"}]},
        ]},
    })  # fmt: skip
    out = await _ask(fb, "people_in_library", missing_for_top=1)
    assert out["read"] == "2 of 2 titles"
    first = out["people"][0]
    assert (first["name"], first["in"]) == ("Amy Adams", 2)
    assert first["missing"] == [{"tmdb_id": 59436, "kind": "movie", "name": "Enchanted",
                                 "year": 2007, "part": "Giselle"}]  # fmt: skip
    assert [p["name"] for p in out["people"]] == ["Amy Adams", "Timothée Chalamet"]
    directors = await _ask(fb, "people_in_library", job="directing")
    assert directors["people"] == [{"name": "Denis Villeneuve", "person_id": 137427, "in": 2,
                                    "titles": ["Dune (2021)", "Arrival (2016)"]}]  # fmt: skip


async def test_listening_and_artists_links_in_words() -> None:
    fb = _fake({
        "/media-servers/recently-watched": lambda r: [
            {"name": "Portishead", "when": "2026-12-30T20:00:00Z"},
            {"name": "Massive Attack", "when": "2026-12-29T20:00:00Z"}]
            if r.url.params.get("kind") == "music" else [],
        "/titles": lambda r: {"items": [{"id": "m1", "name": "Portishead"}], "next_cursor": None},
        "/music/members": lambda r: {"kind": "members", "people": [
            {"name": "Beth Gibbons", "mbid": "b1", "begin_year": 1991, "current": True},
            {"name": "Dave McDonald", "mbid": "d1", "begin_year": 1991, "end_year": 1994,
             "current": False}]},
        "/trending/explore/artist/p1/worked-with": lambda r: {"people": [
            {"name": "Rustin Man", "mbid": "r1", "releases": 2}]},
        "/trending/explore/artist/p1/person": lambda r: {"tmdb_id": None},
    })  # fmt: skip
    heard = await _ask(fb, "listened_lately")
    assert heard["artists"] == [
        {"name": "Portishead", "when": "2026-12-30T20:00:00Z", "in_library": "m1"},
        {"name": "Massive Attack", "when": "2026-12-29T20:00:00Z"},
    ]
    links = await _ask(fb, "artist_connections", mbid="p1")
    assert links["members"] == [
        {"name": "Beth Gibbons", "mbid": "b1", "from": 1991, "still_in_it": True},
        {"name": "Dave McDonald", "mbid": "d1", "from": 1991, "until": 1994,
         "still_in_it": False},
    ]  # fmt: skip
    assert links["worked_with"] == [{"name": "Rustin Man", "mbid": "r1", "releases_together": 2}]
    assert "on_screen_too" not in links


async def test_people_across_a_real_library(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE, search_now=False)
        err, out = await _call(a, "people_in_library", missing_for_top=1)
        assert not err and out["read"] == "1 of 1 titles", out
        err, out = await _call(a, "downloads", include_finished=True)
        assert not err, out
