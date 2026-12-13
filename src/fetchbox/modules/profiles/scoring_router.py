"""/release-scoring: Download rules' release scoring (TRaSH Guides) for movies and TV: the
presets, groups and formats to choose from, what a choice scores (before it's saved), a
release name tried against it, a format pasted as JSON, and TRaSH's newest files."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from fetchbox.core.errors import ProblemError
from fetchbox.core.errors import problem_responses as pr
from fetchbox.modules.auth.deps import require
from fetchbox.modules.profiles.formats import ReleaseInfo
from fetchbox.modules.profiles.profile import evaluate
from fetchbox.modules.profiles.scoring import resolve, scored
from fetchbox.modules.profiles.service import ProfilesService, to_spec
from fetchbox.modules.profiles.trash import APPS, CUSTOM, PREFIX, STORE, convert
from fetchbox.modules.releases.parser import parse_release
from fetchbox.modules.releases.rules import compile_rules
from fetchbox.modules.system.config import Scoring

router = APIRouter(prefix="/release-scoring", tags=["release scoring"])
_read = [Depends(require("profiles:read"))]
_write = [Depends(require("profiles:write"))]
Video = Literal["movie", "series"]


class ScoringPresetOut(BaseModel):
    id: str
    name: str
    description: str
    min_score: int
    until_score: int
    standard: bool = Field(description="One of TRaSH's main profiles (else a language's, "
                           "anime's or an advanced one)")  # fmt: skip


class ScoringGroupFormatOut(BaseModel):
    id: str
    name: str
    required: bool
    default: bool


class ScoringGroupOut(BaseModel):
    id: str
    name: str
    section: str = Field(description='"Audio", "Unwanted", "Release Groups", ...')
    description: str
    default: bool
    presets: list[str] = Field(description="The presets it's for (on by default when `default`)")
    formats: list[ScoringGroupFormatOut]


class ScoringFormatOut(BaseModel):
    id: str = Field(description='"trash:<trash_id>"')
    name: str
    score: int = Field(description="TRaSH's recommended (default) score")


class GuidesOut(BaseModel):
    updated: str = Field(description="When TRaSH Guides' files were read")
    source: Literal["bundled", "updated"]
    presets: list[ScoringPresetOut]
    groups: list[ScoringGroupOut]
    formats: list[ScoringFormatOut]


class ScoredFormat(BaseModel):
    key: str = Field(description='"trash:<trash_id>" or "custom:<n>"')
    name: str
    score: int
    origin: Literal["preset", "yours", "pasted"]


class ResolvedOut(BaseModel):
    on: bool
    preset: str
    formats: list[ScoredFormat]
    min_score: int
    until_score: int | None
    unread: list[str] = Field(description="Pasted formats Fetchbox can't read, and why")


class TryIn(BaseModel):
    scoring: Scoring
    titles: list[str] = Field(min_length=1, max_length=20)
    profile_id: str | None = Field(None, description="A quality list (else the type's default)")


class TryOut(BaseModel):
    title: str
    quality: str
    allowed: bool = Field(description="Its quality is on the list")
    score: int
    matched: list[ScoredFormat]
    taken: bool = Field(description="Allowed, and scores at least the minimum")


class PasteIn(BaseModel):
    format: dict[str, Any]


class PasteOut(BaseModel):
    name: str
    supported: bool
    problem: str
    score: int


def _video(kind: str) -> str:
    if kind not in APPS:
        raise ProblemError(404, "Not Found", "release scoring is for movies and TV")
    return kind


STANDARD = {1, 2, 3, 4, 6, 7, 8}  # TRaSH's main (English) profiles' groups


@router.get("/{kind}", response_model=GuidesOut, dependencies=_read, responses=pr(404))
async def guides(kind: Video) -> GuidesOut:
    """The presets (TRaSH's quality profiles), their groups and every format."""
    app = STORE.guides().app(_video(kind))
    g = STORE.guides()
    return GuidesOut(
        updated=g.updated, source=g.source,
        presets=[ScoringPresetOut(id=p.id, name=p.name, description=p.description,
                           min_score=p.min_score, until_score=p.until_score,
                           standard=p.group in STANDARD) for p in app.profiles],
        groups=[ScoringGroupOut(id=x.id, name=x.name, section=x.section, description=x.description,
                         default=x.default, presets=sorted(x.profiles),
                         formats=[ScoringGroupFormatOut(id=f"{PREFIX}{fid}",
                                                 name=app.formats[fid].name if fid in app.formats
                                                 else fid, required=r, default=d)
                                  for fid, r, d in x.formats])
                for x in app.groups],
        formats=sorted((ScoringFormatOut(id=f"{PREFIX}{f.id}", name=f.name, score=f.score())
                        for f in app.formats.values() if f.supported),
                       key=lambda f: f.name.casefold()),
    )  # fmt: skip


def _resolved(sc: Scoring, kind: str) -> ResolvedOut:
    r = resolve(sc, kind)
    if r is None:
        return ResolvedOut(on=False, preset="", formats=[], min_score=0, until_score=None,
                           unread=[])  # fmt: skip
    from fetchbox.modules.profiles.scoring import included

    preset = included(sc, kind)
    names = {f.id: f.name for f in r.formats}
    formats = [
        ScoredFormat(key=k, name=names.get(k, k), score=v,
                     origin="pasted" if k.startswith(CUSTOM)
                     else "yours" if k in sc.scores or k not in preset else "preset")
        for k, v in r.scores.items()
    ]  # fmt: skip
    formats.sort(key=lambda f: (-f.score, f.name.casefold()))
    return ResolvedOut(on=True, preset=r.preset, formats=formats, min_score=r.min_score,
                       until_score=r.until_score, unread=r.unread)  # fmt: skip


@router.post("/{kind}/resolve", response_model=ResolvedOut, dependencies=_read, responses=pr(404))
async def resolve_scoring(kind: Video, body: Scoring) -> ResolvedOut:
    """What these settings score (they needn't be saved): each format and its score."""
    return _resolved(body, _video(kind))


@router.post("/{kind}/try", response_model=list[TryOut], dependencies=_read, responses=pr(404))
async def try_names(kind: Video, body: TryIn, request: Request) -> list[TryOut]:
    """Release names scored as a title of this type would score them, with these settings
    (and the type's Prefer words): what matched, and whether one would be taken."""
    _video(kind)
    svc: ProfilesService = request.app.state.profiles
    cfg = request.app.state.config.current.rules
    rules = cfg.model_copy(deep=True)
    rules.of(kind).scoring = body.scoring
    from fetchbox.modules.releases.rules import default_profile_id

    pid = body.profile_id or await default_profile_id(svc, rules, kind)
    if pid is None:
        raise ProblemError(404, "Not Found", "no quality list for this type")
    compiled = compile_rules(rules, kind)
    extra, extra_scores = compiled.formats()
    profile, formats = scored(to_spec(await svc.get_profile(pid)), await svc.format_specs(),
                              rules, kind, extra, extra_scores)  # fmt: skip
    out = []
    for t in body.titles:
        ev = evaluate(profile, ReleaseInfo(parse_release(t)), formats)
        out.append(TryOut(
            title=t, quality=ev.quality, allowed=ev.allowed, score=ev.format_score.total,
            matched=[ScoredFormat(key=m.id, name=m.name, score=m.score,
                                  origin="pasted" if m.id.startswith(CUSTOM) else "preset")
                     for m in ev.format_score.matched],
            taken=ev.allowed and ev.meets_min_score
            and not (compiled.never_hit(t) or compiled.must_miss(t)),
        ))  # fmt: skip
    return out


@router.post("/{kind}/paste", response_model=PasteOut, dependencies=_read, responses=pr(404))
async def paste(kind: Video, body: PasteIn) -> PasteOut:
    """A format pasted as JSON (Radarr's, Sonarr's or TRaSH's): can Fetchbox read it?"""
    f = convert(body.format, APPS[_video(kind)])
    return PasteOut(name=f.name, supported=f.supported, problem=f.problem, score=f.score())


@router.post("/update", response_model=GuidesOut, dependencies=_write, responses=pr(502))
async def update(request: Request) -> GuidesOut:
    """Read TRaSH Guides' newest files from GitHub (and keep them)."""
    try:
        await STORE.update(getattr(request.app.state, "trash_transport", None))
    except Exception as exc:
        raise ProblemError(502, "Bad Gateway",
                           f"TRaSH Guides couldn't be read: {exc}") from None  # fmt: skip
    return await guides("movie")
