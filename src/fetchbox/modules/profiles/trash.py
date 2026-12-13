"""TRaSH Guides (trash-guides.info): its custom formats, groups and quality profiles, as
Fetchbox's release scoring uses them (Download rules > Release scoring).

TRaSH Guides publishes Radarr's and Sonarr's custom formats as JSON (MIT licence): each
with rules (words in the name, release group, source, resolution, ...) and recommended
scores, grouped ("[Audio] Audio Formats"), and quality profiles naming the formats and
scores they use. Fetchbox ships a snapshot of them (``data/trash_guides.json.gz``, made by
``scripts/trash_snapshot.py``) and can read the newest from GitHub (Update now): kept in
the data folder.

A format is converted to Fetchbox's conditions (formats.py, matched as Radarr and Sonarr
match them): Radarr's for movies, Sonarr's for TV. One with a rule Fetchbox can't read is
left out (``supported`` false), never guessed at. The same converter takes a format pasted
as JSON (Radarr's or Sonarr's export, or TRaSH's file)."""

from __future__ import annotations

import gzip
import io
import json
import re
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog
from pydantic import ValidationError

from fetchbox.modules.profiles.formats import (
    Condition,
    FormatSpec,
    PatternCondition,
    SizeCondition,
    ValueCondition,
)

log = structlog.get_logger(__name__)
BUNDLED = Path(__file__).resolve().parents[2] / "data" / "trash_guides.json.gz"
FILE = "trash_guides.json.gz"  # in the data folder, once updated
TARBALL = "https://codeload.github.com/TRaSH-Guides/Guides/tar.gz/refs/heads/master"
PREFIX = "trash:"  # a TRaSH format's id in a quality list's scores ("trash:<trash_id>")
CUSTOM = "custom:"  # one pasted as JSON ("custom:<n>")
APPS = {"movie": "radarr", "series": "sonarr"}

# Radarr's and Sonarr's numbers for what a rule matches, as Fetchbox names them
SOURCES = {
    "radarr": {1: ["cam"], 2: ["telesync"], 3: ["telecine"], 4: ["workprint"], 5: ["dvd"],
               6: ["sdtv", "hdtv"], 7: ["webdl"], 8: ["webrip"], 9: ["bluray"]},
    # (Sonarr's Bluray is an encode, BlurayRaw a remux; TelevisionRaw raw HD)
    "sonarr": {1: ["sdtv", "hdtv"], 2: ["tv_raw"], 3: ["webdl"], 4: ["webrip"], 5: ["dvd"],
               6: ["bluray_encode"], 7: ["bluray_raw"]},
}  # fmt: skip
MODIFIERS = {3: "rawhd", 4: "brdisk", 5: "remux"}  # Radarr's (1, 2: regional, screener)
MODIFIER_SOURCES = {1: "regional", 2: "screener"}
LANGUAGES = {
    1: "en", 2: "fr", 3: "es", 4: "de", 5: "it", 6: "da", 7: "nl", 8: "ja", 9: "is",
    10: "zh", 11: "ru", 12: "pl", 13: "vi", 14: "sv", 15: "no", 16: "fi", 17: "tr",
    18: "pt", 19: "nl", 20: "el", 21: "ko", 22: "hu", 23: "he", 24: "lt", 25: "cs",
    26: "hi", 27: "ro", 28: "th", 29: "bg", 30: "pt", 31: "ar", 32: "uk", 33: "fa",
    34: "bn", 35: "sk", 36: "lv", 37: "es", 38: "ca", 39: "hr", 40: "sr", 41: "bs",
    42: "et", 43: "ta", 44: "id", 45: "te", 46: "mk", 47: "sl", 48: "ml", 49: "kn",
    50: "sq", 51: "af", 52: "mr", 53: "tl", 54: "ur",
    -2: "original",
}  # fmt: skip
FLAGS = {
    "radarr": {1: "freeleech", 2: "halfleech", 4: "doubleupload", 32: "internal", 128: "scene"},
    "sonarr": {1: "freeleech", 2: "halfleech", 4: "doubleupload", 8: "internal", 16: "scene",
               128: "nuked"},
}  # fmt: skip
RELEASE_TYPES = {1: "single_episode", 2: "multi_episode", 3: "season_pack"}
RESOLUTIONS = {360, 480, 576, 720, 1080, 2160}


class Unsupported(ValueError):
    """A rule Fetchbox can't read."""


def _value(spec: dict[str, Any]) -> Any:
    f = spec.get("fields")
    if isinstance(f, dict):
        return f.get("value")
    if isinstance(f, list):  # (Radarr's own export: [{"name": "value", "value": ...}])
        return next((x.get("value") for x in f if x.get("name") == "value"), None)
    return None


def _field(spec: dict[str, Any], name: str) -> Any:
    f = spec.get("fields")
    if isinstance(f, dict):
        return f.get(name)
    if isinstance(f, list):
        return next((x.get("value") for x in f if x.get("name") == name), None)
    return None


def condition(spec: dict[str, Any], app: str) -> Condition:
    """One of a format's rules (a "specification") as Fetchbox's condition."""
    kind = str(spec.get("implementation") or "")
    base: dict[str, Any] = {
        "name": str(spec.get("name") or "")[:100] or None,
        "negate": bool(spec.get("negate")),
        "required": bool(spec.get("required")),
    }
    v = _value(spec)
    if kind in ("ReleaseTitleSpecification", "ReleaseGroupSpecification", "EditionSpecification"):
        if not isinstance(v, str) or not v:
            raise Unsupported(f"{kind} without a pattern")
        t = {"ReleaseTitleSpecification": "release_title",
             "ReleaseGroupSpecification": "release_group",
             "EditionSpecification": "edition"}[kind]  # fmt: skip
        return PatternCondition(type=t, pattern=v, **base)
    if kind == "SourceSpecification":
        values = SOURCES.get(app, {}).get(int(v)) if isinstance(v, int | str) else None
        if not values:
            raise Unsupported(f"source {v}")
        return ValueCondition(type="source", values=list(values), **base)
    if kind == "QualityModifierSpecification":
        n = int(v) if isinstance(v, int | str) else -1
        if n in MODIFIERS:
            return ValueCondition(type="modifier", values=[MODIFIERS[n]], **base)
        if n in MODIFIER_SOURCES:
            return ValueCondition(type="source", values=[MODIFIER_SOURCES[n]], **base)
        raise Unsupported(f"quality modifier {v}")
    if kind == "ResolutionSpecification":
        n = int(v) if isinstance(v, int | str) else -1
        if n not in RESOLUTIONS:
            raise Unsupported(f"resolution {v}")
        return ValueCondition(type="resolution", values=[n], **base)
    if kind == "LanguageSpecification":
        lang = LANGUAGES.get(int(v)) if isinstance(v, int | str) else None
        if lang is None:
            raise Unsupported(f"language {v}")
        if _field(spec, "exceptLanguage"):  # (any language but this one)
            base["negate"] = not base["negate"]
        return ValueCondition(type="language", values=[lang], **base)
    if kind == "IndexerFlagSpecification":
        flag = FLAGS.get(app, {}).get(int(v)) if isinstance(v, int | str) else None
        if flag is None:
            raise Unsupported(f"indexer flag {v}")
        return ValueCondition(type="indexer_flag", values=[flag], **base)
    if kind == "ReleaseTypeSpecification":
        rt = RELEASE_TYPES.get(int(v)) if isinstance(v, int | str) else None
        if rt is None:
            raise Unsupported(f"release type {v}")
        return ValueCondition(type="release_type", values=[rt], **base)
    if kind == "SizeSpecification":  # (GB)
        lo, hi = _field(spec, "min"), _field(spec, "max")
        return SizeCondition(
            type="size",
            min_mb=float(lo) * 1000 if lo else None,
            max_mb=float(hi) * 1000 if hi else None,
            **base,
        )
    raise Unsupported(kind or "a rule without a kind")


@dataclass(frozen=True)
class Format:
    """A TRaSH (or pasted) format, converted."""

    id: str  # trash_id
    name: str
    scores: dict[str, int]  # TRaSH's, by score set ("default", "sqp-1-1080p", ...)
    conditions: tuple[Condition, ...]
    supported: bool = True
    problem: str = ""

    def score(self, score_set: str = "default") -> int:
        return int(self.scores.get(score_set, self.scores.get("default", 0)))

    def spec(self, prefix: str = PREFIX) -> FormatSpec:
        return FormatSpec(id=f"{prefix}{self.id}", name=self.name, conditions=self.conditions)


def convert(raw: dict[str, Any], app: str) -> Format:
    """A format as TRaSH (or Radarr's or Sonarr's export) writes it."""
    name = str(raw.get("name") or "").strip()[:100] or "Unnamed"
    tid = str(raw.get("trash_id") or "")
    scores = {str(k): int(v) for k, v in (raw.get("trash_scores") or {}).items()
              if isinstance(v, int | float)}  # fmt: skip
    if "default" not in scores and isinstance(raw.get("score"), int | float):
        scores["default"] = int(raw["score"])
    conds: list[Condition] = []
    try:
        specs = raw.get("specifications")
        if not isinstance(specs, list) or not specs:
            raise Unsupported("no rules")
        for s in specs:
            if not isinstance(s, dict):
                raise Unsupported("a rule that isn't one")
            try:
                conds.append(condition(s, app))
            except ValidationError as exc:  # (its pattern, a value: said plainly, with its rule)
                why = str(exc.errors()[0].get("msg") or "").removeprefix("Value error, ")
                raise Unsupported(f"{s.get('name') or 'a rule'}: {why}") from None
    except (Unsupported, ValueError, TypeError) as exc:
        problem = str(exc).splitlines()[0][:200]
        return Format(tid, name, scores, (), supported=False, problem=problem)
    return Format(tid, name, scores, tuple(conds))


def _plain(html: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


@dataclass(frozen=True)
class Group:
    id: str
    name: str  # without TRaSH's "[Audio] " prefix
    section: str  # "Audio", "Unwanted", ...
    description: str
    default: bool  # TRaSH recommends it for the profiles it lists
    profiles: frozenset[str]  # the quality profiles (trash ids) it's for
    formats: tuple[tuple[str, bool, bool], ...]  # (trash id, required, on by default)


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    description: str
    score_set: str
    min_score: int
    until_score: int
    min_upgrade: int
    formats: tuple[str, ...]  # its own formats (trash ids)
    group: int  # TRaSH's ordering (1: the standard ones first)


@dataclass
class App:
    formats: dict[str, Format] = field(default_factory=dict)
    groups: list[Group] = field(default_factory=list)
    profiles: list[Profile] = field(default_factory=list)

    def profile(self, pid: str) -> Profile | None:
        return next((p for p in self.profiles if p.id == pid), None)

    def groups_for(self, pid: str) -> list[Group]:
        return [g for g in self.groups if pid in g.profiles]


@dataclass
class Guides:
    """The snapshot read: Radarr's and Sonarr's formats, groups and profiles."""

    apps: dict[str, App] = field(default_factory=dict)
    updated: str = ""  # when TRaSH's files were read (ISO date)
    source: str = "bundled"  # bundled, or updated (from GitHub)

    def app(self, kind: str) -> App:
        return self.apps.get(APPS.get(kind, ""), App())


def build(files: dict[str, Any], updated: str) -> dict[str, Any]:
    """The snapshot (JSON) from TRaSH's files: {"radarr/cf/hdr.json": {...}, ...}."""
    out: dict[str, Any] = {"updated": updated}
    for app in ("radarr", "sonarr"):
        keep = ("name", "trash_scores", "specifications")
        cfs = {d["trash_id"]: {k: d[k] for k in keep if k in d}
               for p, d in files.items()
               if p.startswith(f"{app}/cf/") and d.get("trash_id")}  # fmt: skip
        groups = []
        for p, d in sorted(files.items()):
            if not p.startswith(f"{app}/cf-groups/") or not d.get("trash_id"):
                continue
            groups.append({
                "id": d["trash_id"], "name": d.get("name") or "",
                "description": d.get("trash_description") or "",
                "default": str(d.get("default")).lower() == "true",
                "profiles": sorted(
                    ((d.get("quality_profiles") or {}).get("include") or {}).values()),
                "formats": [[c["trash_id"], bool(c.get("required")), bool(c.get("default"))]
                            for c in d.get("custom_formats") or [] if c.get("trash_id")],
            })  # fmt: skip
        profiles = []
        for p, d in sorted(files.items()):
            if not p.startswith(f"{app}/quality-profiles/") or not d.get("trash_id"):
                continue
            if d.get("visible") is False or not d.get("formatItems"):
                continue  # (TRaSH's own test profiles)
            profiles.append({
                "id": d["trash_id"], "name": d.get("name") or "",
                "description": d.get("trash_description") or "",
                "score_set": d.get("trash_score_set") or "default",
                "min": int(d.get("minFormatScore") or 0),
                "until": int(d.get("cutoffFormatScore") or 0),
                "min_upgrade": int(d.get("minUpgradeFormatScore") or 1),
                "formats": list((d.get("formatItems") or {}).values()),
                "group": int(d.get("group") or 99),
            })  # fmt: skip
        out[app] = {"formats": cfs, "groups": groups, "profiles": profiles}
    return out


def from_tarball(data: bytes, updated: str) -> dict[str, Any]:
    """The snapshot from GitHub's tarball of TRaSH's repository (docs/json only)."""
    files: dict[str, Any] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar:
            if not m.isfile() or "/docs/json/" not in m.name or not m.name.endswith(".json"):
                continue
            rel = m.name.split("/docs/json/", 1)[1]
            if rel.split("/", 1)[0] not in ("radarr", "sonarr") or m.size > 2_000_000:
                continue
            fh = tar.extractfile(m)
            if fh is None:
                continue
            try:
                files[rel] = json.loads(fh.read().decode("utf-8"))
            except ValueError:
                continue
    snap = build(files, updated)
    if not snap["radarr"]["formats"] or not snap["sonarr"]["formats"]:
        raise ValueError("TRaSH Guides' files weren't where they were expected")
    return snap


def parse(snap: dict[str, Any], source: str) -> Guides:
    g = Guides(updated=str(snap.get("updated") or ""), source=source)
    for app in ("radarr", "sonarr"):
        a = snap.get(app) or {}
        out = App()
        for tid, raw in (a.get("formats") or {}).items():
            out.formats[tid] = convert({**raw, "trash_id": tid}, app)
        for d in a.get("groups") or []:
            m = re.match(r"^\[([^\]]+)\]\s*(.*)$", d["name"])
            section, name = (m.group(1), m.group(2)) if m else ("", d["name"])
            out.groups.append(Group(
                id=d["id"], name=name, section=section, description=_plain(d["description"]),
                default=bool(d["default"]), profiles=frozenset(d["profiles"]),
                formats=tuple((f[0], bool(f[1]), bool(f[2])) for f in d["formats"]),
            ))  # fmt: skip
        for d in a.get("profiles") or []:
            out.profiles.append(Profile(
                id=d["id"], name=d["name"], description=_plain(d["description"]),
                score_set=d["score_set"], min_score=d["min"], until_score=d["until"],
                min_upgrade=d["min_upgrade"], formats=tuple(d["formats"]), group=d["group"],
            ))  # fmt: skip
        out.profiles.sort(key=lambda p: (p.group, p.name))
        g.apps[app] = out
    return g


class Store:
    """The snapshot in use: the data folder's (updated) else the bundled one; read once."""

    def __init__(self) -> None:
        self.data_dir: Path | None = None
        self._guides: Guides | None = None

    def reset(self) -> None:
        """Read again (another data folder: a test's, a restart's)."""
        self._guides = None

    def guides(self) -> Guides:
        if self._guides is None:
            self._guides = self._load()
        return self._guides

    def _load(self) -> Guides:
        mine = self.data_dir / FILE if self.data_dir else None
        for path, source in ((mine, "updated"), (BUNDLED, "bundled")):
            if path is None or not path.is_file():
                continue
            try:
                return parse(json.loads(gzip.decompress(path.read_bytes())), source)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                log.warning("trash.unreadable", path=str(path), error=repr(exc))
        return Guides()

    async def update(self, transport: Any = None) -> Guides:
        """Read TRaSH Guides' newest files from GitHub, and keep them."""
        import asyncio

        import httpx

        async with httpx.AsyncClient(timeout=120, follow_redirects=True,
                                     transport=transport) as http:  # fmt: skip
            r = await http.get(TARBALL)
            r.raise_for_status()
            data = r.content
        snap = await asyncio.to_thread(from_tarball, data, time.strftime("%Y-%m-%d"))
        if self.data_dir is not None:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.data_dir / (FILE + ".part")
            tmp.write_bytes(gzip.compress(json.dumps(snap).encode()))
            tmp.replace(self.data_dir / FILE)
        self._guides = parse(snap, "updated")
        return self._guides


STORE = Store()
