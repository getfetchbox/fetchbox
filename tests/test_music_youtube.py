"""Music on YouTube: the video a music card plays as it's previewed, and the YouTube link on
an artist's or album's dialog and page. Wikidata's, found by id only; one gone since passed
over; looked up once and kept; anyone signed in."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from fetchbox.modules.media.youtube import (
    GONE,
    NOTHING_KEEP,
    PLAYS,
    YOUTUBE_ONLY,
    Music,
    MusicVideos,
    video_state,
)
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.musicbrainz import ArtistLinks, MusicBrainzError, youtube_channel
from tests.conftest import Running
from tests.test_requests import requester

BEASTIES = "9beb62b2-88db-4cea-801e-162cd344ee53"
OK_COMPUTER = "b1392450-e666-3926-a536-22c65f834433"
V1, V2, V3 = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
CHANNEL = "UCX62fwFYJNo5U-Flu2V-kGQ"


class Wikidata:
    """Answers each query with the rows given for it (by what it asks), and keeps them."""

    def __init__(self, videos: list[str] | None = None, ids: list[str] | None = None) -> None:
        self.videos, self.ids = videos or [], ids or []
        self.asked: list[str] = []
        self.fail: Exception | None = None
        self.slow = 0.0

    async def __call__(self, query: str) -> list[dict[str, Any]]:
        self.asked.append(query)
        await asyncio.sleep(self.slow)
        if self.fail:
            raise self.fail
        if "?video" in query:
            return [{"video": v, "n": str(10 - i)} for i, v in enumerate(self.videos)]
        return [{"id": i} for i in self.ids]


class Links:
    """The music service's MusicBrainz links (an artist's YouTube channel there)."""

    def __init__(self, youtube: str | None = None, error: Exception | None = None) -> None:
        self.youtube, self.error = youtube, error
        self.asked = 0

    async def links(self, mbid: str) -> ArtistLinks:
        self.asked += 1
        if self.error:
            raise self.error
        return ArtistLinks(youtube=self.youtube)


def states(known: dict[str, str]) -> Any:
    async def state(video: str) -> str:
        return known.get(video, GONE)

    return state


def videos(
    tmp: Path, wd: Wikidata, known: dict[str, str] | None = None, links: Any = None
) -> MusicVideos:
    return MusicVideos(tmp, links or Links(), sparql=wd, state=states(known or {}))  # type: ignore[arg-type]


def test_found_by_id_only() -> None:
    """The artist by their MusicBrainz or Deezer id; an album by its own ids, else its name
    among that artist's own albums (never an album of that name by anyone)."""
    q = Music(artist="Beastie Boys", artist_mbid=BEASTIES).video_query() or ""
    assert f'wdt:P434 "{BEASTIES}"' in q and "wdt:P175 ?of" in q and "wdt:P1651" in q
    q = Music(artist="Adele", deezer_artist=75798).video_query() or ""
    assert 'wdt:P2722 "75798"' in q and "P434" not in q
    q = Music(artist="Radiohead", album="OK Computer", album_mbid=OK_COMPUTER).video_query() or ""
    assert f'wdt:P436 "{OK_COMPUTER}"' in q and "wdt:P361 ?of" in q and "wdt:P658 ?song" in q
    q = Music(album="DAMN.", deezer_album=39949511).video_query() or ""
    assert 'wdt:P2723 "39949511"' in q and "rdfs:label" not in q  # (no artist: no name match)
    q = Music(artist="Adele", album="21", deezer_artist=75798).video_query() or ""
    assert 'wdt:P2722 "75798"' in q and 'LCASE(STR(?name)) = "21"' in q
    # a name can't break out of its string
    q = Music(album='x" } ?a ?b ?c { "', deezer_artist=1).video_query() or ""
    assert '"x\\" } ?a ?b ?c { \\""' in q
    # nothing to go by: nothing asked
    assert Music(artist="Someone").video_query() is None
    assert Music(artist="Someone", album="Something").page_query() is None


async def test_the_best_known_that_plays_here(tmp_path: Path) -> None:
    """Gone ones passed over; one that plays inside other sites before one that plays only
    on YouTube (offered there, as a trailer that can't play here); else none."""
    m = Music(artist="Beastie Boys", artist_mbid=BEASTIES)
    wd = Wikidata(videos=[V1, V2, V3])
    got = await videos(tmp_path / "a", wd, {V1: GONE, V2: YOUTUBE_ONLY, V3: PLAYS}).video(m)
    assert got.video == V3 and not got.later
    got = await videos(tmp_path / "b", wd, {V2: YOUTUBE_ONLY}).video(m)
    assert got.video == V2
    got = await videos(tmp_path / "c", wd, {}).video(m)
    assert got.video is None and not got.later
    assert got.search == "https://www.youtube.com/results?search_query=Beastie+Boys"


async def test_looked_up_once_and_kept(tmp_path: Path) -> None:
    m = Music(artist="Beastie Boys", artist_mbid=BEASTIES)
    wd = Wikidata(videos=[V1])
    v = videos(tmp_path, wd, {V1: PLAYS})
    assert (await v.video(m)).video == V1
    # a new start (the same folder): from the data folder, nothing asked
    again = videos(tmp_path, wd, {V1: PLAYS})
    assert (await again.video(m)).video == V1 and len(wd.asked) == 1
    # none there is kept too (a while: then asked again)
    none = Music(artist="Nobody", artist_mbid="00000000-0000-0000-0000-000000000001")
    wd2 = Wikidata()
    v2 = videos(tmp_path, wd2)
    assert (await v2.video(none)).video is None and (await v2.video(none)).video is None
    assert len(wd2.asked) == 1
    f = v2._file(none.key("video"))
    d = json.loads(f.read_text())
    f.write_text(json.dumps({**d, "at": d["at"] - NOTHING_KEEP - 1}))
    await v2.video(none)
    assert len(wd2.asked) == 2


async def test_one_that_couldnt_be_asked_isnt_kept(tmp_path: Path) -> None:
    m = Music(artist="Beastie Boys", artist_mbid=BEASTIES)
    wd = Wikidata(videos=[V1])
    wd.fail = MetadataError("rate_limited", "Wikidata asked to slow down")
    v = videos(tmp_path, wd, {V1: PLAYS})
    got = await v.video(m)
    assert got.later and got.video is None and got.search
    wd.fail = None
    assert (await v.video(m)).video == V1 and len(wd.asked) == 2

    # YouTube unreachable while checking: the same
    async def down(_v: str) -> str:
        raise MetadataError("unavailable", "YouTube unreachable")

    v2 = MusicVideos(tmp_path / "2", Links(), sparql=Wikidata(videos=[V1]), state=down)  # type: ignore[arg-type]
    assert (await v2.video(m)).later


async def test_asked_at_once_looked_up_once(tmp_path: Path) -> None:
    m = Music(artist="Beastie Boys", artist_mbid=BEASTIES)
    wd = Wikidata(videos=[V1])
    wd.slow = 0.05
    v = videos(tmp_path, wd, {V1: PLAYS})
    got = await asyncio.gather(*(v.video(m) for _ in range(5)))
    assert {g.video for g in got} == {V1} and len(wd.asked) == 1


async def test_the_link_exact_where_known(tmp_path: Path) -> None:
    beasties = Music(artist="Beastie Boys", artist_mbid=BEASTIES)
    # their channel on Wikidata
    wd = Wikidata(ids=[CHANNEL])
    assert (await videos(tmp_path / "a", wd).page(beasties)).page == (
        f"https://www.youtube.com/channel/{CHANNEL}"
    )
    assert "wdt:P2397" in wd.asked[0]
    # else MusicBrainz's
    links = Links(youtube="https://www.youtube.com/user/BeastieBoys")
    got = await videos(tmp_path / "b", Wikidata(), links=links).page(beasties)
    assert got.page == "https://www.youtube.com/user/BeastieBoys"
    # an artist MusicBrainz doesn't know: none (not "later")
    gone = Links(error=MusicBrainzError("MusicBrainz doesn't know this", missing=True))
    got = await videos(tmp_path / "c", Wikidata(), links=gone).page(beasties)
    assert got.page is None and not got.later
    busy = Links(error=MusicBrainzError("MusicBrainz is busy right now"))
    assert (await videos(tmp_path / "d", Wikidata(), links=busy).page(beasties)).later
    # an album: its playlist
    ok = Music(artist="Radiohead", album="OK Computer", album_mbid=OK_COMPUTER)
    wd = Wikidata(ids=["OLAK5uy_nEGbRK3IZ018QZqnVmZtq-0k-vtJdysnA"])
    got = await videos(tmp_path / "e", wd).page(ok)
    assert (
        got.page
        == "https://www.youtube.com/playlist?list=OLAK5uy_nEGbRK3IZ018QZqnVmZtq-0k-vtJdysnA"
    )
    assert "wdt:P4300" in wd.asked[0]
    assert got.search == "https://www.youtube.com/results?search_query=Radiohead+OK+Computer"
    # odd values aren't links
    got = await videos(tmp_path / "f", Wikidata(ids=["not a channel"])).page(beasties)
    assert got.page is None


async def test_whether_a_video_plays_here() -> None:
    def youtube(status: int) -> httpx.MockTransport:
        def handle(req: httpx.Request) -> httpx.Response:
            assert req.url.host == "www.youtube.com" and req.url.path == "/oembed"
            assert req.url.params["url"] == f"https://www.youtube.com/watch?v={V1}"
            return httpx.Response(status, json={})

        return httpx.MockTransport(handle)

    assert await video_state(V1, transport=youtube(200)) == PLAYS
    assert await video_state(V1, transport=youtube(401)) == YOUTUBE_ONLY
    for gone in (400, 403, 404):
        assert await video_state(V1, transport=youtube(gone)) == GONE
    with pytest.raises(MetadataError):
        await video_state(V1, transport=youtube(503))


def test_musicbrainz_youtube_channel() -> None:
    def rels(*urls: str) -> dict[str, Any]:
        return {"relations": [{"url": {"resource": u}} for u in urls]}

    assert youtube_channel(
        rels("https://www.youtube.com/watch?v=xyz", "http://m.youtube.com/@beastieboys")
    ) == ("https://www.youtube.com/@beastieboys")
    assert youtube_channel(rels(f"https://www.youtube.com/channel/{CHANNEL}")) == (
        f"https://www.youtube.com/channel/{CHANNEL}"
    )
    assert youtube_channel(rels("https://www.youtube.com/playlist?list=x")) is None
    assert youtube_channel({}) is None


async def test_the_endpoint(c: httpx.AsyncClient, server: Running, tmp_path: Path) -> None:
    wd = Wikidata(videos=[V1], ids=[CHANNEL])
    server.app.state.music_videos = videos(tmp_path, wd, {V1: PLAYS})
    r = (
        await c.get("/music/youtube", params={"artist": "Beastie Boys", "artist_mbid": BEASTIES})
    ).json()
    assert r == {"video": V1, "page": None, "later": False,
                 "search": "https://www.youtube.com/results?search_query=Beastie+Boys"}  # fmt: skip
    r = (await c.get("/music/youtube", params={"what": "page", "artist": "Beastie Boys",
                                                "artist_mbid": BEASTIES})).json()  # fmt: skip
    assert r["page"] == f"https://www.youtube.com/channel/{CHANNEL}" and r["video"] is None
    # nothing to go by: a search, nothing asked
    n = len(wd.asked)
    r = (await c.get("/music/youtube", params={"artist": "Someone", "album": "Something"})).json()
    assert r["video"] is None and r["search"].endswith("Someone+Something") and len(wd.asked) == n
    # an album by Deezer's ids (Explore's charts)
    r = await c.get("/music/youtube", params={"album": "DAMN.", "deezer_album": 39949511})
    assert r.status_code == 200 and 'wdt:P2723 "39949511"' in wd.asked[-1]
    for bad in ({"artist_mbid": "not-an-id"}, {"what": "other"}, {"deezer_album": -1}):
        assert (await c.get("/music/youtube", params=bad)).status_code == 422, bad


async def test_anyone_signed_in(c: httpx.AsyncClient, server: Running, tmp_path: Path) -> None:
    async def plex() -> tuple[str, str]:  # (requests need a media server)
        return ("plex", "Plex")

    server.app.state.integrations.media_server = plex
    server.app.state.music_videos = videos(tmp_path, Wikidata(videos=[V1]), {V1: PLAYS})
    params = {"artist": "Beastie Boys", "artist_mbid": BEASTIES}
    async with requester(server, c) as (ui, _):
        assert (await ui.get("/music/youtube", params=params)).json()["video"] == V1
    async with server.client("") as anon:
        assert (await anon.get("/music/youtube", params=params)).status_code == 401


async def test_charts_carry_deezers_ids() -> None:
    """Explore's chart albums say Deezer's ids (the album's, the artist's): looked up by them."""
    from fetchbox.modules.trending.shelves import Shelves
    from fetchbox.providers.metadata.deezer import ChartAlbum

    damn = ChartAlbum(title="DAMN.", artist="Kendrick Lamar", kind="album", cover="c", big="b",
                      artist_id=525046, id=39949511)  # fmt: skip
    item = Shelves._deezer_item(damn)
    assert item.album and item.album.deezer_id == 39949511
    assert item.artist and item.artist.deezer_id == 525046
