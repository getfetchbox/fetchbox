"""Before a downloaded film or episode goes into the library: is the file what was asked
for? A release's name can say nothing about its language, and a copy can be cut short; the
file itself says (its audio tracks' languages, its running time). A copy that fails isn't
imported: the file you have stays, the release is blocked, and another is searched for.

- **Language:** when the file's audio tracks are labelled and none is a language the
  title's quality profile allows (its original language, by default), it's the wrong copy.
  Unlabelled tracks say nothing, so they never fail it.
- **Length:** clearly shorter than the copy it would replace (more than 5%: more than a
  PAL speed-up), or than TMDB's running time for a film (more than 15%: TMDB's is rounded,
  and may count credits), it's cut or incomplete.
"""

from __future__ import annotations

from collections.abc import Iterable

from fetchbox.core.languages import LANGUAGES, language_code
from fetchbox.modules.library.probe import MediaInfo

SHORTER_THAN_COPY = 0.05
SHORTER_THAN_RUNTIME = 0.15
MIN_GAP_SECONDS = 120  # (a minute or two's difference is never a cut copy)


def _base(code: str) -> str:
    """ "pt-br" -> "pt", "en" -> "en"."""
    return code.split("-")[0]


def _code(written: str) -> str | None:
    """A track's language ("eng", "en-US", "spa") as a base code ("en", "es"), or None."""
    w = written.strip().lower().replace("_", "-")
    code = language_code(w) or language_code(w.split("-")[0])
    if code is None and w.split("-")[0] in LANGUAGES:
        code = w.split("-")[0]
    return _base(code) if code else None


def language_problem(audio: Iterable[str], allowed: Iterable[str]) -> str | None:
    """Why the file's audio isn't a wanted language ("audio is Spanish"), or None: fine, or
    nothing to go by (no labelled tracks, or any language allowed)."""
    want = {_base(a.lower()) for a in allowed if a}
    if not want:
        return None
    heard = [c for c in (_code(a) for a in audio) if c]
    if not heard or want.intersection(heard):
        return None
    names = []
    for c in dict.fromkeys(heard):
        names.append(LANGUAGES.get(c, c).split(" (")[0])
    return f"audio is {' and '.join(names)}"


def length_problem(
    seconds: float | None, *, copy_seconds: float | None, runtime_minutes: int | None
) -> str | None:
    """Why the file is too short ("12 minutes shorter than the copy you have"), or None."""
    if not seconds:
        return None
    if copy_seconds and seconds < copy_seconds * (1 - SHORTER_THAN_COPY):
        gap = copy_seconds - seconds
        if gap >= MIN_GAP_SECONDS:
            return f"{round(gap / 60)} minutes shorter than the copy you have"
    if runtime_minutes:
        expected = runtime_minutes * 60
        short = seconds < expected * (1 - SHORTER_THAN_RUNTIME)
        if short and expected - seconds >= MIN_GAP_SECONDS:
            return f"{round((expected - seconds) / 60)} minutes shorter than its running time"
    return None


def copy_problem(
    info: MediaInfo | None,
    *,
    allowed: Iterable[str],
    copy_seconds: float | None = None,
    runtime_minutes: int | None = None,
) -> str | None:
    """Why this file isn't the copy that was asked for, or None (fine, or unreadable: a file
    that can't be read is never refused for it)."""
    if info is None:
        return None
    return language_problem(info.audio_languages, allowed) or length_problem(
        info.duration_seconds, copy_seconds=copy_seconds, runtime_minutes=runtime_minutes
    )
