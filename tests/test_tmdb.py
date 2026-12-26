"""TMDB provider against a fake TMDB."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import SecretStr

from fetchbox.core.providers import registry
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.tmdb import TmdbProvider, TmdbSettings
from tests.fake_tmdb import V3_KEY, FakeTmdb


def provider(fake: FakeTmdb, key: str = V3_KEY) -> TmdbProvider:
    return TmdbProvider(TmdbSettings(api_key=SecretStr(key)), transport=fake.transport)


async def test_search_and_movie_detail() -> None:
    fake = FakeTmdb()
    p = provider(fake)
    hits = await p.search("dune", "movie", 2021)
    assert [(h.tmdb_id, h.name, h.year) for h in hits] == [(438631, "Dune", 2021)]
    assert hits[0].released == date(2021, 9, 15)  # the full date too, for Add's lists
    assert hits[0].poster_url and hits[0].poster_url.startswith("https://image.tmdb.org/")
    m = await p.get_movie("438631")
    assert m.imdb_id == "tt1160419" and m.runtime == 155 and m.original_language == "en"
    assert m.release_date == date(2021, 9, 15) and m.genres == ["Science Fiction"]
    # alternate titles: deduplicated, the primary name left out
    assert m.alt_titles == ["Dune: Part One", "Dune : Première partie"]
    sent = fake.requests[-1].url.params
    assert sent["api_key"] == V3_KEY and sent["language"] == "en-US"
    # backdrops come in the same request: ones without text first, then by rating, at most 16
    assert "images" in sent["append_to_response"].split(",")
    assert sent["include_image_language"] == "null,en"
    big = "https://image.tmdb.org/t/p/w1280"
    assert m.backdrop_urls[:3] == [f"{big}/worm.jpg", f"{big}/sand.jpg", f"{big}/more0.jpg"]
    assert len(m.backdrop_urls) == 16 and f"{big}/titled.jpg" not in m.backdrop_urls
    assert (await p.get_movie("194")).backdrop_urls == []  # a title without images
    await p.aclose()


async def test_images_in_the_chosen_language_too() -> None:
    fake = FakeTmdb()
    p = TmdbProvider(TmdbSettings(api_key=SecretStr(V3_KEY), language="fr-FR"),
                     transport=fake.transport)  # fmt: skip
    await p.get_movie("438631")
    assert fake.requests[-1].url.params["include_image_language"] == "null,en,fr"
    await p.aclose()


async def test_v4_token_is_sent_as_bearer() -> None:
    token = "eyJhbGciOiJIUzI1NiJ9.fake.token"
    fake = FakeTmdb(key=token)
    p = provider(fake, token)
    assert (await p.test()).ok
    req = fake.requests[-1]
    assert req.headers["authorization"] == f"Bearer {token}"
    assert "api_key" not in req.url.params


async def test_errors() -> None:
    fake = FakeTmdb()
    bad = provider(fake, "wrong")
    with pytest.raises(MetadataError) as exc:
        await bad.get_movie("438631")
    assert exc.value.kind == "auth"
    res = await bad.test()
    assert not res.ok and "rejected" in res.message

    p = provider(fake)
    with pytest.raises(MetadataError) as exc:
        await p.get_movie("1")
    assert exc.value.kind == "not_found"

    fake.fail_next = [429]  # retried once after Retry-After
    assert (await p.get_movie("438631")).name == "Dune"
    fake.fail_next = [429, 429]
    with pytest.raises(MetadataError) as exc:
        await p.get_movie("438631")
    assert exc.value.kind == "rate_limited"
    fake.fail_next = [500]
    with pytest.raises(MetadataError) as exc:
        await p.get_movie("438631")
    assert exc.value.kind == "unavailable"


async def test_series_with_seasons() -> None:
    p = provider(FakeTmdb())
    [hit] = [h for h in await p.search("severance", "series") if h.tmdb_id == 95396]
    assert hit.released == date(2022, 2, 17)  # a show's: its first episode
    s = await p.get_series("95396")
    assert s.tvdb_id == 371980 and s.year == 2022 and not s.ended
    assert [(x.number, x.episode_count) for x in s.seasons] == [(1, 9), (2, 10)]
    assert s.seasons[0].episodes[0].name == "Ep 1"
    assert s.seasons[0].episodes[0].still_url == "https://image.tmdb.org/t/p/w300/s1e1.jpg"
    assert s.seasons[0].episodes[1].still_url is None  # an episode without a still
    assert s.backdrop_urls == []
    assert s.alt_titles == []  # only the primary name, which is excluded


async def test_find_by_external_id() -> None:
    p = provider(FakeTmdb())
    hit = await p.find_by_external_id("imdb", "tt1160419")
    assert hit is not None and hit.kind == "movie" and hit.tmdb_id == 438631
    assert await p.find_by_external_id("imdb", "tt0000001") is None
    with pytest.raises(MetadataError):
        await p.find_by_external_id("imdb", "../movie/1")  # never reaches the URL


def test_registered() -> None:
    assert registry.get("metadata", "tmdb") is TmdbProvider
    schema = registry.settings_schema("metadata", "tmdb")
    assert schema["properties"]["api_key"]["format"] == "password"


def test_title_page_extras_from_tmdb() -> None:
    from fetchbox.providers.metadata.tmdb import _extras, _movie_certification, _tv_certification

    r = {
        "tagline": " Believe the unbelievable. ",
        "vote_average": 8.234,
        "credits": {"cast": [
            {"name": "Keanu Reeves", "character": "Neo", "profile_path": "/k.jpg"},
            {"name": "Nobody", "character": "", "profile_path": None}, {"character": "no name"},
        ]},
        "videos": {"results": [
            {"site": "Vimeo", "type": "Trailer", "key": "v"},
            {"site": "YouTube", "type": "Teaser", "key": "teaser"},
            {"site": "YouTube", "type": "Trailer", "key": "trailer"},
        ]},
    }  # fmt: skip
    out = _extras(r, "R")
    assert out["tagline"] == "Believe the unbelievable." and out["rating"] == 8.2
    assert out["certification"] == "R"
    assert (
        out["trailer_url"] == "https://www.youtube.com/watch?v=trailer"
    )  # a trailer over a teaser
    assert [c["name"] for c in out["cast"]] == ["Keanu Reeves", "Nobody"]
    assert (
        out["cast"][0]["photo_url"].endswith("/w185/k.jpg") and out["cast"][1]["photo_url"] is None
    )
    assert out["cast"][1]["character"] is None
    # nothing given: nothing shown
    assert _extras({}, None) == {"tagline": None, "rating": None, "votes": None,
                                 "certification": None, "cast": [],
                                 "trailer_url": None, "trailers": []}  # fmt: skip
    # too few votes: no rating shown (a handful of 10s says little)
    assert _extras({"vote_average": 10, "vote_count": 3}, None)["rating"] is None
    # the US certification first, else any
    rd = {"results": [{"iso_3166_1": "GB", "release_dates": [{"certification": "15"}]},
                      {"iso_3166_1": "US", "release_dates": [{"certification": ""},
                                                             {"certification": "R"}]}]}  # fmt: skip
    assert _movie_certification(rd) == "R"
    assert _movie_certification({"results": rd["results"][:1]}) == "15"
    assert _movie_certification(None) is None
    cr = {
        "results": [{"iso_3166_1": "DE", "rating": "16"}, {"iso_3166_1": "US", "rating": "TV-MA"}]
    }
    assert _tv_certification(cr) == "TV-MA" and _tv_certification({}) is None


async def test_cast_links_to_imdb() -> None:
    fake = FakeTmdb()
    fake.movies[438631] = {**fake.movies[438631], "credits": {"cast": [
        {"id": 1, "name": "Timothée Chalamet", "character": "Paul"},
        {"id": 2, "name": "Rebecca Ferguson", "character": "Jessica"},
        {"id": 3, "name": "Nobody Known"},  # TMDB has no IMDb id for them
        {"name": "No Id"},
    ]}}  # fmt: skip
    fake.people = {1: "nm3154303", 2: "nm0272581", 3: None}
    p = provider(fake)
    m = await p.get_movie("438631")
    assert [(c.name, c.tmdb_id, c.imdb_id) for c in m.cast] == [
        ("Timothée Chalamet", 1, "nm3154303"), ("Rebecca Ferguson", 2, "nm0272581"),
        ("Nobody Known", 3, None), ("No Id", None, None)]  # fmt: skip
    # a person lookup that fails leaves just that person without one
    fake.people = {1: "nm3154303"}
    fake.fail_next = []
    m = await p.get_movie("438631")
    assert [c.imdb_id for c in m.cast] == ["nm3154303", None, None, None]
    await p.aclose()


def _yt(key: str, kind: str = "Trailer", *, official: bool = True, when: str = "2024-01-01",
        name: str | None = None, lang: str = "en") -> dict[str, object]:  # fmt: skip
    return {"site": "YouTube", "type": kind, "key": key, "official": official,
            "published_at": f"{when}T12:00:00.000Z", "name": name or key,
            "iso_639_1": lang}  # fmt: skip


def test_every_trailer_then_the_teasers_then_the_rest() -> None:
    """All of a title's trailers, official ones first, newest first; then its teasers the
    same way; then its other videos (featurettes, behind the scenes, clips, bloopers…), a
    kind at a time, the same way; YouTube only; each once; at most 30."""
    from fetchbox.providers.metadata.tmdb import MAX_VIDEOS, _videos

    rows = [
        _yt("teaser-old", "Teaser", when="2023-01-01"),
        _yt("bts", "Behind the Scenes", when="2025-01-01"),
        _yt("fan", official=False, when="2025-06-01"),
        _yt("first", when="2024-01-01", name="  Official Trailer  "),
        {"site": "Vimeo", "type": "Trailer", "key": "vimeo"},
        _yt("clip", "Clip"),
        _yt("odd", "Something New"),
        _yt("feat", "Featurette"),
        _yt("bloop", "Bloopers"),
        _yt("final", when="2024-06-01", name="Final Trailer"),
        _yt("teaser-new", "Teaser", when="2023-06-01"),
        _yt("first", when="2024-01-01"),  # listed twice
        {"site": "YouTube", "type": "Trailer"},  # no video
    ]
    got = _videos({"results": rows})
    assert [v.url.rsplit("=", 1)[1] for v in got] == [
        "final", "first", "fan", "teaser-new", "teaser-old",
        "feat", "bts", "clip", "bloop", "odd"]  # fmt: skip
    assert got[0].name == "Final Trailer" and got[1].name == "Official Trailer"
    assert got[0].type == "Trailer" and got[3].type == "Teaser" and not got[2].official
    assert got[6].type == "Behind the Scenes"
    assert got[0].url == "https://www.youtube.com/watch?v=final"
    many = [_yt(f"t{i:02}", when=f"2024-01-{i + 1:02}") for i in range(14)]
    many += [_yt(f"c{i:02}", "Clip", when=f"2024-02-{i + 1:02}") for i in range(30)]
    capped = _videos({"results": many})
    assert len(capped) == MAX_VIDEOS == 30
    assert sum(v.type == "Trailer" for v in capped) == 14  # the trailers are never left out
    assert _videos(None) == [] and _videos({"results": "junk"}) == []


def test_the_trailer_is_the_first_of_them() -> None:
    from fetchbox.providers.metadata.tmdb import _extras

    out = _extras({"videos": {"results": [_yt("tease", "Teaser"), _yt("main")]}}, None)
    yt = "https://www.youtube.com/watch?v="
    assert [v.url for v in out["trailers"]] == [f"{yt}main", f"{yt}tease"]
    assert out["trailer_url"] == "https://www.youtube.com/watch?v=main"
    teasers_only = _extras({"videos": {"results": [_yt("tease", "Teaser")]}}, None)
    assert teasers_only["trailer_url"] == "https://www.youtube.com/watch?v=tease"


async def test_each_seasons_trailers() -> None:
    """Each season's own trailers, from its own request (no extra ones); the show's own
    without the ones a season has (each in one place)."""
    fake = FakeTmdb()
    fake.tv_videos[95396] = [_yt("show", when="2022-01-01"), _yt("s2", when="2024-12-01")]
    fake.season_videos[(95396, 1)] = [_yt("s1-bts", "Behind the Scenes"),
                                      _yt("s1-teaser", "Teaser"), _yt("s1")]  # fmt: skip
    fake.season_videos[(95396, 2)] = [_yt("s2", when="2024-12-01")]
    p = provider(fake)
    s = await p.get_series("95396")
    key = lambda vs: [v.url.rsplit("=", 1)[1] for v in vs]  # noqa: E731
    assert key(s.seasons[0].trailers) == ["s1", "s1-teaser", "s1-bts"]
    assert key(s.seasons[1].trailers) == ["s2"]
    assert key(s.trailers) == ["show"]  # Season 2's is under Season 2 only
    assert s.trailer_url == "https://www.youtube.com/watch?v=show"
    seasons = [r for r in fake.requests if "/season/" in r.url.path]
    assert len(seasons) == 2  # the same requests as ever, the videos come with them
    assert all("videos" in r.url.params["append_to_response"] for r in seasons)
    await p.aclose()


async def test_a_show_with_only_season_trailers_gets_the_newest_seasons() -> None:
    fake = FakeTmdb()
    fake.seasons[(95396, 0)] = [{"episode_number": 1, "name": "Special"}]
    fake.tv_videos[95396] = [_yt("s1")]  # listed under the show and Season 1
    fake.season_videos[(95396, 0)] = [_yt("special")]
    fake.season_videos[(95396, 1)] = [_yt("s1")]
    fake.season_videos[(95396, 2)] = [_yt("s2-teaser", "Teaser"), _yt("s2")]
    p = provider(fake)
    s = await p.get_series("95396")
    # the newest season's (never the specials'), for the show's own Trailer button
    assert [v.url.rsplit("=", 1)[1] for v in s.trailers] == ["s2", "s2-teaser"]
    assert s.trailer_url == "https://www.youtube.com/watch?v=s2"
    # the show's other videos still play, after the newest season's trailers
    fake.tv_videos[95396] = [_yt("s1"), _yt("making-of", "Behind the Scenes")]
    s = await p.get_series("95396")
    assert [v.url.rsplit("=", 1)[1] for v in s.trailers] == ["s2", "s2-teaser", "making-of"]
    assert s.trailer_url == "https://www.youtube.com/watch?v=s2"
    fake.season_videos.clear()
    fake.tv_videos.clear()
    bare = await p.get_series("95396")
    assert bare.trailers == [] and bare.trailer_url is None
    assert all(x.trailers == [] for x in bare.seasons)
    await p.aclose()


def test_one_trailer_without_a_list_is_its_list() -> None:
    """A source with just one trailer (Wikidata's) still has the list the page plays."""
    from fetchbox.providers.metadata import MovieDetail

    m = MovieDetail(tmdb_id=1, name="x", trailer_url="https://www.youtube.com/watch?v=one")
    assert [(v.url, v.name) for v in m.trailers] == [("https://www.youtube.com/watch?v=one", None)]
    assert MovieDetail(tmdb_id=1, name="x").trailers == []


def test_the_cast_comes_first_then_who_made_it() -> None:
    """The first-billed cast, then a movie's directors or a show's creators, then the other
    main crew (writers, composer, cinematographer, editor), labelled; one who also acts is
    listed once, in the cast, with their job; producers and the like aren't listed."""
    from fetchbox.providers.metadata.tmdb import MAX_CREW, PER_JOB, _extras

    movie = {"credits": {
        "crew": [{"id": 9, "name": "Clint Eastwood", "job": "Director"},
                 {"id": 9, "name": "Clint Eastwood", "job": "Director"},  # (twice: once)
                 {"id": 8, "name": "A Producer", "job": "Producer"},
                 {"id": 6, "name": "Lennie Niehaus", "job": "Original Music Composer"},
                 {"id": 5, "name": "David Peoples", "job": "Screenplay"},
                 {"id": 7, "name": "Co Director", "job": "Director", "profile_path": "/c.jpg"},
                 {"id": 7, "name": "Co Director", "job": "Writer"}],  # (one job: the first)
        "cast": [{"id": 1, "name": "Gene Hackman", "character": "Little Bill"},
                 {"id": 9, "name": "Clint Eastwood", "character": "William Munny"}],
    }}  # fmt: skip
    cast = _extras(movie, None)["cast"]
    assert [(c["name"], c.get("job"), c.get("character")) for c in cast] == [
        ("Gene Hackman", None, "Little Bill"), ("Clint Eastwood", "director", "William Munny"),
        ("Co Director", "director", None), ("David Peoples", "writer", None),
        ("Lennie Niehaus", "composer", None)]  # fmt: skip
    assert cast[2]["photo_url"].endswith("/w185/c.jpg") and cast[1]["tmdb_id"] == 9
    show = {"created_by": [{"id": 5, "name": "Dan Erickson"}, {"name": "No Id"}],
            "credits": {"cast": [{"id": 2, "name": "Adam Scott",
                                  "character": "Mark"}]}}  # fmt: skip
    assert [(c["name"], c.get("job")) for c in _extras(show, None)["cast"]] == [
        ("Adam Scott", None), ("Dan Erickson", "creator"), ("No Id", "creator")]  # fmt: skip
    many = {"credits": {"crew": [{"id": n, "name": f"D{n}", "job": "Director"}
                                 for n in range(10)]
                        + [{"id": 100 + n, "name": f"E{n}", "job": "Editor"}
                           for n in range(10)]}}  # fmt: skip
    assert [c["job"] for c in _extras(many, None)["cast"]] == (
        ["director"] * MAX_CREW + ["editor"] * PER_JOB
    )


async def test_a_persons_movies_and_shows() -> None:
    """Someone's page from TMDB: who they are, and what they acted in, directed or created;
    playing themselves, talk, news and reality shows, and documentaries about them, left out."""
    fake = FakeTmdb()

    def movie(n: int, **kw: object) -> dict[str, object]:
        return {"media_type": "movie", "id": n, "title": f"M{n}", "release_date": "2020-05-01",
                "poster_path": f"/{n}.jpg", "genre_ids": [18], "popularity": n, **kw}  # fmt: skip

    def tv(n: int, **kw: object) -> dict[str, object]:
        return {"media_type": "tv", "id": n, "name": f"S{n}", "first_air_date": "2019-01-01",
                "poster_path": f"/s{n}.jpg", "genre_ids": [18], **kw}  # fmt: skip

    fake.person_pages[7] = {
        "name": "Somebody", "profile_path": "/p.jpg", "biography": " Born somewhere. ",
        "birthday": "1970-01-02", "deathday": None, "place_of_birth": "Paris",
        "known_for_department": "Acting",
        "external_ids": {"imdb_id": "nm0000007", "wikidata_id": "Q76364"},
        "combined_credits": {
            "cast": [
                movie(1, character="Hero"), movie(1, character="Villain"),  # two parts: one
                movie(2, character="Himself"), movie(3, character="Self - Host"),
                movie(4, genre_ids=[99]),  # a documentary about them
                movie(5, genre_ids=[99], character="Narrator"),  # one they're in: kept
                tv(10, character="Mark", episode_count=40),
                tv(11, character="Guest", genre_ids=[10767]),  # a talk show
                tv(12, character="Contestant", genre_ids=[10764]),
                {"media_type": "person", "id": 3}, {"media_type": "movie", "title": "no id"},
            ],
            "crew": [
                movie(20, job="Director"), movie(20, job="Director"), movie(21, job="Producer"),
                tv(30, job="Creator"), movie(31, job="Creator"),  # (a movie: not "created")
                tv(32, job="Director"),
                movie(40, job="Original Music Composer"), movie(41, job="Screenplay"),
                movie(41, job="Writer"),  # (two writing jobs on one: once)
                tv(42, job="Teleplay"), movie(43, job="Director of Photography"),
                movie(44, job="Editor"), movie(45, job="Music Supervisor"),  # (not listed)
            ],
        },
    }  # fmt: skip
    p = provider(fake)
    d = await p.person(7)
    assert (d.tmdb_id, d.name, d.biography, d.birthday, d.place_of_birth, d.imdb_id) == (
        7, "Somebody", "Born somewhere.", date(1970, 1, 2), "Paris", "nm0000007")  # fmt: skip
    assert d.photo_url and d.photo_url.endswith("/p.jpg") and d.deathday is None
    got = {(c.role, c.summary.kind, c.summary.tmdb_id): c for c in d.credits}
    assert set(got) == {
        ("acting", "movie", 1), ("acting", "movie", 5), ("acting", "series", 10),
        ("directing", "movie", 20), ("directing", "series", 32), ("creator", "series", 30),
        ("music", "movie", 40), ("writing", "movie", 41), ("writing", "series", 42),
        ("cinematography", "movie", 43), ("editing", "movie", 44),
    }  # fmt: skip
    assert d.wikidata_id == "Q76364"
    assert got[("acting", "movie", 1)].character == "Hero / Villain"
    assert got[("acting", "series", 10)].episodes == 40
    assert got[("acting", "series", 10)].summary.name == "S10"
    assert got[("acting", "movie", 1)].summary.name == "M1"
    # someone with nothing listed: just who they are
    fake.person_pages[8] = {"name": "Bare"}
    bare = await p.person(8)
    assert bare.tmdb_id == 8 and bare.credits == [] and bare.photo_url is None
    assert bare.imdb_id is None and bare.birthday is None and bare.wikidata_id is None
    fake.person_pages[10] = {"name": "Odd", "external_ids": {"wikidata_id": "not an item"}}
    assert (await p.person(10)).wikidata_id is None
    # their Wikidata item: the one person TMDB has for it (none, or two: None)
    fake.by_wikidata["Q76364"] = [{"id": 947, "name": "Hans Zimmer"}]
    fake.by_wikidata["Q2"] = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]
    assert await p.person_by_wikidata("Q76364") == (947, "Hans Zimmer")
    assert await p.person_by_wikidata("Q2") is None
    assert await p.person_by_wikidata("Q3") is None
    assert await p.person_by_wikidata("nope") is None
    # no one by that id (no name): not found
    with pytest.raises(MetadataError) as no:
        await p.person(9)
    assert no.value.kind == "not_found"
    await p.aclose()
