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
    return TitleState(label=label, tone=tone, held=held)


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
