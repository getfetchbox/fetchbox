"""Search by subject: "food" finds Chef and The Menu beside the names that match. TMDB's
subject keywords that are the words (or hold them as a whole word) give the titles tagged
with them, most popular first, each saying if it's in the library; words that aren't a
subject give none. Music: albums tagged with the words on MusicBrainz."""

from __future__ import annotations

import httpx

from fetchbox.modules.discovery.service import pick_subjects
from tests.conftest import Running
from tests.pipeline import Fakes

CHEF = {"id": 212778, "title": "Chef", "release_date": "2014-05-08", "overview": "A chef...",
        "poster_path": "/chef.jpg", "vote_average": 6.9, "vote_count": 5000}  # fmt: skip
MENU = {"id": 593643, "title": "The Menu", "release_date": "2022-11-17", "overview": "A couple",
        "poster_path": "/menu.jpg", "vote_average": 7.2, "vote_count": 6000}  # fmt: skip
BEAR = {"id": 136315, "name": "The Bear", "first_air_date": "2022-06-23", "overview": "A chef",
        "poster_path": "/bear.jpg", "vote_average": 8.2, "vote_count": 900}  # fmt: skip


def test_which_keywords_are_the_subject() -> None:
    found = [(1, "food poisoning at a wedding party"), (2, "fast food"), (3, "food"),
             (4, "seafood"), (5, "food truck"), (6, "foodie")]  # fmt: skip
    # the words themselves first, then those holding them as a whole word, shortest first
    assert pick_subjects("food", found) == [(3, "food"), (2, "fast food"), (5, "food truck")]
    assert pick_subjects("heists", [(9, "heist")]) == [(9, "heist")]
    assert pick_subjects("the dark knight", [(7, "darkness")]) == []


def _subjects(fakes: Fakes) -> None:
    fakes.tmdb.keywords = [{"id": 1, "name": "food"}, {"id": 2, "name": "food truck"},
                           {"id": 3, "name": "seafood"}]  # fmt: skip
    fakes.tmdb.tagged = {1: [MENU, CHEF], 2: [CHEF], 3: [{"id": 9, "title": "Jaws"}]}


async def test_movies_about_a_subject(c: httpx.AsyncClient, fakes: Fakes) -> None:
    _subjects(fakes)
    fakes.tmdb.movies[CHEF["id"]] = dict(CHEF, genres=[], credits={"cast": [], "crew": []})
    r = await c.post("/titles", json={"kind": "movie", "tmdb_id": CHEF["id"], "search": False})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    got = (await c.get("/discovery/about", params={"q": "Food", "kind": "movie"})).json()
    assert got["subjects"] == ["food", "food truck"]  # (not "seafood": not the word)
    assert [(i["name"], i["in_library"]) for i in got["items"]] == [
        ("The Menu", None), ("Chef", tid)]  # fmt: skip
    # words that aren't a subject: none, and nothing said against the search
    none = (await c.get("/discovery/about", params={"q": "dune", "kind": "movie"})).json()
    assert none == {"subjects": [], "items": []}


async def test_shows_about_a_subject(c: httpx.AsyncClient, fakes: Fakes) -> None:
    fakes.tmdb.keywords = [{"id": 1, "name": "chef"}]
    fakes.tmdb.tagged = {1: [BEAR]}
    got = (await c.get("/discovery/about", params={"q": "chef", "kind": "series"})).json()
    assert [i["name"] for i in got["items"]] == ["The Bear"] and got["subjects"] == ["chef"]


def _tagged_mb(seen: list[str]) -> httpx.MockTransport:
    def handle(req: httpx.Request) -> httpx.Response:
        q = req.url.params.get("query", "")
        seen.append(q)
        groups = [{
            "id": "rg-xmas", "title": "Christmas", "primary-type": "Album",
            "first-release-date": "1994-11-01",
            "artist-credit": [{"name": "Mariah Carey",
                               "artist": {"id": "mbid-mariah", "name": "Mariah Carey"}}],
        }] if 'tag:"christmas"' in q else []  # fmt: skip
        return httpx.Response(200, json={"release-groups": groups})

    return httpx.MockTransport(handle)


async def test_albums_about_a_subject(c: httpx.AsyncClient, server: Running) -> None:
    seen: list[str] = []
    music = server.app.state.music
    music.transport, music.interval = _tagged_mb(seen), 0
    got = (await c.get("/music/subject", params={"q": "Christmas"})).json()
    assert got["subjects"] == ["Christmas"]
    [a] = got["albums"]
    assert (a["title"], a["artist"], a["year"], a["kind"]) == ("Christmas", "Mariah Carey",
                                                                1994, "album")  # fmt: skip
    assert a["cover"].endswith("/release-group/rg-xmas/front-250")
    assert seen[-1] == 'tag:"christmas" AND primarytype:album'
    nothing = (await c.get("/music/subject", params={"q": "zzz"})).json()
    assert nothing == {"subjects": [], "albums": []}


async def test_an_assistant_searches_by_subject(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    """ "Movies about food" from Fetchbox, not from names the assistant guesses."""
    from tests.test_mcp import _key
    from tests.test_mcp_general import _assistant, _call

    _subjects(fakes)
    async with _assistant(server, await _key(c, ["*"])) as a:
        err, got = await _call(a, "search_by_subject", subject="food", kind="movie")
        assert not err, got
        assert got["movies"]["subjects"] == ["food", "food truck"]
        assert [t["name"] for t in got["movies"]["titles"]] == ["The Menu", "Chef"]
        err, none = await _call(a, "search_by_subject", subject="dune", kind="movie")
        assert "nothing Fetchbox knows" in str(none)
