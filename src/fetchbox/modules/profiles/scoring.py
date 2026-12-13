"""How a release is scored for a title: its quality list's formats and scores, Download
rules' Prefer words and patterns, and release scoring (TRaSH Guides), as one.

Release scoring off (the default): as it always was, the list's own formats (Fetchbox's
built-in ones: Atmos, lossless audio, Dolby Vision, HDR10+, hardcoded subtitles, 3D) and
Prefer words.

On: the preset's formats (a TRaSH quality profile's own, and those of its groups switched
on), at TRaSH's scores for that profile unless you gave one, plus formats pasted as JSON;
Fetchbox's built-in ones that TRaSH's cover step aside (they'd count twice), Hardcoded
subtitles stays; Prefer words still add theirs. The preset's minimum score applies (a
release scoring less is never taken), and its "upgrade until" score only when you keep
upgrading for a better score; otherwise the score only chooses between releases."""

from __future__ import annotations

from dataclasses import dataclass, field

from fetchbox.modules.profiles.formats import FormatSpec
from fetchbox.modules.profiles.profile import ProfileSpec
from fetchbox.modules.profiles.trash import APPS, CUSTOM, PREFIX, STORE, Format, convert
from fetchbox.modules.system.config import RulesConfig, Scoring

KEEP_BUILTIN = {"Hardcoded subtitles"}  # (TRaSH has none for it)


@dataclass
class Resolved:
    """Release scoring, worked out: its formats and their scores."""

    formats: list[FormatSpec] = field(default_factory=list)
    scores: dict[str, int] = field(default_factory=dict)
    min_score: int = 0
    until_score: int | None = None
    min_upgrade: int = 1
    preset: str = ""  # its name ("WEB 1080p"), when one is chosen
    unread: list[str] = field(default_factory=list)  # pasted formats Fetchbox can't read


def included(sc: Scoring, kind: str) -> dict[str, int]:
    """The TRaSH formats release scoring uses ("trash:<id>" -> score), before your own."""
    app = STORE.guides().app(kind)
    prof = app.profile(sc.preset)
    if prof is None:
        return {}
    ids: list[str] = list(prof.formats)
    for g in app.groups:
        on = sc.groups.get(g.id, g.default and prof.id in g.profiles)
        if not on:
            continue
        ids += [fid for fid, required, default in g.formats if required or default]
    out: dict[str, int] = {}
    for fid in dict.fromkeys(ids):
        f = app.formats.get(fid)
        if f is not None and f.supported:
            out[f"{PREFIX}{fid}"] = f.score(prof.score_set)
    return out


def resolve(sc: Scoring, kind: str) -> Resolved | None:
    """Release scoring for a type (movies, TV), or None when it's off."""
    if kind not in APPS or not sc.on:
        return None
    app = STORE.guides().app(kind)
    prof = app.profile(sc.preset)
    out = Resolved(preset=prof.name if prof else "")
    scores = included(sc, kind)
    # your own scores: replace TRaSH's, or add a format the preset doesn't have
    for key, value in sc.scores.items():
        if key.startswith(PREFIX) and key[len(PREFIX) :] in app.formats:
            scores[key] = int(value)
    customs: dict[str, Format] = {}
    for n, raw in enumerate(sc.custom):
        f = convert(raw, APPS[kind])
        if not f.supported:
            out.unread.append(f"{f.name}: {f.problem}")
            continue
        key = f"{CUSTOM}{n}"
        customs[key] = f
        scores[key] = int(sc.scores.get(key, f.score()))
    for key in scores:
        if key.startswith(PREFIX):
            out.formats.append(app.formats[key[len(PREFIX) :]].spec())
        else:
            c = customs[key]
            out.formats.append(FormatSpec(id=key, name=c.name, conditions=c.conditions))
    out.scores = scores
    out.min_score = sc.min_score if sc.min_score is not None else (prof.min_score if prof else 0)
    if sc.upgrade_until:
        out.until_score = sc.until_score if sc.until_score is not None else (
            prof.until_score if prof else None)  # fmt: skip
        out.min_upgrade = max(1, prof.min_upgrade if prof else 1)
    return out


def scored(
    profile: ProfileSpec,
    builtin: list[FormatSpec],
    rules: RulesConfig,
    kind: str,
    extra: list[FormatSpec] | None = None,
    extra_scores: dict[str, int] | None = None,
) -> tuple[ProfileSpec, list[FormatSpec]]:
    """The quality list and formats a release of this type is scored with: the list's own,
    Prefer words' (``extra``), and release scoring's when it's on."""
    extra, extra_scores = extra or [], extra_scores or {}
    r = resolve(rules.of(kind).scoring, kind)
    if r is None:
        if extra_scores:
            profile = profile.model_copy(
                update={"format_scores": {**profile.format_scores, **extra_scores}}
            )
        return profile, [*builtin, *extra]
    from fetchbox.modules.profiles.defaults import FORMATS

    seeded = {f["name"] for f in FORMATS.values()} - KEEP_BUILTIN
    keep = [f for f in builtin if f.name not in seeded]  # (yours, and Hardcoded subtitles)
    update: dict[str, object] = {
        "format_scores": {**profile.format_scores, **r.scores, **extra_scores},
        "min_format_score": r.min_score,
        "cutoff_format_score": r.until_score,
    }
    if r.until_score is not None:
        update["upgrade_min_score_increment"] = r.min_upgrade
    return profile.model_copy(update=update), [*keep, *r.formats, *extra]
