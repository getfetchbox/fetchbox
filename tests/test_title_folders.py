"""A title's own folder (show, movie, artist): remembered, found on disk, reused.

New files join the folder a title already has (one found when importing an existing
library, chosen when adding it, or where its first file went), whatever the naming says;
existing season folders are reused. The naming only names folders that don't exist yet.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import httpx

from fetchbox.modules.library.music_files import Naming, WantedTrack, track_path
from fetchbox.modules.library.naming import (
    DEFAULT_PATTERNS,
    episode_path,
    existing_season_folder,
    season_of_folder,
)
from fetchbox.modules.library.title_folders import folder_choices
from fetchbox.providers.download_clients import DownloadClientError
from fetchbox.providers.download_clients.builtin import BuiltinClient
from tests.conftest import Running
from tests.fake_torznab import Item
from tests.pipeline import Fakes, _indexer, standard_hd
from tests.test_existing_library import _dest, _job, _write
from tests.test_tv_import import PACK, fast, made, seed  # noqa: F401
from tests.torrents import Made, until

SEVERANCE = 95396  # tvdb 371980 in the fake TMDB


def test_season_folder_names() -> None:
    for name in ("Season 1", "Season 01", "season.1", "S01", "s1", "Series 1", "Staffel 1"):
        assert season_of_folder(name) == 1, name
    assert season_of_folder("Specials") == 0 and season_of_folder("Season 12") == 12
    assert season_of_folder("Extras") == 0 and season_of_folder("Behind the scenes") is None
    assert season_of_folder("Season 1 Disc 2") is None


def test_an_existing_season_folder_is_reused() -> None:
    assert existing_season_folder(["Season 1", "Season 2"], False, 1) == "Season 1"
    assert existing_season_folder(["Season 1"], False, 2) is None  # new: the naming's
    assert existing_season_folder([], True, 3) == ""  # loose episodes stay loose
    assert existing_season_folder(["Season 1"], True, 2) is None  # has season folders
    assert existing_season_folder(["Featurettes"], False, 1) is None


def test_paths_with_a_remembered_folder() -> None:
    ctx = {"Title": "Severance", "Year": 2022, "TvdbId": 371980, "Season": 1, "Episode": 3,
           "EpisodeTitle": "In Perpetuity", "Quality": "WEBDL-1080p"}  # fmt: skip
    p = DEFAULT_PATTERNS
    assert episode_path(p, ctx, ".mkv").startswith("Severance (2022) {tvdb-371980}/Season 01/")
    assert episode_path(p, ctx, ".mkv", folder="Severance", season_folder="Season 1") == (
        "Severance/Season 1/Severance - S01E03 - In Perpetuity [WEBDL-1080p].mkv"
    )
    assert episode_path(p, ctx, ".mkv", folder="Severance", season_folder="").startswith(
        "Severance/Severance - S01E03"
    )
    t = WantedTrack("t", 1, 3, "Roads", 300_000)
    assert track_path("Portishead", "Dummy", 1994, t, 1, ".flac", Naming(),
                      artist_folder="Portishead (UK)") == (
        "Portishead (UK)/Dummy (1994)/03 - Roads.flac"
    )  # fmt: skip


def test_folders_that_belong_to_a_title(tmp_path: Path) -> None:
    for name in ("Severance", "Severance (2022) {tvdb-371980}", "Severance (2010)",
                 "Severance (2022) {tvdb-1}", "Severed", ".Severance"):  # fmt: skip
        (tmp_path / name).mkdir()
    _write(tmp_path, "Severance/Season 1/Severance.S01E01.mkv")
    _write(tmp_path, "Severance/Season 2/Severance.S02E01.mkv")
    _write(tmp_path, "Severance/Season 2/Severance.S02E01.sample.mkv")
    got = folder_choices(tmp_path, "series", name="Severance", year=2022, tvdb_id=371980)
    assert [(c["name"], c["match"]) for c in got] == [
        ("Severance (2022) {tvdb-371980}", "id"),  # the id first
        ("Severance", "title"),  # no year in the name: still it
    ]  # another year, another id, another title, hidden: not it
    assert got[1]["files"] == 2 and got[1]["seasons"] == 2


# Superman (2025) in a library, as Plex shows it: a folder named only "Superman", the film
# and its subtitles in it. Adding Superman of 1997 (a Malayalam film) or of 1978 mustn't say
# it's already there.
SUPERMAN_2025 = "Superman/Superman.2025.1080p.WEBRip.x265.10bit.AAC5.1-[YTS.MX].mp4"
SUBTITLES = (
    "Superman/Superman.2025.1080p.WEBRip.x265.10bit.AAC5.1-[YTS.MX].en.srt",
    "Superman/Superman.2025.1080p.WEBRip.x265.10bit.AAC5.1-[YTS.MX].en.forced.srt",
    "Superman/1997.srt",  # (a subtitle's name is no film's: never looked at)
)


def _names(root: Path, name: str, year: int | None = None, tmdb_id: int | None = None) -> list[str]:
    return [c["name"] for c in folder_choices(root, "movie", name=name, year=year, tmdb_id=tmdb_id)]


def test_a_folder_named_only_by_the_title_is_judged_by_its_files(tmp_path: Path) -> None:
    for f in (SUPERMAN_2025, *SUBTITLES):
        _write(tmp_path, f)
    assert _names(tmp_path, "Superman", 1997, 1) == []  # another Superman: not it
    assert _names(tmp_path, "Superman", 1978, 1924) == []
    assert _names(tmp_path, "Superman", 2025, 1061474) == ["Superman"]  # its own
    assert _names(tmp_path, "Superman", 2025) == ["Superman"]  # no id asked: the year says
    assert _names(tmp_path, "Superman") == ["Superman"]  # no year asked: can't tell, it may be
    got = folder_choices(tmp_path, "movie", name="Superman", year=2025)
    assert got[0]["files"] == 1  # the film, not its subtitles


def test_what_the_files_say_decides(tmp_path: Path) -> None:
    # files that say nothing: can't tell, it may be
    _write(tmp_path, "Batman/Batman.mkv")
    assert _names(tmp_path, "Batman", 1989) == ["Batman"]
    # a file with the title's own id: it, whatever the year in its name
    _write(tmp_path, "Alien/Alien.1980.Remastered {tmdb-348}.mkv")
    assert _names(tmp_path, "Alien", 1979, 348) == ["Alien"]
    # another title's id: not it, even with the same year
    _write(tmp_path, "Dune/Dune.2021 {tmdb-999}.mkv")
    assert _names(tmp_path, "Dune", 2021, 438631) == []
    # two films in one folder: either of them, not a third
    _write(tmp_path, "King Kong/King.Kong.1933.mkv")
    _write(tmp_path, "King Kong/King.Kong.2005.2160p.mkv")
    assert _names(tmp_path, "King Kong", 1933) == ["King Kong"]
    assert _names(tmp_path, "King Kong", 2005) == ["King Kong"]
    assert _names(tmp_path, "King Kong", 1976) == []
    # a sample with another year doesn't count; files deeper in (an extras folder) do
    _write(tmp_path, "Heat/Heat.1995.mkv")
    _write(tmp_path, "Heat/Sample/Heat.2022.sample.mkv")
    assert _names(tmp_path, "Heat", 1995) == ["Heat"]
    assert _names(tmp_path, "Heat", 2022) == []
    _write(tmp_path, "Ran/Extras/Ran.1985.Making.Of.mkv")
    assert _names(tmp_path, "Ran", 1985) == ["Ran"]
    assert _names(tmp_path, "Ran", 2026) == []
    # an empty folder, or one with only subtitles: nothing says otherwise
    (tmp_path / "Tron").mkdir()
    _write(tmp_path, "Brazil/Brazil.1985.en.srt")
    assert _names(tmp_path, "Tron", 1982) == ["Tron"]
    assert _names(tmp_path, "Brazil", 2026) == ["Brazil"]
    # a year in the folder's own name still decides alone (as before)
    _write(tmp_path, "Solaris (1972)/Solaris.2002.mkv")
    assert _names(tmp_path, "Solaris", 1972) == ["Solaris (1972)"]
    assert _names(tmp_path, "Solaris", 2002) == []


def _put(root: Path, rel: str, data: bytes | str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data.encode() if isinstance(data, str) else data)


def test_the_media_servers_match_decides_first(tmp_path: Path) -> None:
    """What Plex (Jellyfin, Emby) matched in the folder, by the folder's own name: surer
    than any name, so it decides even against a year in the files' names."""
    _write(tmp_path, SUPERMAN_2025)
    plex = {"superman": {"tmdb://1061474", "imdb://tt5950044"}}

    def offered(**kw: Any) -> list[str]:
        return [c["name"] for c in folder_choices(tmp_path, "movie", name="Superman", **kw)]

    assert offered(year=1997, tmdb_id=1, server=plex) == []
    assert offered(year=2025, tmdb_id=1061474, server=plex) == ["Superman"]
    assert offered(year=2025, imdb_id="tt5950044", server=plex) == ["Superman"]  # by IMDb
    # the server says it's Superman of 1997, whatever the file's name says
    assert offered(year=1997, tmdb_id=1, server={"superman": {"tmdb://1"}}) == ["Superman"]
    # a folder with the year in its name: the server can still say it's another's
    _write(tmp_path, "Superman (1978)/Superman.mkv")
    wrong = {"superman (1978)": {"tmdb://42"}}
    assert offered(year=1978, tmdb_id=1924, server=wrong) == []
    assert offered(year=1978, tmdb_id=1924) == ["Superman (1978)"]
    # ids the server has of other kinds only (a TVDB id for a movie): can't tell from them
    assert offered(year=2025, tmdb_id=1061474, server={"superman": {"tvdb://5"}}) == ["Superman"]


def test_an_nfo_file_says_which_film(tmp_path: Path) -> None:
    """Kodi, Jellyfin, Emby and tinyMediaManager write .nfo files with the ids."""
    nfo = {
        "Superman/movie.nfo": '<movie><uniqueid type="tmdb" default="true">1061474</uniqueid>'
        "<uniqueid type='imdb'>tt5950044</uniqueid></movie>",
        "Dune/Dune.nfo": "<movie><tmdbid>438631</tmdbid></movie>",
        "Ran/Ran.nfo": "https://www.themoviedb.org/movie/11645-ran",  # (a link alone)
        "Heat/movie.nfo": "https://www.imdb.com/title/tt0113277/",
        "Tron/movie.nfo": "<movie><title>Tron</title></movie>",  # no id: can't tell
    }
    for rel, text in nfo.items():
        _put(tmp_path, rel, text)
        _write(tmp_path, f"{rel.split('/')[0]}/film.mkv")
    assert _names(tmp_path, "Superman", 1997, 1) == []
    assert _names(tmp_path, "Superman", 2025, 1061474) == ["Superman"]
    assert _names(tmp_path, "Dune", 1984, 841) == []
    assert _names(tmp_path, "Dune", 2021, 438631) == ["Dune"]
    assert _names(tmp_path, "Ran", 1985, 11645) == ["Ran"]
    assert _names(tmp_path, "Ran", 1985, 7) == []
    got = folder_choices(tmp_path, "movie", name="Heat", year=1995, imdb_id="tt0113277")
    assert [c["name"] for c in got] == ["Heat"]
    got = folder_choices(tmp_path, "movie", name="Heat", year=1986, imdb_id="tt0093164")
    assert got == []
    assert _names(tmp_path, "Tron", 2010, 20526) == ["Tron"]
    # a show's tvshow.nfo, by its TVDB id
    _put(tmp_path, "Shows/Severance/tvshow.nfo", "<tvshow><tvdbid>371980</tvdbid></tvshow>")
    _write(tmp_path, "Shows/Severance/Season 1/Severance.S01E01.mkv")
    shows = tmp_path / "Shows"
    assert folder_choices(shows, "series", name="Severance", year=2022, tvdb_id=1) == []
    assert folder_choices(shows, "series", name="Severance", year=2022, tvdb_id=371980)


def test_an_imdb_id_in_a_name(tmp_path: Path) -> None:
    _write(tmp_path, "Superman {imdb-tt5950044}/Superman.mkv")
    _write(tmp_path, "Alien/Alien [imdb-tt0078748].mkv")
    got = folder_choices(tmp_path, "movie", name="Superman", year=2025, imdb_id="tt5950044")
    assert [(c["name"], c["match"]) for c in got] == [("Superman {imdb-tt5950044}", "id")]
    assert folder_choices(tmp_path, "movie", name="Superman", year=1997, imdb_id="tt0120230") == []
    assert folder_choices(tmp_path, "movie", name="Superman", year=1997) == []  # another's id
    assert folder_choices(tmp_path, "movie", name="Alien", year=1979, imdb_id="tt0078748")
    assert folder_choices(tmp_path, "movie", name="Alien", year=1979, imdb_id="tt1") == []


def test_the_title_written_inside_the_file(tmp_path: Path) -> None:
    """Names that say nothing ("Superman/Superman.mp4"): the title the file carries."""
    from tests.test_probe import mkv, mp4

    _put(tmp_path, "Superman/Superman.mp4", mp4(title="Superman (2025)"))
    _put(tmp_path, "Alien/Alien.mkv", mkv(title="Alien (1979)"))
    _put(tmp_path, "Brazil/Brazil.mkv", mkv(title="Brazil"))  # no year: can't tell
    assert _names(tmp_path, "Superman", 1997, 1) == []
    assert _names(tmp_path, "Superman", 2025, 1061474) == ["Superman"]
    assert _names(tmp_path, "Alien", 1979) == ["Alien"]
    assert _names(tmp_path, "Alien", 2026) == []
    assert _names(tmp_path, "Brazil", 1985) == ["Brazil"]


def test_a_running_time_far_from_the_films(tmp_path: Path) -> None:
    """Nothing else tells: a file far longer or shorter than the film is another film;
    near it (a cut, the credits, another frame rate) it may be. Never for a show."""
    from tests.test_probe import mkv, mp4

    _put(tmp_path, "Superman/Superman.mp4", mp4(seconds=129 * 60 + 22))  # 2:09:22
    _put(tmp_path, "Superman/Superman.en.srt", "1\n")

    def offered(runtime: int | None, kind: str = "movie", root: Path = tmp_path) -> list[str]:
        got = folder_choices(root, kind, name="Superman", year=1997, tmdb_id=1, runtime=runtime)
        return [c["name"] for c in got]

    assert offered(160) == []  # 31 minutes off: another film
    assert offered(100) == []
    assert offered(140) == ["Superman"]  # 11 minutes: an extended cut may be
    assert offered(129) == ["Superman"]
    assert offered(None) == ["Superman"]  # no running time known: can't tell
    _put(tmp_path, "Long/Long.mkv", mkv(seconds=200 * 60))
    got = folder_choices(tmp_path, "movie", name="Long", year=2000, runtime=230)  # 15 %: 34.5
    assert [c["name"] for c in got] == ["Long"]
    got = folder_choices(tmp_path, "movie", name="Long", year=2000, runtime=240)
    assert got == []
    # a show's episodes are short: their length says nothing
    _put(tmp_path, "Shows/Superman/Superman.S01E01.mkv", mkv(seconds=22 * 60))
    shows = tmp_path / "Shows"
    got = folder_choices(shows, "series", name="Superman", year=1997, runtime=160)
    assert [c["name"] for c in got] == ["Superman"]


async def test_the_add_dialog_for_another_superman(c: httpx.AsyncClient) -> None:
    """The Add dialog for Superman of 1997, with Superman of 2025 in the library folder:
    no "Use existing", so no "In library folder"; the naming's own new folder instead."""
    root = Path((await _dest(c, "movie"))["path"])
    for f in (SUPERMAN_2025, *SUBTITLES):
        _write(root, f)

    async def ask(year: int, tmdb_id: int) -> dict[str, Any]:
        params = {"kind": "movie", "name": "Superman", "year": year, "tmdb_id": tmdb_id}
        r = await c.get("/library/folder-choices", params=params)
        assert r.status_code == 200, r.text
        return dict(r.json())

    old = await ask(1997, 1)
    assert old["choices"] == [] and old["own"] is None
    assert old["suggested"] and "1997" in old["suggested"]
    assert (await ask(2025, 1061474))["choices"] == [
        {"name": "Superman", "match": "title", "files": 1, "seasons": 0}
    ]


async def test_a_folder_another_title_lives_in_is_not_offered(c: httpx.AsyncClient) -> None:
    root = Path((await _dest(c, "series"))["path"])
    _write(root, "Severance/Season 1/Severance.S01E01.mkv")
    body = {"kind": "series", "tmdb_id": SEVERANCE, "profile_id": await standard_hd(c),
            "search": False, "title_folder": "Severance"}  # fmt: skip
    assert (await c.post("/titles", json=body)).status_code in (200, 201)

    async def ask(tmdb_id: int) -> list[str]:
        params = {"kind": "series", "name": "Severance", "year": 2022, "tmdb_id": tmdb_id}
        return [
            x["name"]
            for x in (await c.get("/library/folder-choices", params=params)).json()["choices"]
        ]

    assert await ask(1) == []  # another show called Severance: not its; it's Severance's
    assert await ask(SEVERANCE) == ["Severance"]  # its own, still offered to it


async def test_the_add_dialog_lists_folders_already_there(c: httpx.AsyncClient) -> None:
    root = Path((await _dest(c, "series"))["path"])
    _write(root, "Severance/Season 1/Severance.S01E01.mkv")
    r = await c.get("/library/folder-choices",
                    params={"kind": "series", "name": "Severance", "year": 2022,
                            "tmdb_id": SEVERANCE})  # fmt: skip
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["library_folder"] == str(root)
    assert out["suggested"] == "Severance (2022) {tvdb-371980}"  # the TVDB id from details
    assert out["choices"] == [{"name": "Severance", "match": "title", "files": 1, "seasons": 1}]
    # another library folder: looked at there
    other = (
        await c.get("/library/folder-choices",
                    params={"kind": "series", "name": "Severance", "folder": str(root / "x")})
    ).json()  # fmt: skip
    assert other["library_folder"] == str(root / "x") and other["choices"] == []
    # a folder name that isn't one is refused when adding
    body = {"kind": "series", "tmdb_id": SEVERANCE, "profile_id": await standard_hd(c),
            "search": False, "title_folder": "../Elsewhere"}  # fmt: skip
    r = await c.post("/titles", json=body)
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "body.title_folder"


async def test_new_episodes_join_the_show_folder_already_there(
    c: httpx.AsyncClient,
    fakes: Fakes,
    server: Running,
    made: Made,  # noqa: F811
    seed: BuiltinClient,  # noqa: F811
) -> None:
    """The gate: a show already on disk as "Severance/Season 1" gets its new episodes
    there, not in "Severance (2022) {tvdb-371980}/Season 01"."""
    root = Path((await _dest(c, "series"))["path"])
    _write(root, "Severance/Season 1/Severance.S01E09.mkv")  # one episode already there
    await _indexer(c, fakes, "one", [Item(PACK, magnet=made.magnet, infohash=made.info_hash,
                                         size=2_000_000_000, category=5040)])  # fmt: skip
    body = {"kind": "series", "tmdb_id": SEVERANCE, "monitor_mode": "all", "search": False,
            "profile_id": await standard_hd(c), "title_folder": "Severance"}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    where = (await c.get(f"/titles/{t['id']}/folder")).json()
    assert where["remembered"] and where["path"] == str(root / "Severance")
    res = (await c.get("/releases", params={"title_id": t["id"], "season": 1})).json()
    [rel] = [x for x in res["releases"] if x["candidate"]["title"] == PACK]
    assert (await c.post("/grabs", json={"release_id": rel["release_id"]})).status_code == 201
    engine = next(x for x in server.app.state.downloads.clients.values()
                  if isinstance(x, BuiltinClient))  # fmt: skip

    async def imported() -> bool:
        with contextlib.suppress(DownloadClientError):
            engine.connect_peer(made.info_hash, "127.0.0.1", seed.listen_port or 0)
        imports = (await c.get("/imports")).json()
        return bool(imports) and imports[0]["status"] == "imported"

    await until(imported, within=90)
    files = sorted(f["relative_path"] for f in (await c.get(f"/titles/{t['id']}/files")).json())
    # all in the folder already there: the downloaded ones named by the naming, and the
    # episode that was there before (counted as in the library by the folder rescan, when it
    # has run: right after start, so it may or may not have yet)
    assert files and all(f.startswith("Severance/Season 1/") for f in files), files
    downloaded = [f for f in files if not f.endswith("/Severance.S01E09.mkv")]
    assert downloaded and all(f.startswith("Severance/Season 1/Severance - S01E0")
                              for f in downloaded), files  # fmt: skip
    assert not (root / "Severance (2022) {tvdb-371980}").exists()  # no second show folder
    assert not (root / "Severance" / "Season 01").exists()  # no second season folder


async def _import_existing(c: httpx.AsyncClient, root: Path, dest: dict[str, Any]) -> str:
    scan = (await _job(c, (await c.post("/library/scan",
            json={"destination_id": dest["id"]})).json()["id"]))["result"]  # fmt: skip
    [item] = scan["items"]
    one = {
        "folder": item["folder"],
        "files": [f["path"] for f in item["files"]],
        "tmdb_id": SEVERANCE,
        "profile_id": await standard_hd(c),
        "monitor_mode": "all",
    }
    body = {"destination_id": dest["id"], "items": [one]}
    res = (await _job(c, (await c.post("/library/import", json=body)).json()["id"]))["result"]
    assert res["files"] == 2, res
    return str(res["added"][0]["title_id"])


async def test_an_imported_show_keeps_its_folder_and_can_move(c: httpx.AsyncClient) -> None:
    dest = await _dest(c, "series")
    root = Path(dest["path"])
    _write(root, "Severance/Season 1/Severance.S01E01.1080p.WEB-DL-NTb.mkv")
    _write(root, "Severance/Season 1/Severance.S01E02.1080p.WEB-DL-NTb.mkv")
    _write(root, "Severance/Season 1/Severance.S01E02.1080p.WEB-DL-NTb.en.srt", 1024)
    _write(root, "Severance/poster.jpg", 1024)
    tid = await _import_existing(c, root, dest)
    where = (await c.get(f"/titles/{tid}/folder")).json()
    assert where["remembered"] and where["path"] == str(root / "Severance")  # found there

    # moved, with what Fetchbox didn't record (subtitles, artwork)
    new = root / "Severance (2022)"
    r = await c.put(f"/titles/{tid}/folder", json={"path": str(new)})
    assert r.status_code == 200, r.text
    assert r.json()["moved"] == 4 and r.json()["failed"] == []
    assert not (root / "Severance").exists()  # the old folder is gone
    assert (new / "poster.jpg").is_file()
    assert (new / "Season 1" / "Severance.S01E02.1080p.WEB-DL-NTb.en.srt").is_file()
    files = sorted(f["relative_path"] for f in (await c.get(f"/titles/{tid}/files")).json())
    assert files == [
        "Severance (2022)/Season 1/Severance.S01E01.1080p.WEB-DL-NTb.mkv",
        "Severance (2022)/Season 1/Severance.S01E02.1080p.WEB-DL-NTb.mkv",
    ]
    assert (await c.get(f"/titles/{tid}/folder")).json()["path"] == str(new)

    # only pointed elsewhere: the files stay
    elsewhere = root / "Sev"
    r = await c.put(f"/titles/{tid}/folder", json={"path": str(elsewhere), "move": False})
    assert r.status_code == 200 and r.json()["moved"] == 0
    assert (new / "poster.jpg").is_file() and not elsewhere.exists()
    assert (await c.get(f"/titles/{tid}/folder")).json()["path"] == str(elsewhere)

    # Rename existing files: the naming's folder, which the show then keeps
    allow = {"storage": {"rename_existing": True}}
    assert (await c.patch("/system/config", json=allow)).status_code == 200
    r = await c.post("/library/rename/series", json={"file_ids": None})
    assert r.status_code == 200 and len(r.json()["renamed"]) == 2, r.text
    named = root / "Severance (2022) {tvdb-371980}"
    assert (await c.get(f"/titles/{tid}/folder")).json()["path"] == str(named)

    # a path that can't be a folder of its own
    r = await c.put(f"/titles/{tid}/folder", json={"path": "relative/path"})
    assert r.status_code == 422


def test_an_unknown_id_leaves_no_empty_tag() -> None:
    from fetchbox.modules.library.naming import render

    pattern = DEFAULT_PATTERNS["series_folder"]
    assert render(pattern, {"Title": "Severance", "Year": 2022}) == "Severance (2022)"
    assert render(pattern, {"Title": "Severance", "Year": 2022, "TvdbId": 1}) == (
        "Severance (2022) {tvdb-1}"
    )


async def test_the_shows_own_folder_typed_as_the_library_folder(c: httpx.AsyncClient) -> None:
    root = Path((await _dest(c, "series"))["path"])
    _write(root, "Severance/Season 1/Severance.S01E01.mkv")
    _write(root, "Severance/Season 2/Severance.S02E01.mkv")
    r = await c.get("/library/folder-choices",
                    params={"kind": "series", "name": "Severance", "year": 2022,
                            "tmdb_id": SEVERANCE, "folder": str(root / "Severance")})  # fmt: skip
    out = r.json()
    assert out["choices"] == []  # nothing in it is the show: it is the show
    assert out["own"] == {"name": "Severance", "match": "title", "files": 2, "seasons": 2,
                          "library_folder": str(root)}  # fmt: skip
    # the library folder itself: no hint
    out = (await c.get("/library/folder-choices",
                       params={"kind": "series", "name": "Severance"})).json()  # fmt: skip
    assert out["own"] is None and out["choices"][0]["name"] == "Severance"
