"""What a title (or one episode or album of it) comes to, in the words used everywhere:
Have it, Downloading, Looking for it, Still to get, Not out yet, Not monitored. Worked out
once, here, for every page and app that says it (the requests pages, title answers, AI
assistants), so none of them works it out its own way."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field


class TitleState(BaseModel):
    label: str = Field(description="Have it, Downloading, Looking for it, Not out yet…")
    tone: str = Field(
        description="acquired, downloading, missing (looking for it), waiting (still to get: "
        "searched for only when asked), upcoming, unmonitored"
    )
    detail: str = Field(
        default="",
        description='What its hover text and page add, as the web app says it: "28 of 46 '
        'episodes in your library", "No digital or disc out yet · In cinemas 2026-07-17", '
        '"No release date yet", the day it\'s out, "TMDB no longer has it"; empty when '
        "there's nothing to add",
    )
    held: bool = Field(
        default=False,
        description="What's missing of it was added while a media server had it: shown as on "
        "the media server while it still has it",
    )


def stage(t: Any, automatic: bool = True) -> TitleState:
    """As the web app's statusOf: what a card says about a title in the library.
    ``automatic``: Search automatically is on (off: what's missing is Still to get)."""
    c = t.episodes or t.albums or getattr(t, "items", None)
    held = False
    if c is not None:
        noun = "episodes" if t.episodes else "albums" if t.albums else "items"
        total = c.episodes if t.episodes else c.albums if t.albums else c.items
        if total == 0:
            tone = "upcoming"  # (a show announced, nothing listed yet: not out yet)
        elif c.monitored == 0:
            tone = "acquired" if c.acquired > 0 else "unmonitored"
        elif c.missing > 0:
            looked_for = automatic and not t.gone and getattr(c, "asked_only", 0) < c.missing
            tone = "missing" if looked_for else "waiting"
            held = getattr(c, "held", 0) >= c.missing
        else:
            tone = "upcoming" if c.acquired == 0 else "acquired"
    else:
        noun = ""
        w = t.wanted[0] if t.wanted else None
        if w is None:
            tone = "missing"
        elif not w.monitored and w.state != "acquired":
            tone = "unmonitored"
        elif w.state in ("grabbed", "downloading", "importing"):
            tone = "downloading"
        elif w.state == "acquired":
            tone = "acquired"
        else:
            later = t.no_release_date or (
                t.available_from is not None and t.available_from > date.today()
            )
            looked_for = automatic and not t.gone and not getattr(w, "asked_only", False)
            tone = "upcoming" if later else "missing" if looked_for else "waiting"
            held = tone == "waiting" and bool(getattr(w, "held", False))
    label = {"acquired": "✓ Have it", "downloading": "Downloading",
             "unmonitored": "Not monitored", "upcoming": "Not out yet"}.get(tone)  # fmt: skip
    some = c is not None and c.acquired > 0
    if label is None and tone == "waiting":
        label = f"Some {noun} still to get" if some else "Still to get"
    elif label is None:
        label = f"Looking for {noun}" if some else "Looking for it"
    return TitleState(label=label, tone=tone, held=held, detail=_detail(t, tone, c, noun))


def _detail(t: Any, tone: str, c: Any, noun: str) -> str:
    """As the web app's statusOf detail (dates as YYYY-MM-DD: a reader formats them)."""
    if tone == "waiting" and getattr(t, "gone", None):
        return "MusicBrainz no longer has it" if t.kind == "music" else "TMDB no longer has it"
    if c is not None and tone in ("missing", "waiting", "acquired"):
        total = c.episodes if t.episodes else c.albums if t.albums else c.items
        if total:
            return f"{c.acquired} of {total} {noun} in your library"
    if tone == "upcoming" and getattr(t, "kind", None) == "movie":
        if getattr(t, "no_release_date", False):
            return "No release date yet"
        no_home = (getattr(t, "minimum_availability", None) == "released"
                   and not getattr(t, "digital_date", None)
                   and not getattr(t, "physical_date", None))  # fmt: skip
        if no_home:
            cinema = getattr(t, "theatrical_date", None)
            words = "No digital or disc out yet"
            return f"{words} · In cinemas {cinema.isoformat()}" if cinema else words
        out = getattr(t, "available_from", None)
        return out.isoformat() if out else ""
    return ""


def item_state(wanted: Any, out_on: date | None, automatic: bool = True) -> TitleState:
    """One episode's or album's state, by the rules a movie's is worked out by: its wanted
    item, and when it's out (``out_on``: its air or release date)."""
    w = wanted
    if w is None:
        tone = "unmonitored"
    elif w.state == "acquired":
        tone = "acquired"
    elif w.state in ("grabbed", "downloading", "importing"):
        tone = "downloading"
    elif not w.monitored:
        tone = "unmonitored"
    elif out_on is None or out_on > date.today():
        tone = "upcoming"
    else:
        tone = "waiting" if not automatic or getattr(w, "asked_only", False) else "missing"
    words = {"acquired": "✓ Have it", "downloading": "Downloading", "unmonitored": "Not monitored",
             "upcoming": "Not out yet", "waiting": "Still to get"}  # fmt: skip
    held = bool(getattr(w, "held", False)) and tone == "waiting"
    return TitleState(label=words.get(tone, "Looking for it"), tone=tone, held=held)
