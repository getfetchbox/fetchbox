"""Release scoring (Download rules, TRaSH Guides): TRaSH's formats converted and matched as
Radarr and Sonarr match them, the bundled snapshot, presets and their groups, your own
scores and pasted formats, how it fits the quality lists and Prefer words, a file you have
scored as things are now, the API, and reading TRaSH's newest files."""

from __future__ import annotations

import gzip
import io
import json
import tarfile
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from fetchbox.modules.profiles import trash
from fetchbox.modules.profiles.formats import FormatSpec, ReleaseInfo, format_matches, score_release
from fetchbox.modules.profiles.profile import ProfileSpec
from fetchbox.modules.profiles.scoring import included, resolve, scored
from fetchbox.modules.profiles.trash import STORE, convert
from fetchbox.modules.releases.decision import (
    Candidate,
    DecisionContext,
    Existing,
    Target,
    decide,
)
from fetchbox.modules.releases.parser import parse_release
from fetchbox.modules.system.config import RulesConfig, Scoring
from tests.conftest import Running
from tests.pipeline import STANDARD_HD


@pytest.fixture(autouse=True)
def _bundled() -> Iterator[None]:
    """Each test reads the bundled snapshot (not one another test updated)."""
    old = STORE.data_dir
    STORE.data_dir = None
    STORE.reset()
    yield
    STORE.data_dir = old
    STORE.reset()


def spec(impl: str, value: Any, *, negate: bool = False, required: bool = False,
         **fields: Any) -> dict[str, Any]:  # fmt: skip
    return {"name": impl, "implementation": impl, "negate": negate, "required": required,
            "fields": {"value": value, **fields}}  # fmt: skip


def matches(fmt: trash.Format, title: str, **info: Any) -> bool:
    return format_matches(fmt.conditions, ReleaseInfo(parse_release(title), **info))


# ---- converting --------------------------------------------------------------------------------


def test_every_kind_of_rule() -> None:
    # TRaSH's DD+ ATMOS: required words, and required words that mustn't be there
    atmos = convert({"name": "DD+ ATMOS", "trash_scores": {"default": 3000}, "specifications": [
        spec("ReleaseTitleSpecification", r"\bDD[P+]|\b(e[-_. ]?ac-?3)\b", required=True),
        spec("ReleaseTitleSpecification", r"\b(ATMOS|DDPA)(\b|\d)", required=True),
        spec("ReleaseTitleSpecification", r"True[ .-]?HD", negate=True, required=True),
    ]}, "radarr")  # fmt: skip
    assert atmos.supported and atmos.score() == 3000
    assert matches(atmos, "Dune.2021.1080p.WEB-DL.DDP5.1.Atmos.H.264-FLUX")
    assert not matches(atmos, "Dune.2021.1080p.BluRay.TrueHD.Atmos.7.1-GRP")
    assert not matches(atmos, "Dune.2021.1080p.WEB-DL.DDP5.1.H.264-FLUX")
    # a .NET look-behind of any length (Python's re refuses it; TRaSH's Upscaled has one)
    upscaled = convert({"name": "Upscaled", "specifications": [
        spec("ReleaseTitleSpecification", r"(?<=\b[12]\d{3}\b).*\b(AI[ ._-]?Upscale)\b")]},
        "radarr")  # fmt: skip
    assert upscaled.supported and matches(upscaled, "Dune.2021.AI.Upscale.2160p.WEB-DL-GRP")
    # x265 (HD): x265, but not at 2160p (a negated, required resolution)
    x265 = convert({"name": "x265 (HD)", "specifications": [
        spec("ReleaseTitleSpecification", r"[xh][ ._-]?265|\bHEVC(\b|\d)", required=True),
        spec("ResolutionSpecification", 2160, negate=True, required=True)]}, "radarr")  # fmt: skip
    assert matches(x265, "Dune.2021.1080p.WEBRip.x265-YTS")
    assert not matches(x265, "Dune.2021.2160p.WEB-DL.x265-FLUX")
    # a release group, a source, Remux, a language, an indexer flag, a size
    group = convert({"name": "FLUX", "specifications": [
        spec("ReleaseGroupSpecification", "^(FLUX)$")]}, "radarr")  # fmt: skip
    assert matches(group, "Dune.2021.1080p.WEB-DL-FLUX")
    assert not matches(group, "Dune.2021.1080p.WEB-DL-FLUXX")
    web = convert({"name": "WEB", "specifications": [spec("SourceSpecification", 7)]}, "radarr")
    assert matches(web, "Dune.2021.1080p.WEB-DL-FLUX")
    remux = convert({"name": "Remux", "specifications": [
        spec("QualityModifierSpecification", 5)]}, "radarr")  # fmt: skip
    assert matches(remux, "Dune.2021.1080p.BluRay.REMUX.AVC-GRP")
    german = convert({"name": "German", "specifications": [
        spec("LanguageSpecification", 4)]}, "radarr")  # fmt: skip
    assert matches(german, "Dune.2021.German.1080p.WEB-DL-GRP")
    free = convert({"name": "FL", "specifications": [
        spec("IndexerFlagSpecification", 1)]}, "radarr")  # fmt: skip
    assert matches(free, "Dune.2021.1080p.WEB-DL-GRP", indexer_flags=frozenset({"freeleech"}))
    big = convert({"name": "Big", "specifications": [
        {"implementation": "SizeSpecification", "negate": False, "required": False,
         "fields": {"min": 10, "max": 100}}]}, "radarr")  # fmt: skip
    assert matches(big, "Dune.2021.2160p.WEB-DL-GRP", size=20_000_000_000)
    assert not matches(big, "Dune.2021.2160p.WEB-DL-GRP", size=2_000_000_000)


def test_sonarrs_numbers_and_rules() -> None:
    pack = convert({"name": "Season Pack", "specifications": [
        spec("ReleaseTypeSpecification", 3)]}, "sonarr")  # fmt: skip
    assert matches(pack, "The.Bear.S03.1080p.HULU.WEB-DL.DDP5.1.H.264-NTb")
    assert not matches(pack, "The.Bear.S03E01.1080p.HULU.WEB-DL.DDP5.1.H.264-NTb")
    single = convert({"name": "Single", "specifications": [
        spec("ReleaseTypeSpecification", 1)]}, "sonarr")  # fmt: skip
    assert matches(single, "The.Bear.S03E01.1080p.WEB-DL-NTb")
    # Sonarr's Bluray is an encode, BlurayRaw a remux
    encode = convert({"name": "Bluray", "specifications": [spec("SourceSpecification", 6)]},
                     "sonarr")  # fmt: skip
    raw = convert({"name": "Raw", "specifications": [spec("SourceSpecification", 7)]}, "sonarr")
    assert matches(encode, "Show.S01E01.1080p.BluRay.x264-GRP")
    assert not matches(encode, "Show.S01E01.1080p.BluRay.REMUX.AVC-GRP")
    assert matches(raw, "Show.S01E01.1080p.BluRay.REMUX.AVC-GRP")
    # the original language: a release that states none is in it; except-this-language
    original = convert({"name": "Original", "specifications": [
        spec("LanguageSpecification", -2)]}, "sonarr")  # fmt: skip
    assert matches(original, "Show.S01E01.1080p.WEB-DL-GRP", original_language="ja")
    assert not matches(original, "Show.S01E01.German.1080p.WEB-DL-GRP", original_language="ja")
    not_en = convert({"name": "Not English", "specifications": [
        spec("LanguageSpecification", 1, exceptLanguage=True)]}, "sonarr")  # fmt: skip
    assert matches(not_en, "Show.S01E01.German.1080p.WEB-DL-GRP")


def test_radarrs_own_export_and_what_cant_be_read() -> None:
    # Radarr's export: fields as a list of {name, value}; no trash_scores
    exported = convert({"name": "AMZN", "includeCustomFormatWhenRenaming": False,
                        "specifications": [{"name": "AMZN", "implementation":
                                            "ReleaseTitleSpecification", "negate": False,
                                            "required": True,
                                            "fields": [{"name": "value",
                                                        "value": r"\b(amzn|amazon)\b"}]}]},
                       "radarr")  # fmt: skip
    assert exported.supported and exported.score() == 0
    assert matches(exported, "Dune.2021.1080p.AMZN.WEB-DL-FLUX")
    for raw, why in (
        ({"name": "X", "specifications": []}, "no rules"),
        ({"name": "X", "specifications": [spec("WhoKnowsSpecification", 1)]},
         "WhoKnowsSpecification"),
        ({"name": "X", "specifications": [spec("ResolutionSpecification", 540)]}, "resolution"),
        ({"name": "X", "specifications": [spec("ReleaseTitleSpecification", "(")]},
         "ReleaseTitleSpecification: invalid regular expression"),
    ):  # fmt: skip
        f = convert(raw, "radarr")
        assert not f.supported and why in f.problem and f.conditions == ()


def test_the_bundled_snapshot() -> None:
    g = STORE.guides()
    assert g.source == "bundled" and g.updated
    for kind, app in (("movie", "radarr"), ("series", "sonarr")):
        a = g.app(kind)
        assert len(a.formats) > 200 and all(f.supported for f in a.formats.values())
        assert any(p.name.startswith("WEB") for p in a.profiles) and a.groups
        assert a is g.apps[app]
    assert trash.BUNDLED.with_name("TRASH_GUIDES_LICENSE").is_file()


# ---- presets, their groups, your own scores ----------------------------------------------------


def preset(name: str, kind: str = "movie") -> str:
    return next(p.id for p in STORE.guides().app(kind).profiles if p.name == name)


def test_off_by_default() -> None:
    assert not Scoring().on and resolve(Scoring(), "movie") is None
    assert resolve(Scoring(preset=preset("WEB 1080p")), "music") is None  # (movies and TV)
    assert RulesConfig().movie.scoring == Scoring()


def test_a_preset_its_groups_and_your_scores() -> None:
    web = preset("WEB 1080p")
    app = STORE.guides().app("movie")
    prof = app.profile(web)
    assert prof is not None
    base = included(Scoring(preset=web), "movie")
    # its own formats, at its scores
    assert all(f"trash:{fid}" in base for fid in prof.formats)
    # and its groups' that TRaSH recommends (Unwanted Formats: LQ among them)
    unwanted = next(g for g in app.groups_for(web) if g.name == "Unwanted Formats")
    lq = next(fid for fid, _, _ in unwanted.formats if app.formats[fid].name == "LQ")
    assert base[f"trash:{lq}"] == -10000
    # switched off: gone
    assert f"trash:{lq}" not in included(Scoring(preset=web, groups={unwanted.id: False}),
                                         "movie")  # fmt: skip
    # your own: a score changed, a format added
    atmos = next(f for f in app.formats.values() if f.name == "DD+ ATMOS")
    r = resolve(Scoring(preset=web, scores={f"trash:{lq}": -5, f"trash:{atmos.id}": 77}),
                "movie")  # fmt: skip
    assert r is not None and r.scores[f"trash:{lq}"] == -5 and r.scores[f"trash:{atmos.id}"] == 77
    assert r.min_score == prof.min_score and r.until_score is None  # (upgrades: off)
    up = resolve(Scoring(preset=web, upgrade_until=True), "movie")
    assert up is not None and up.until_score == prof.until_score
    mine = resolve(Scoring(preset=web, upgrade_until=True, until_score=500, min_score=10), "movie")
    assert mine is not None and (mine.until_score, mine.min_score) == (500, 10)


def test_pasted_formats() -> None:
    good = {"name": "Mine", "trash_scores": {"default": 42}, "specifications": [
        spec("ReleaseTitleSpecification", r"\bMINE\b")]}  # fmt: skip
    bad = {"name": "Broken", "specifications": [spec("WhatSpecification", 1)]}
    r = resolve(Scoring(custom=[good, bad]), "movie")  # (no preset: still on)
    assert r is not None and r.scores == {"custom:0": 42}
    assert r.unread == ["Broken: WhatSpecification"]
    r = resolve(Scoring(custom=[good], scores={"custom:0": 9}), "movie")
    assert r is not None and r.scores["custom:0"] == 9


# ---- with the quality list, Prefer words and Fetchbox's own formats --------------------------


HD = ProfileSpec.model_validate({**STANDARD_HD, "format_scores": {}})


def builtin() -> list[FormatSpec]:
    from pydantic import TypeAdapter

    from fetchbox.modules.profiles.defaults import FORMATS
    from fetchbox.modules.profiles.formats import Condition

    conds: TypeAdapter[list[Condition]] = TypeAdapter(list[Condition])
    return [FormatSpec(k, f["name"], tuple(conds.validate_python(f["conditions"])),
                       f["default_score"]) for k, f in FORMATS.items()]  # fmt: skip


def rules(**scoring: Any) -> RulesConfig:
    r = RulesConfig()
    r.movie.scoring = Scoring(**scoring)
    return r


def test_off_is_as_before() -> None:
    profile, formats = scored(HD, builtin(), RulesConfig(), "movie")
    assert profile == HD and [f.name for f in formats] == [f.name for f in builtin()]


def test_on_the_built_in_formats_step_aside() -> None:
    from fetchbox.modules.releases.rules import compile_rules

    cfg = rules(preset=preset("WEB 1080p"))
    cfg.movie.prefer = ["REPACK"]
    extra, extra_scores = compile_rules(cfg, "movie").formats()
    profile, formats = scored(HD, builtin(), cfg, "movie", extra, extra_scores)
    ids = {f.id for f in formats}
    # (Fetchbox's own Atmos, lossless audio, Dolby Vision, HDR10+ and 3D: TRaSH's count)
    assert not ids & {"atmos", "lossless_audio", "dolby_vision", "hdr10_plus", "three_d"}
    assert {"hardcoded_subs", "rules:0"} <= ids  # (Hardcoded subtitles and Prefer words stay)
    assert profile.min_format_score == 0 and profile.cutoff_format_score is None
    s = score_release(ReleaseInfo(parse_release("Dune.2021.1080p.WEB-DL.DDP5.1.H.264-FLUX")),
                      formats, profile.format_scores)  # fmt: skip
    assert {m.name for m in s.matched} >= {"WEB Tier 01"} and s.total >= 1700


DUNE = Target("movie", ("Dune",), 2021, "en", runtime_minutes=155)
GB = 1_000_000_000


def ctx_for(cfg: RulesConfig) -> DecisionContext:
    profile, formats = scored(HD, builtin(), cfg, "movie")
    return DecisionContext(profile=profile, formats=tuple(formats))


def test_choosing_and_refusing() -> None:
    cx = ctx_for(rules(preset=preset("WEB 1080p")))

    def d(title: str, target: Target = DUNE) -> Any:
        return decide(Candidate(title=title, size=6 * GB, seeders=50), target, cx)

    good = d("Dune.2021.1080p.WEB-DL.DDP5.1.H.264-FLUX")
    plain = d("Dune.2021.1080p.WEB-DL.DDP5.1.H.264-NOBODY")
    lq = d("Dune.2021.1080p.WEBRip.x264-YTS")
    assert good.accepted and plain.accepted and good.format_score > plain.format_score
    assert not lq.accepted and "format_score_too_low" in [r.code for r in lq.rejections]
    # off: the same low-quality group is taken, as before
    off = decide(Candidate(title="Dune.2021.1080p.WEBRip.x264-YTS", size=6 * GB, seeders=50),
                 DUNE, ctx_for(RulesConfig()))  # fmt: skip
    assert off.accepted


def test_a_file_you_have_is_scored_as_things_are_now() -> None:
    cx = ctx_for(rules(preset=preset("WEB 1080p"), upgrade_until=True, until_score=100000))
    name = "Dune.2021.1080p.WEB-DL.DDP5.1.H.264-FLUX"
    # stored when downloaded, before release scoring was on: 0; scored again from its name,
    # it's as good as the same release found again: no upgrade to it
    had = Target("movie", ("Dune",), 2021, "en", runtime_minutes=155,
                 existing=Existing("WEBDL-1080p", format_score=0, name=name))  # fmt: skip
    same = decide(Candidate(title=name, size=6 * GB, seeders=50), had, cx)
    assert "not_an_upgrade" in [r.code for r in same.rejections]
    # without its name, its stored score is all there is (and the same release is better)
    unnamed = Target("movie", ("Dune",), 2021, "en", runtime_minutes=155,
                     existing=Existing("WEBDL-1080p", format_score=0))  # fmt: skip
    assert decide(Candidate(title=name, size=6 * GB, seeders=50), unnamed, cx).accepted


def test_without_keep_upgrading_a_file_at_the_top_stays() -> None:
    cx = ctx_for(rules(preset=preset("WEB 1080p")))  # (keep upgrading: off)
    had = Target("movie", ("Dune",), 2021, "en", runtime_minutes=155,
                 existing=Existing("WEBDL-1080p",
                                   name="Dune.2021.1080p.WEB-DL.H.264-NOBODY"))  # fmt: skip
    better = decide(Candidate(title="Dune.2021.1080p.WEB-DL.DDP5.1.H.264-FLUX", size=6 * GB,
                              seeders=50), had, cx)  # fmt: skip
    assert [r.code for r in better.rejections] == ["cutoff_met"]


# ---- the API ------------------------------------------------------------------------------------


async def test_the_api(client: httpx.AsyncClient) -> None:
    g = (await client.get("/release-scoring/movie")).json()
    assert g["source"] == "bundled" and g["presets"] and g["groups"] and len(g["formats"]) > 200
    web = next(p for p in g["presets"] if p["name"] == "WEB 1080p")
    assert web["standard"] and web["min_score"] == 0
    assert (await client.get("/release-scoring/music")).status_code == 422
    r = (await client.post("/release-scoring/movie/resolve", json={"preset": web["id"]})).json()
    assert r["on"] and r["preset"] == "WEB 1080p" and r["formats"]
    assert all(f["origin"] == "preset" for f in r["formats"])
    lq = next(f for f in r["formats"] if f["name"] == "LQ")
    body = {"preset": web["id"], "scores": {lq["key"]: -1}}
    mine = (await client.post("/release-scoring/movie/resolve", json=body)).json()
    assert next(f for f in mine["formats"] if f["name"] == "LQ") == {**lq, "score": -1,
                                                                    "origin": "yours"}  # fmt: skip
    off = (await client.post("/release-scoring/movie/resolve", json={})).json()
    assert off == {"on": False, "preset": "", "formats": [], "min_score": 0,
                   "until_score": None, "unread": []}  # fmt: skip
    tried = (await client.post("/release-scoring/movie/try", json={
        "scoring": {"preset": web["id"]},
        "titles": ["Dune.2021.1080p.WEB-DL.DDP5.1.H.264-FLUX", "Dune.2021.1080p.WEBRip.x264-YTS"],
    })).json()  # fmt: skip
    assert tried[0]["taken"] and tried[0]["score"] >= 1700
    assert not tried[1]["taken"] and tried[1]["allowed"] and tried[1]["score"] < 0
    mine_format = {"name": "Mine", "specifications": [spec("ReleaseTypeSpecification", 3)]}
    ok = (await client.post("/release-scoring/series/paste", json={"format": mine_format})).json()
    assert ok == {"name": "Mine", "supported": True, "problem": "", "score": 0}
    bad = (
        await client.post("/release-scoring/series/paste", json={"format": {"name": "X"}})
    ).json()
    assert not bad["supported"] and bad["problem"] == "no rules"
    # saved in Download rules, and used: the setting goes with the rest
    r = await client.patch("/system/config", json={"rules": {"movie": {"scoring": {
        "preset": web["id"], "groups": {"x": True}, "upgrade_until": True}}}})  # fmt: skip
    assert r.status_code == 200
    saved = (await client.get("/system/config")).json()["config"]["rules"]["movie"]["scoring"]
    assert saved["preset"] == web["id"] and saved["upgrade_until"] and saved["min_score"] is None


def tarball(files: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, data in files.items():
            raw = json.dumps(data).encode()
            info = tarfile.TarInfo(f"Guides-master/docs/json/{path}")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


async def test_reading_trashs_newest_files(server: Running) -> None:
    cf = {"trash_id": "abc", "name": "Brand new", "trash_scores": {"default": 5},
          "specifications": [spec("ReleaseTitleSpecification", r"\bNEW\b")]}  # fmt: skip
    prof = {"trash_id": "p1", "name": "New profile", "trash_description": "Covers:<br>- WEB",
            "formatItems": {"Brand new": "abc"}, "minFormatScore": 0,
            "cutoffFormatScore": 100, "group": 1}  # fmt: skip
    files = {"radarr/cf/new.json": cf, "sonarr/cf/new.json": cf,
             "radarr/quality-profiles/new.json": prof, "sonarr/quality-profiles/new.json": prof,
             "radarr/cf-groups/g.json": {"trash_id": "g1", "name": "[Extra] Things",
                                         "trash_description": "", "default": "true",
                                         "quality_profiles": {"include": {"New profile": "p1"}},
                                         "custom_formats": [{"name": "Brand new",
                                                             "trash_id": "abc",
                                                             "required": True}]}}  # fmt: skip
    asked: list[str] = []

    def github(r: httpx.Request) -> httpx.Response:
        asked.append(str(r.url))
        return httpx.Response(200, content=tarball(files))

    server.app.state.trash_transport = httpx.MockTransport(github)
    async with server.client() as c:
        g = (await c.post("/release-scoring/update")).json()
        assert asked == [trash.TARBALL]
        assert g["source"] == "updated" and [p["name"] for p in g["presets"]] == ["New profile"]
        assert g["presets"][0]["description"] == "Covers:\n- WEB"
        assert g["groups"][0]["section"] == "Extra" and g["groups"][0]["name"] == "Things"
        # GitHub down: said, and the snapshot in use stays
        server.app.state.trash_transport = httpx.MockTransport(lambda r: httpx.Response(503))
        r = await c.post("/release-scoring/update")
        assert r.status_code == 502
        assert (await c.get("/release-scoring/movie")).json()["presets"][0]["name"] == "New profile"


def test_an_updated_snapshot_is_kept_and_read_again(tmp_path: Any) -> None:
    snap = json.loads(gzip.decompress(trash.BUNDLED.read_bytes()))
    snap["updated"] = "2099-01-01"
    (tmp_path / trash.FILE).write_bytes(gzip.compress(json.dumps(snap).encode()))
    STORE.data_dir = tmp_path
    STORE.reset()
    assert STORE.guides().source == "updated" and STORE.guides().updated == "2099-01-01"
    (tmp_path / trash.FILE).write_bytes(b"not gzip")  # unreadable: the bundled one
    STORE.reset()
    assert STORE.guides().source == "bundled"
