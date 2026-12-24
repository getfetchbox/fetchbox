"""A downloaded film or episode is checked before it goes into the library: audio in a
language its quality profile allows (when its tracks say), and not clearly shorter than the
copy it would replace or than TMDB's running time. One that isn't the copy asked for (a
Spanish dub of an English film, a 17-minute clip) isn't imported: the file you have stays,
its release is blocked, and another copy is searched for."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from fetchbox.modules.library import service as library_service
from fetchbox.modules.library.copy_check import (
    copy_problem,
    language_problem,
    length_problem,
    picture_problem,
)
from fetchbox.modules.library.probe import MediaInfo
from fetchbox.providers.download_clients import DownloadClientError
from fetchbox.providers.download_clients.builtin import BuiltinClient
from tests.conftest import Running
from tests.fake_torznab import Item
from tests.pipeline import Fakes, _indexer, _movie, standard_hd
from tests.torrents import Made, make_torrent, seeder, until

# ---- the rules -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("audio", "allowed", "want"),
    [
        (["eng"], ["en"], None),
        (["spa"], ["en"], "audio is Spanish"),
        (["spa", "eng"], ["en"], None),  # (an English track among them: fine)
        (["en-US"], ["en"], None),
        (["ger", "fre"], ["en"], "audio is German and French"),
        ([], ["en"], None),  # unlabelled tracks: nothing to go by
        (["spa"], [], None),  # any language allowed
        (["por"], ["pt-br"], None),  # (Portuguese is Portuguese)
        (["jpn"], ["en", "ja"], None),
    ],
)
def test_the_language_rule(audio: list[str], allowed: list[str], want: str | None) -> None:
    assert language_problem(audio, allowed) == want


def test_the_length_rule() -> None:
    film = 95 * 60
    clip = 17 * 60
    assert length_problem(clip, copy_seconds=film, runtime_minutes=95) == (
        "78 minutes shorter than the copy you have"
    )
    assert length_problem(clip, copy_seconds=None, runtime_minutes=95) == (
        "78 minutes shorter than its running time"
    )
    # a PAL speed-up (4%), a minute of credits, TMDB's rounding: never refused
    assert length_problem(film * 0.96, copy_seconds=film, runtime_minutes=95) is None
    assert length_problem(film - 60, copy_seconds=film, runtime_minutes=95) is None
    assert length_problem(88 * 60, copy_seconds=None, runtime_minutes=95) is None
    # nothing to compare with, or no length read: never refused
    assert length_problem(clip, copy_seconds=None, runtime_minutes=None) is None
    assert length_problem(None, copy_seconds=film, runtime_minutes=95) is None
    # an episode a few minutes short of a 22-minute one: under two minutes is never a cut
    assert length_problem(21 * 60, copy_seconds=22 * 60, runtime_minutes=None) is None


@pytest.mark.parametrize(
    ("actual", "claimed", "want"),
    [
        (720, 1080, "the picture is 720p, not 1080p"),
        (1080, 2160, "the picture is 1080p, not 2160p"),
        (480, 720, "the picture is 480p, not 720p"),
        (1080, 1080, None),
        (2160, 1080, None),  # (bigger than it says: fine)
        (480, 576, None),  # (both standard definition)
        (None, 1080, None),  # unreadable, or not said: nothing to go by
        (720, None, None),
    ],
)
def test_the_picture_rule(actual: int | None, claimed: int | None, want: str | None) -> None:
    assert picture_problem(actual, claimed) == want


def test_a_scope_film_is_still_1080p() -> None:
    wide = MediaInfo("mkv", width=1920, height=800, audio_languages=["eng"], duration_seconds=6000)
    assert copy_problem(wide, allowed=["en"], claimed_resolution=1080) is None
    small = MediaInfo("mkv", width=1280, height=536, audio_languages=["eng"], duration_seconds=6000)
    assert copy_problem(small, allowed=["en"], claimed_resolution=1080) == (
        "the picture is 720p, not 1080p"
    )


def test_an_episodes_listed_running_time_only_refuses_a_clip() -> None:
    # a 42-minute episode TMDB lists as 60: fine; a 5-minute clip of it: refused
    ep = MediaInfo("mkv", audio_languages=["eng"], duration_seconds=42 * 60)
    assert copy_problem(ep, allowed=["en"], runtime_minutes=60, episode=True) is None
    assert copy_problem(ep, allowed=["en"], runtime_minutes=60) is not None  # (a film: would be)
    clip = MediaInfo("mkv", audio_languages=["eng"], duration_seconds=5 * 60)
    assert copy_problem(clip, allowed=["en"], runtime_minutes=60, episode=True) == (
        "55 minutes shorter than its running time"
    )


def test_an_unreadable_file_is_never_refused() -> None:
    assert copy_problem(None, allowed=["en"], copy_seconds=5000, runtime_minutes=95) is None
    info = MediaInfo("mkv", audio_languages=["eng"], duration_seconds=95 * 60)
    assert copy_problem(info, allowed=["en"], runtime_minutes=95) is None


# ---- a refused copy, end to end ---------------------------------------------------------------

DUNE = "Dune.2021.1080p.WEB-DL.DDP5.1.H.264-FLUX"
KB = 1024


@pytest.fixture
def made(tmp_path: Path) -> Made:
    return make_torrent(tmp_path / "seedroot", DUNE, {f"{DUNE}.mkv": 300 * KB})


@pytest.fixture
async def seed(made: Made) -> AsyncIterator[BuiltinClient]:
    s = await seeder(made)
    yield s
    await s.stop()


@pytest.fixture(autouse=True)
def fast(server: Running) -> None:
    server.app.state.downloads.poll_interval = 0.1
    server.app.state.library.sweep_interval = 0.2


async def _download(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient
) -> tuple[dict[str, Any], dict[str, Any]]:
    await _indexer(c, fakes, "one", [Item(DUNE, magnet=made.magnet, infohash=made.info_hash,
                                         size=2_000_000_000, category=2040)])  # fmt: skip
    t = await _movie(c)
    res = (await c.get("/releases", params={"title_id": t["id"]})).json()
    [rel] = [x for x in res["releases"] if x["candidate"]["title"] == DUNE]
    assert (await c.post("/grabs", json={"release_id": rel["release_id"]})).status_code == 201
    engine = next(x for x in server.app.state.downloads.clients.values()
                  if isinstance(x, BuiltinClient))  # fmt: skip

    async def done() -> bool:
        with contextlib.suppress(DownloadClientError):
            engine.connect_peer(made.info_hash, "127.0.0.1", seed.listen_port or 0)
        imports = (await c.get("/imports")).json()
        return bool(imports) and imports[0]["status"] in ("imported", "skipped")

    await until(done, within=90)
    return t, (await c.get("/imports")).json()[0]


async def test_a_spanish_dub_of_an_english_film_isnt_imported(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    dub = MediaInfo("mkv", width=1920, height=800, audio_languages=["spa"],
                    duration_seconds=155 * 60)  # fmt: skip
    monkeypatch.setattr(library_service, "probe", lambda _path: dub)
    t, imp = await _download(c, fakes, server, made, seed)
    assert imp["status"] == "skipped"
    assert "audio is Spanish" in (imp["error"] or "")
    assert (await c.get(f"/titles/{t['id']}/files")).json() == []
    # wanted again, searched again soon; the release blocked
    w = (await c.get(f"/titles/{t['id']}")).json()["wanted"][0]
    assert w["state"] == "missing" and w["next_search_at"] is None
    blocked = (await c.get("/blocklist")).json()
    assert [b["release_title"] for b in blocked] == [DUNE]
    # said in Activity as what it is, not "needs attention"
    events = (await c.get("/activity", params={"limit": 50})).json()["items"]
    said = [e["message"] for e in events if e.get("action") == "refused"]
    assert said and "Searching for another copy" in said[0]


async def test_a_17_minute_clip_isnt_imported(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    clip = MediaInfo("mkv", width=1920, height=800, audio_languages=["eng"],
                     duration_seconds=17 * 60)  # fmt: skip
    monkeypatch.setattr(library_service, "probe", lambda _path: clip)
    _t, imp = await _download(c, fakes, server, made, seed)
    assert imp["status"] == "skipped"
    assert "minutes shorter than its running time" in (imp["error"] or "")


async def test_a_720p_picture_sold_as_1080p_isnt_imported(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    fake = MediaInfo("mkv", width=1280, height=536, audio_languages=["eng"],
                     duration_seconds=155 * 60)  # fmt: skip
    monkeypatch.setattr(library_service, "probe", lambda _path: fake)
    _t, imp = await _download(c, fakes, server, made, seed)
    assert imp["status"] == "skipped"
    assert "the picture is 720p, not 1080p" in (imp["error"] or "")


async def test_the_right_copy_is_imported(
    c: httpx.AsyncClient, fakes: Fakes, server: Running, made: Made, seed: BuiltinClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    good = MediaInfo("mkv", width=1920, height=800, audio_languages=["eng", "spa"],
                     duration_seconds=155 * 60)  # fmt: skip
    monkeypatch.setattr(library_service, "probe", lambda _path: good)
    t, imp = await _download(c, fakes, server, made, seed)
    assert imp["status"] == "imported"
    assert len((await c.get(f"/titles/{t['id']}/files")).json()) == 1


async def test_episodes_keep_tmdbs_running_time(c: httpx.AsyncClient, fakes: Fakes) -> None:
    for eps in fakes.tmdb.seasons.values():
        for e in eps:
            e["runtime"] = 50 + e["episode_number"]
    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    t = (await c.post("/titles", json=body)).json()
    seasons = (await c.get(f"/titles/{t['id']}/episodes")).json()
    first = next(s for s in seasons if s["number"] == 1)["episodes"]
    assert [e["runtime"] for e in first][:3] == [51, 52, 53]
