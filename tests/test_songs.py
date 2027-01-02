"""Songs and albums on their own: found by a search (Deezer's, ranked by popularity), found
on MusicBrainz (a song's single, else the album it came out on), and downloaded alone: the
artist is added wanting nothing else, and of an album only the song's file is downloaded
and filed.

Deezer's and MusicBrainz's answers are recorded from the real services (Song 2, Blur);
the download runs on the real torrent engine (Portishead's Dummy, wanting Sour Times).
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from fetchbox.modules.library import music_files as mfiles
from fetchbox.providers.metadata.deezer import Deezer, plain
from fetchbox.providers.metadata.musicbrainz import MusicBrainzClient, find_song
from tests.conftest import Running
from tests.fake_torznab import Item
from tests.pipeline import Fakes, _indexer
from tests.test_music import _album_torrent
from tests.test_music_files import AUDIO
from tests.test_musicbrainz import ARTIST, FIX, fake_mb
from tests.torrents import seeder, until

DEEZER = Path(__file__).parent / "fixtures" / "deezer"
BLUR = "ba853904-ae25-4ebb-89d6-c44cfbd71bd2"
SONG2 = "b39b7227-c271-4ab8-912b-cb1fe2fc0e5e"
DUMMY = "48140466-cff6-3222-bd55-63c27e43190d"
SOUR_TIMES = "1234a7ae-2af2-4291-aa84-bd0bafe291a1"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def fake_deezer() -> httpx.MockTransport:
    def handle(req: httpx.Request) -> httpx.Response:
        what = req.url.path.rsplit("/", 1)[-1]
        if what == "track":
            return httpx.Response(200, json=_json(DEEZER / "tracks_song2.json"))
        if what == "album":
            return httpx.Response(200, json=_json(DEEZER / "albums_song2.json"))
        if what == "artist":
            return httpx.Response(200, json=_json(DEEZER / "artists_blur.json"))
        return httpx.Response(404)

    return httpx.MockTransport(handle)


def fake_mb_songs(single: bool = True) -> httpx.MockTransport:
    """Song 2's recording (by its ISRC), its single (when ``single``), its releases."""

    def handle(req: httpx.Request) -> httpx.Response:
        p = req.url.path.removeprefix("/ws/2")
        if p.startswith("/isrc/"):
            return httpx.Response(200, json=_json(FIX / "song2_isrc.json"))
        if p == f"/recording/{SONG2}":
            body = _json(FIX / "song2_recording.json")
            if not single:  # (the song isn't on the single called it: only remixes are)
                body["releases"] = [r for r in body["releases"]
                                    if r["release-group"]["title"] != "Song 2"]  # fmt: skip
            return httpx.Response(200, json=body)
        if p == "/release-group":  # (a single called the song: there, either way)
            return httpx.Response(200, json=_json(FIX / "song2_singles.json"))
        return httpx.Response(404)

    return httpx.MockTransport(handle)


# ---- finding them --------------------------------------------------------------------------


def test_plain_titles() -> None:
    assert plain("Blur (Special Edition)") == "Blur"
    assert plain("Parklife [2012 Remaster]") == "Parklife"
    assert plain("Song 2") == "Song 2"
    assert plain("(What's the Story) Morning Glory?") == "(What's the Story) Morning Glory?"


async def test_deezer_search_one_of_each_and_no_live_takes() -> None:
    dz = Deezer(transport=fake_deezer())
    songs, records, artists = await dz.search("Song 2")
    await dz.aclose()
    assert (songs[0].title, songs[0].artist) == ("Song 2", "Blur")
    assert songs[0].isrc == "GBAYE9600015" and songs[0].cover
    # the 2012 remaster and the Special Edition's copy: the same song, listed once; the
    # Wembley live take: not the song as released
    assert sum(1 for s in songs if s.artist == "Blur") == 1
    # the albums Song 2 is on first (Blur's), then those called it (singles)
    assert [(r.title, r.artist) for r in records[:2]] == [("Blur: The Best Of", "Blur"),
                                                          ("Blur", "Blur")]  # fmt: skip
    assert records[2].kind == "single" and artists[0].name == "Blur" and artists[0].picture


async def test_a_song_comes_from_its_single_else_its_album() -> None:
    mb = MusicBrainzClient(transport=fake_mb_songs(), interval=0)
    p = await find_song(mb, "Song 2", "Blur", "GBAYE9600015")
    assert p is not None
    assert (p.recording_id, p.title, p.artist.id) == (SONG2, "Song 2", BLUR)
    assert (p.album.title, p.album.kind) == ("Song 2", "single")
    # a single called the song that the song isn't on (U2's Elevation: only remixes of it):
    # the studio album it came out on, not a compilation or soundtrack it was also on
    mb = MusicBrainzClient(transport=fake_mb_songs(single=False), interval=0)
    p = await find_song(mb, "Song 2", "Blur", "GBAYE9600015")
    await mb.aclose()
    assert p is not None and (p.album.title, p.album.kind) == ("Blur", "album")
    assert p.album.release_date is not None and p.album.release_date.year == 1997


async def test_the_search_shows_songs_albums_and_artists(
    c: httpx.AsyncClient, server: Running
) -> None:
    music = server.app.state.music
    music.transport, music.interval, music.deezer_transport = fake_mb(), 0, fake_deezer()
    r = await c.get("/music/find", params={"q": "Song 2"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["first"] == "songs" and got["problem"] is None
    assert got["songs"][0]["title"] == "Song 2" and got["songs"][0]["artist"] == "Blur"
    assert got["albums"] and got["albums"][0]["cover"]
    # artists are MusicBrainz's (the fake knows Portishead), with no Deezer photo for them
    assert got["artists"][0]["mbid"] == ARTIST and got["artists"][0]["picture"] is None
    # Deezer down: the artists still answer
    music.deezer_transport = httpx.MockTransport(lambda req: httpx.Response(503))
    got = (await c.get("/music/find", params={"q": "Song 2"})).json()
    assert got["songs"] == [] and got["artists"] and "Deezer didn't answer" in got["problem"]


async def test_the_search_comes_in_two_parts_and_the_same_words_again_at_once(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Add's search of everything asks for music's two parts side by side: its songs and
    albums (Deezer: quick) without waiting on its artists (MusicBrainz: a request a second).
    The same words again are answered from what was kept; an answer missing a part isn't
    kept, so the next search asks again."""
    music = server.app.state.music
    asked: list[str] = []
    mb_down = [True]

    def mb(req: httpx.Request) -> httpx.Response:
        asked.append("mb")
        if mb_down[0]:
            return httpx.Response(503, headers={"Retry-After": "0"})
        return fake_mb().handle_request(req)

    def deezer(req: httpx.Request) -> httpx.Response:
        asked.append("deezer " + req.url.path)
        return fake_deezer().handle_request(req)

    music.transport, music.interval = httpx.MockTransport(mb), 0
    music.deezer_transport = httpx.MockTransport(deezer)
    songs = (await c.get("/music/find", params={"q": "Song 2", "part": "songs"})).json()
    assert songs["songs"][0]["title"] == "Song 2" and songs["albums"] and songs["artists"] == []
    assert songs["problem"] is None and "mb" not in asked  # (MusicBrainz not asked, not waited on)
    # its artists: MusicBrainz busy, said, and not kept
    got = (await c.get("/music/find", params={"q": "Song 2", "part": "artists"})).json()
    assert got["songs"] == [] and got["artists"] == [] and "MusicBrainz" in got["problem"]
    mb_down[0] = False
    got = (await c.get("/music/find", params={"q": "song 2", "part": "artists"})).json()
    assert got["artists"][0]["mbid"] == ARTIST and got["problem"] is None
    # the same words again (any case): at once, nothing asked
    asked.clear()
    again = (await c.get("/music/find", params={"q": "SONG 2", "part": "songs"})).json()
    assert again == songs and asked == []
    assert (await c.get("/music/find", params={"q": "Song 2", "part": "artists"})).json() == got
    assert asked == []
    # (the whole search, as before, still answers both)
    whole = (await c.get("/music/find", params={"q": "Song 2"})).json()
    assert whole["songs"] and whole["artists"]
    bad = await c.get("/music/find", params={"q": "Song 2", "part": "everything"})
    assert bad.status_code == 422


async def test_an_artists_name_puts_the_artist_first(c: httpx.AsyncClient, server: Running) -> None:
    """ "Blur": the band first (Deezer lists two artists called Blur: the popular one
    counts)."""
    music = server.app.state.music
    blur = {"artists": [{"id": BLUR, "name": "Blur", "sort-name": "Blur", "type": "Group",
                         "country": "GB", "score": 100, "life-span": {"begin": "1988"},
                         "disambiguation": "UK alternative rock band"},
                        {"id": "b1", "name": "Blur", "sort-name": "Blur", "type": "Person",
                         "score": 90, "disambiguation": "a namesake"}]}  # fmt: skip

    def mb(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=blur)

    def deezer(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/artist"):
            body = _json(DEEZER / "artists_blur.json")
            body["data"].append(
                {
                    **body["data"][0],
                    "id": 1,
                    "nb_fan": 3,  # a namesake
                    "picture_medium": "https://e-cdns-images.dzcdn.net/images/artist/namesake/250x250.jpg",
                }
            )
            return httpx.Response(200, json=body)
        return fake_deezer().handle_request(req)

    music.transport, music.interval = httpx.MockTransport(mb), 0
    music.deezer_transport = httpx.MockTransport(deezer)
    got = (await c.get("/music/find", params={"q": "blur"})).json()
    assert got["first"] == "artists"
    assert got["artists"][0]["name"] == "Blur"
    # no photo by name (a namesake's could be taken, as another U2's once was): each one's
    # from /music/artist-photo, by what MusicBrainz links them to
    assert [a["picture"] for a in got["artists"]] == [None, None]


# ---- which files ---------------------------------------------------------------------------


def _wt(n: int, name: str) -> mfiles.WantedTrack:
    return mfiles.WantedTrack(f"t{n}", 1, n, name, None)


def test_only_the_songs_files_are_downloaded() -> None:
    every = [_wt(1, "Mysterons"), _wt(2, "Sour Times"), _wt(3, "Strangers")]
    song = [every[1]]
    paths = ["Dummy/01 - Mysterons.flac", "Dummy/02 - Sour Times.flac",
             "Dummy/03 - Strangers.flac", "Dummy/folder.jpg"]  # fmt: skip
    assert mfiles.files_to_skip(paths, every, song) == [paths[0], paths[2]]
    # named another way ("Portishead - Sour Times"): still found by its title
    other = ["x/Portishead - Mysterons.mp3", "x/Portishead - Sour Times.mp3",
             "x/Portishead - Strangers.mp3"]  # fmt: skip
    assert mfiles.files_to_skip(other, every, song) == [other[0], other[2]]
    # not sure which file it is: nothing skipped (filed by its tags afterwards)
    assert mfiles.files_to_skip(["a/track1.flac", "a/track2.flac"], every, song) == []
    # one file for the whole album: a song can't come out of it
    reason = mfiles.files_to_skip(["Dummy/Dummy.flac", "Dummy/Dummy.cue"], every, song)
    assert isinstance(reason, str) and "one file" in reason
    assert mfiles.files_to_skip(paths, every, every) == []  # the whole album: nothing skipped


def test_a_song_is_matched_by_its_title_first() -> None:
    """Another edition, another order: track 2 there is Strangers. By number, the wrong
    song would be filed; by title, the right one."""

    def af(rel: str, number: int, title: str) -> mfiles.AudioFile:
        return mfiles.AudioFile(rel=rel, path=Path(rel), size=1, length_s=3.0, title=title,
                                track=number, disc=1, quality="FLAC", codec="flac")  # fmt: skip

    files = [af("02 - Strangers.flac", 2, "Strangers"), af("03 - Sour Times.flac", 3, "Sour Times")]
    m = mfiles.match_songs(files, [_wt(2, "Sour Times")])
    assert not m.missing and m.pairs["t2"].title == "Sour Times"


# ---- adding and downloading them -----------------------------------------------------------


async def _lossless(c: httpx.AsyncClient) -> str:
    profiles = (await c.get("/quality-profiles")).json()
    lossless = next(p for p in profiles if p["name"] == "Lossless")
    r = await c.patch(f"/quality-profiles/{lossless['id']}", json={"sizes": {"FLAC": {"min": 0}}},
                      headers={"If-Match": lossless["etag"]})  # fmt: skip
    assert r.status_code == 200, r.text
    return str(lossless["id"])


async def test_an_album_on_its_own(c: httpx.AsyncClient, server: Running) -> None:
    """From Trending (an album's MusicBrainz id): that album, nothing else of the artist's;
    then a song of another album; then that whole album: no longer just the song."""
    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    profile = await _lossless(c)
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "profile_id": profile, "search": False})  # fmt: skip
    assert r.status_code == 201, r.text
    artist = r.json()
    assert artist["monitor_mode"] == "none"
    albums = (await c.get(f"/titles/{artist['id']}/albums")).json()
    assert [a["name"] for a in albums if a["wanted"]["monitored"]] == ["Dummy"]
    # a song of an album, its artist there already: that album wanted, for the song
    glory = "19d8fec6-6761-407d-b335-2b610e6063c4"
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": glory,
                                          "song": {"recording": SOUR_TIMES, "title": "Sour Times"},
                                          "search": False})  # fmt: skip
    assert r.status_code == 201, r.text
    from sqlalchemy import select

    from fetchbox.modules.media.models import Album

    async with music.db.sessionmaker() as s:
        row = (await s.execute(select(Album).where(Album.mbid == glory))).scalar_one()
    assert row.songs == [{"recording": SOUR_TIMES, "title": "Sour Times"}]
    albums = (await c.get(f"/titles/{artist['id']}/albums")).json()
    assert next(a for a in albums if a["mbid"] == glory)["songs"] == ["Sour Times"]
    assert next(a for a in albums if a["mbid"] == DUMMY)["songs"] is None
    assert await music.have(ARTIST, glory, SOUR_TIMES) == "wanted"
    assert await music.have(ARTIST, glory, "another-recording") is None
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": glory,
                                          "search": False})  # fmt: skip
    assert r.status_code == 201
    async with music.db.sessionmaker() as s:
        row = (await s.execute(select(Album).where(Album.mbid == glory))).scalar_one()
    assert row.songs is None  # the whole album now
    albums = (await c.get(f"/titles/{artist['id']}/albums")).json()
    assert sorted(a["name"] for a in albums if a["wanted"]["monitored"]) == ["Dummy", "Glory Box"]


@pytest.mark.parametrize("source", ["torrent", "magnet", "type folders"])
async def test_gate_a_song_downloads_alone(
    c: httpx.AsyncClient, server: Running, fakes: Fakes, tmp_path: Path, source: str
) -> None:
    """Gate: Sour Times wanted, the whole of Dummy offered: only its file is downloaded
    (the engine skips the rest), and only it is filed. A .torrent file says its files
    before anything downloads; a magnet link once it has them (a little of the rest may
    come first: never filed)."""
    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    downloads = server.app.state.downloads
    downloads.poll_interval = 0.1
    server.app.state.library.sweep_interval = 0.2
    profile = await _lossless(c)
    music_dest = next(
        d for d in (await c.get("/destinations")).json() if d["media_kind"] == "music"
    )
    if source == "type folders":  # (Settings: a folder per type, Artist/Album/Dummy (1994))
        r = await c.patch("/system/config", json={"music": {"type_folders": True}})
        assert r.status_code == 200, r.text
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "song": {"recording": SOUR_TIMES, "title": "Sour Times"},
                                          "profile_id": profile, "search": False})  # fmt: skip
    assert r.status_code == 201, r.text
    artist = r.json()
    dummy = next(a for a in (await c.get(f"/titles/{artist['id']}/albums")).json()
                 if a["name"] == "Dummy")  # fmt: skip
    assert any(t["name"] == "Sour Times" for t in dummy["tracks"])  # an edition with it
    sources = ["flac16_1s.flac", "flac16_2s.flac", "flac16_3s.flac"]
    files = {
        f"{t['number']:02d} - {t['name']}.flac": (AUDIO / sources[i % 3]).read_bytes()
        for i, t in enumerate(dummy["tracks"])
    }
    files["folder.jpg"] = b"\xff\xd8\xff not really"
    song_file = next(k for k in files if k.endswith("Sour Times.flac"))
    whole = sum(len(b) for b in files.values())
    # Mysterons here already, no longer wanted, its file kept: it stays through the import
    from fetchbox.modules.library.models import MediaFile, MediaFileItem

    typed = ["Album"] if source == "type folders" else []
    folder = Path(music_dest["path"]).joinpath("Portishead", *typed, "Dummy (1994)")
    folder.mkdir(parents=True)
    (folder / "01 - Mysterons.flac").write_bytes(b"flac")
    dest = await server.app.state.storage.default_destination("music")
    async with server.app.state.fb.db.sessionmaker() as s:
        kept = str((folder / "01 - Mysterons.flac").relative_to(dest.path))
        first = dummy["tracks"][0]["id"]
        f = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id, relative_path=kept,
                      size=4, quality={"name": "FLAC"}, track_id=first)  # fmt: skip
        s.add(f)
        await s.flush()
        s.add(MediaFileItem(media_file_id=f.id, wanted_item_id=dummy["wanted"]["id"]))
        await s.commit()
    name = "Portishead - Dummy (1994) [FLAC]"
    made = _album_torrent(tmp_path / "seedroot", name, files)
    seed = await seeder(made)
    try:
        how: dict[str, Any] = (
            {"magnet": made.magnet}
            if source == "magnet"
            else {"link": "http://musicidx/dl/0", "torrent": made.torrent}
        )
        await _indexer(c, fakes, "musicidx",
                       [Item(name, size=whole, category=3010, infohash=made.info_hash,
                             **how)])  # fmt: skip
        rel = (await c.get("/releases", params={"wanted_item_id": dummy["wanted"]["id"]})).json()
        best = rel["releases"][0]
        assert best["accepted"], best["rejections"]
        assert (await c.post("/grabs", json={"release_id": best["release_id"]})).status_code == 201

        async def imported() -> bool:
            with contextlib.suppress(Exception):
                engine = next(x for x in downloads.clients.values() if x.kind == "builtin")
                engine.connect_peer(made.info_hash, "127.0.0.1", seed.listen_port or 0)
            albums = (await c.get(f"/titles/{artist['id']}/albums")).json()
            return (
                next(a for a in albums if a["id"] == dummy["id"])["wanted"]["state"] == "acquired"
            )

        try:
            await until(imported, within=60)
        except Exception as exc:  # (what it was doing, to tell why: it happens rarely)
            from sqlalchemy import select

            from fetchbox.modules.downloads.models import Download

            async with server.app.state.fb.db.sessionmaker() as s:
                imports = [(d.import_status, d.import_error, d.import_attempts,
                            str(d.import_retry_at)) for d in (await s.execute(
                                select(Download))).scalars()]  # fmt: skip
            jobs = (await c.get("/jobs", params={"limit": 20})).json()
            seen = {
                "imports": imports,  # (why it wasn't imported: its import's own state)
                "jobs": jobs,
                "downloads": (await c.get("/downloads")).json(),
                "history": (await c.get(f"/titles/{artist['id']}/history")).json(),
            }
            raise AssertionError(f"not imported within 60 s: {exc!r}: {seen}") from None
    finally:
        await seed.stop()

    assert sorted(p.name for p in folder.iterdir()) == [
        "01 - Mysterons.flac",
        "02 - Sour Times.flac",
    ]
    [dl] = (await c.get("/downloads")).json()
    assert await music.have(ARTIST, DUMMY, SOUR_TIMES) == "song"
    if source != "torrent":
        return
    # what was downloaded: the song (and the pieces it shares with its neighbours), not
    # the album; the files were chosen before it started (a .torrent file says them)
    assert dl["size"] < whole / 3, (dl["size"], whole, len(files[song_file]))
    assert not (Path(music_dest["path"]) / ".incomplete" / name / "01 - Mysterons.flac").exists()
    hist = (await c.get(f"/titles/{artist['id']}/history")).json()["items"]
    assert next(h for h in hist if h["type"] == "imported")["data"]["tracks"] == 1
    assert await music.have(ARTIST, DUMMY, None) is None  # (not the whole album)


async def test_search_lists_the_albums_a_song_is_on() -> None:
    """Deezer's album search goes by album title: "elevation" finds albums called that, never
    U2's All That You Can't Leave Behind. The songs called it bring the albums they're on
    (a remaster too, never a live take or a mix), the best-known song's first (the most
    played on all the albums it's on), ahead of albums called it; at most 12."""

    def track(artist: str, album: str, rank: int, version: str = "") -> dict[str, Any]:
        return {"title": "Elevation", "title_short": "Elevation", "title_version": version,
                "rank": rank, "artist": {"name": artist}, "album": {"title": album}}  # fmt: skip

    tracks = [
        # (a single called the song, on one album: played more than any one of U2's copies,
        # less than all of them)
        track("Somebody", "Elevation", 400_000),
        track("U2", "U218 Singles (Deluxe Version)", 302_319),
        track("U2", "Elevation (Remastered 2024)", 303_951, "(Tomb Raider Mix / Remastered 2024)"),
        track("U2", "U218 Singles (Deluxe Version)", 337_864, "(2005 Live From Milan)"),
        track("U2", "All That You Can’t Leave Behind (20th Anniversary Edition)", 153_204),
        track("U2", "All That You Can't Leave Behind", 77_365),
    ]
    named = [{"title": "ELEVATION", "artist": {"name": "The Black Eyed Peas"},
              "record_type": "album", "nb_tracks": 12}]  # fmt: skip
    others = [{"title": f"Other {i}", "artist": {"name": f"Band {i}"}, "record_type": "album"}
              for i in range(20)]  # fmt: skip

    def handle(req: httpx.Request) -> httpx.Response:
        what = req.url.path.rsplit("/", 1)[-1]
        if what == "track":
            assert req.url.params["limit"] == "50"  # (a song's studio album: often further down)
            return httpx.Response(200, json={"data": tracks})
        if what == "album":
            return httpx.Response(200, json={"data": named + others})
        return httpx.Response(200, json={"data": []})

    dz = Deezer(transport=httpx.MockTransport(handle))
    _, records, _ = await dz.search("elevation")
    await dz.aclose()
    got = [(r.title, r.artist, r.kind) for r in records]
    assert got[:4] == [
        ("U218 Singles", "U2", "album"),
        ("All That You Can’t Leave Behind", "U2", "album"),  # (its two editions: one)
        ("Elevation", "Somebody", "single"),
        ("ELEVATION", "The Black Eyed Peas", "album"),
    ], got
    assert len(records) == 12
    assert not any(r.title.startswith("Elevation (") for r in records)  # (the remix single)


async def test_search_moves_up_the_album_both_searches_found_and_reads_past_a_subtitle() -> None:
    """An album Deezer's album search found too (Coldplay's Viva La Vida or Death and All
    His Friends, for "viva la vida") moves up with its song, its own kind kept; a song
    with a subtitle ("Running Up That Hill (A Deal With God)") is still the song; a single
    or radio version is the song too, a live one isn't."""
    VIVA = "Viva La Vida or Death and All His Friends"
    tracks = [
        {"title_short": "Viva La Vida", "title_version": "", "rank": 951_268,
         "artist": {"name": "Coldplay"}, "album": {"title": VIVA}},
        {"title_short": "Viva La Vida", "title_version": "(Live)", "rank": 519_972,
         "artist": {"name": "Coldplay"}, "album": {"title": "Live 2012"}},
        {"title_short": "Viva La Vida", "title_version": "(Single Version)", "rank": 100_000,
         "artist": {"name": "Coldplay"}, "album": {"title": "Viva La Vida"}},
    ]  # fmt: skip
    hill = [{"title_short": "Running Up That Hill (A Deal With God)", "title_version": "",
             "rank": 900_000, "artist": {"name": "Kate Bush"},
             "album": {"title": "Hounds Of Love"}}]  # fmt: skip
    albums = [{"title": f"Cover {i}", "artist": {"name": f"Band {i}"}, "record_type": "single"}
              for i in range(10)] + [{"title": "Viva La Vida or Death and All His Friends",
                                      "artist": {"name": "Coldplay"}, "record_type": "album",
                                      "nb_tracks": 10}]  # fmt: skip

    def handle(req: httpx.Request) -> httpx.Response:
        what = req.url.path.rsplit("/", 1)[-1]
        q = req.url.params["q"]
        if what == "track":
            return httpx.Response(200, json={"data": tracks if q == "viva la vida" else hill})
        if what == "album":
            return httpx.Response(200, json={"data": albums if q == "viva la vida" else []})
        return httpx.Response(200, json={"data": []})

    dz = Deezer(transport=httpx.MockTransport(handle))
    _, viva, _ = await dz.search("viva la vida")
    _, kate, _ = await dz.search("running up that hill")
    await dz.aclose()
    assert [(r.title, r.kind, r.tracks) for r in viva[:2]] == [
        ("Viva La Vida or Death and All His Friends", "album", 10),  # (the album search's own)
        ("Viva La Vida", "single", None),  # (its single version: the song)
    ]
    assert not any(r.title == "Live 2012" for r in viva)
    assert [(r.title, r.artist) for r in kate] == [("Hounds Of Love", "Kate Bush")]


async def test_songs_chosen_from_an_album(c: httpx.AsyncClient, server: Running) -> None:
    """Add's album dialog: its track list (the standard edition's), and just the songs
    ticked wanted, several at once; ticked all: the whole album."""
    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    profile = await _lossless(c)
    r = await c.get("/music/album-tracks", params={"album_mbid": DUMMY})
    assert r.status_code == 200, r.text
    tracks = r.json()
    assert len(tracks) == 11 and tracks[1] == {"disc": 1, "number": 2, "title": "Sour Times",
                                                "length_ms": tracks[1]["length_ms"],
                                                "recording": SOUR_TIMES}  # fmt: skip
    # a song searched for: the edition it's on (here every one has it)
    r = await c.get("/music/album-tracks", params={"album_mbid": DUMMY, "recording": SOUR_TIMES})
    assert any(t["recording"] == SOUR_TIMES for t in r.json())
    mysterons = {"recording": tracks[0]["recording"], "title": "Mysterons"}
    sour = {"recording": SOUR_TIMES, "title": "Sour Times"}
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "songs": [mysterons, sour], "profile_id": profile,
                                          "search": False})  # fmt: skip
    assert r.status_code == 201, r.text
    from sqlalchemy import select

    from fetchbox.modules.media.models import Album

    async with music.db.sessionmaker() as s:
        row = (await s.execute(select(Album).where(Album.mbid == DUMMY))).scalar_one()
    assert row.songs == [mysterons, sour]
    # chosen again with one more: added to them, none twice
    strangers = {"recording": tracks[2]["recording"], "title": "Strangers"}
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "songs": [sour, strangers], "search": False})  # fmt: skip
    async with music.db.sessionmaker() as s:
        row = (await s.execute(select(Album).where(Album.mbid == DUMMY))).scalar_one()
    assert row.songs == [mysterons, sour, strangers]


async def test_songs_ticked_on_the_artists_page(c: httpx.AsyncClient, server: Running) -> None:
    """An album's songs ticked and unticked on its artist's page: those ticked wanted (looked
    for when not here), those unticked not (their files kept, or deleted when asked); all
    ticked the album, none no longer monitored. Add's dialog is told what's there already."""
    from sqlalchemy import select

    from fetchbox.modules.library.models import MediaFile, MediaFileItem
    from fetchbox.modules.media.models import Album, WantedItem

    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    st = server.app.state
    profile = await _lossless(c)
    tracks = (await c.get("/music/album-tracks", params={"album_mbid": DUMMY})).json()
    song = [{"recording": t["recording"], "title": t["title"]} for t in tracks]
    mysterons, sour, strangers = song[0], song[1], song[2]
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "songs": [mysterons, sour], "profile_id": profile,
                                          "search": False})  # fmt: skip
    assert r.status_code == 201, r.text
    artist = r.json()["id"]
    base = f"/titles/{artist}/albums"

    async def dummy() -> dict[str, Any]:
        return next(a for a in (await c.get(base)).json() if a["mbid"] == DUMMY)

    a = await dummy()
    assert a["song_ids"] == [mysterons["recording"], SOUR_TIMES]
    assert len(a["tracks"]) == 11 and a["tracks"][1]["recording"] == SOUR_TIMES
    assert not any(t["here"] for t in a["tracks"])
    # Mysterons downloaded (its file on disk, the album counted as here)
    dest = await st.storage.default_destination("music")
    rel = "Portishead/Dummy (1994)/01 - Mysterons.flac"
    on_disk = Path(dest.path) / rel
    on_disk.parent.mkdir(parents=True, exist_ok=True)
    on_disk.write_bytes(b"flac")
    async with st.fb.db.sessionmaker() as s:
        w = await s.get(WantedItem, a["wanted"]["id"])
        assert w is not None
        w.state, w.lock = "acquired", "acquired"
        f = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id, relative_path=rel,
                      size=4, quality={"name": "FLAC"}, track_id=a["tracks"][0]["id"])  # fmt: skip
        s.add(f)
        await s.flush()
        s.add(MediaFileItem(media_file_id=f.id, wanted_item_id=w.id))
        await s.commit()
    a = await dummy()
    assert [t["here"] for t in a["tracks"][:2]] == [True, False]
    # Add's dialog: what of it is wanted, what's here
    from types import SimpleNamespace as NS

    async def find_album(**_: Any) -> Any:
        return NS(id=ARTIST, name="Portishead"), NS(id=DUMMY, title="Dummy", kind="album",
                                                    release_date=None)  # fmt: skip

    music.find_album = find_album
    pick = (await c.get("/music/album", params={"mbid": DUMMY})).json()
    assert pick["mine"] == {"whole": False, "wanted": [mysterons, sour], "here": [mysterons]}

    async def put(songs: Any, **kw: Any) -> None:
        r = await c.put(f"{base}/{a['id']}/songs", json={"songs": songs, "search": False, **kw})
        assert r.status_code == 204, r.text

    async def row() -> tuple[Any, str, bool]:
        async with st.fb.db.sessionmaker() as s:
            al = (await s.execute(select(Album).where(Album.mbid == DUMMY))).scalar_one()
            w = await s.get(WantedItem, a["wanted"]["id"])
            assert w is not None
            return al.songs, w.state, w.monitored

    # a song ticked that isn't here: looked for
    await put([mysterons, sour, strangers])
    assert await row() == ([mysterons, sour, strangers], "missing", True)
    # unticked again, and Sour Times: every song wanted is here
    await put([mysterons])
    assert await row() == ([mysterons], "acquired", True)
    assert on_disk.exists()
    # Mysterons unticked, its file kept; Strangers ticked
    await put([strangers])
    assert (await row())[:2] == ([strangers], "missing")
    assert on_disk.exists() and (await dummy())["tracks"][0]["here"]
    # Mysterons again, then unticked with its file deleted
    await put([mysterons, strangers])
    await put([strangers], delete_files=True)
    assert not on_disk.exists() and not (await dummy())["tracks"][0]["here"]
    assert (await row())[0] == [strangers]
    # every song ticked: the album
    await put(song)
    assert (await row())[0] is None
    await put([strangers])
    await put(None)
    assert (await row())[:3:2] == (None, True)
    # none: no longer monitored
    await put([])
    assert (await row())[2] is False
    assert (await dummy())["wanted"]["monitored"] is False
    pick = (await c.get("/music/album", params={"mbid": DUMMY})).json()
    assert pick["mine"] == {"whole": False, "wanted": [], "here": []}
    # another artist's album, or none: not found
    r = await c.put(f"{base}/nope/songs", json={"songs": None})
    assert r.status_code == 404


async def test_the_whole_album_after_some_songs_gets_the_rest(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Some songs here, then the whole album wanted: the rest looked for, not counted as
    here already."""
    from fetchbox.modules.media.models import WantedItem

    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    profile = await _lossless(c)
    sour = {"recording": SOUR_TIMES, "title": "Sour Times"}
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "song": sour, "profile_id": profile,
                                          "search": False})  # fmt: skip
    artist = r.json()["id"]
    a = next(x for x in (await c.get(f"/titles/{artist}/albums")).json() if x["mbid"] == DUMMY)
    async with server.app.state.fb.db.sessionmaker() as s:
        w = await s.get(WantedItem, a["wanted"]["id"])
        assert w is not None
        w.state, w.lock = "acquired", "acquired"
        await s.commit()
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "search": False})  # fmt: skip
    assert r.status_code == 201
    a = next(x for x in (await c.get(f"/titles/{artist}/albums")).json() if x["mbid"] == DUMMY)
    assert (a["songs"], a["wanted"]["state"]) == (None, "missing")


def test_what_a_download_of_an_album_is_for() -> None:
    """Chosen for a song: just it; found by a search: the songs wanted not here yet (all
    of them when every one is); chosen by hand or an upgrade: every song wanted."""
    from types import SimpleNamespace as NS

    every = [_wt(n, name) for n, name in enumerate(["Mysterons", "Sour Times", "Strangers"], 1)]
    rows = [NS(id=t.id, name=t.name, recording_mbid=f"rec{t.number}") for t in every]
    two = [
        {"recording": "rec1", "title": "Mysterons"},
        {"recording": "rec2", "title": "Sour Times"},
    ]
    here = {every[0].id}

    def take(songs: Any, reason: str, chosen: Any = None) -> list[str]:
        return [t.name for t in mfiles.to_take(every, rows, songs, chosen=chosen, reason=reason,
                                               here=here)]  # fmt: skip

    assert take(two, "search") == ["Sour Times"]
    assert take(two, "rss") == ["Sour Times"]
    assert take(two, "manual") == ["Mysterons", "Sour Times"]
    assert take(two, "upgrade") == ["Mysterons", "Sour Times"]
    assert take(None, "search") == ["Sour Times", "Strangers"]  # (the whole album now)
    assert take(None, "manual") == ["Mysterons", "Sour Times", "Strangers"]
    assert take(two, "manual", chosen=["rec3"]) == ["Strangers"]
    assert take(two[:1], "search") == ["Mysterons"]  # (every one here: all of them)


async def test_a_torrents_files_skipped_for_what_it_is_for(
    c: httpx.AsyncClient, server: Running
) -> None:
    """Of an album's torrent: found by a search, only the songs wanted not here yet are
    downloaded; chosen by hand, every song wanted; chosen for a song, just it."""
    from fetchbox.modules.library.models import MediaFile, MediaFileItem
    from fetchbox.modules.releases.models import Grab, GrabItem

    music = server.app.state.music
    music.transport, music.interval = fake_mb(), 0
    st = server.app.state
    profile = await _lossless(c)
    tracks = (await c.get("/music/album-tracks", params={"album_mbid": DUMMY})).json()
    two = [{"recording": t["recording"], "title": t["title"]} for t in tracks[:2]]
    r = await c.post("/music/want", json={"artist_mbid": ARTIST, "album_mbid": DUMMY,
                                          "songs": two, "profile_id": profile,
                                          "search": False})  # fmt: skip
    artist = r.json()["id"]
    a = next(x for x in (await c.get(f"/titles/{artist}/albums")).json() if x["mbid"] == DUMMY)
    item = a["wanted"]["id"]
    dest = await st.storage.default_destination("music")
    async with st.fb.db.sessionmaker() as s:  # Mysterons here
        f = MediaFile(storage_node_id=dest.node_id, destination_id=dest.id, relative_path="m.flac",
                      size=4, quality={"name": "FLAC"}, track_id=a["tracks"][0]["id"])  # fmt: skip
        s.add(f)
        await s.flush()
        s.add(MediaFileItem(media_file_id=f.id, wanted_item_id=item))
        await s.commit()
    paths = [f"Dummy/{t['number']:02d} - {t['name']}.flac" for t in a["tracks"]]

    async def kept(reason: str, songs: list[str] | None = None) -> list[str]:
        async with st.fb.db.sessionmaker() as s:
            g = Grab(release={"songs": songs} if songs else {}, release_title="Dummy",
                     reason=reason, actor="t")  # fmt: skip
            s.add(g)
            await s.flush()
            s.add(GrabItem(grab_id=g.id, wanted_item_id=item))
            await s.commit()
        skip = await music.skip_for(g.id, paths)
        assert isinstance(skip, list)
        return [p.split(" - ", 1)[1].removesuffix(".flac") for p in paths if p not in skip]

    assert await kept("search") == ["Sour Times"]
    assert await kept("manual") == ["Mysterons", "Sour Times"]
    assert await kept("manual", [a["tracks"][2]["recording"]]) == ["Strangers"]
