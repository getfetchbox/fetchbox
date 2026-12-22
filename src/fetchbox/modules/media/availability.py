"""When a movie counts as out, by its minimum availability (Start searching).

``out_on`` says only what's known: a real date (its cinema date, or its first digital or
disc date). Statuses and the Downloadable mark go by it. Automatic search alone falls back
to an estimate when a movie has no digital or disc date (``available_from``), so a movie
whose dates nobody recorded is still searched for in the end."""

from __future__ import annotations

from datetime import date

AVAILABILITY = ("announced", "in_cinemas", "released")


def out_on(
    mode: str, *, cinema: date | None, digital: date | None, physical: date | None
) -> date | None:
    """The day it's out by this mode: ``date.min`` once announced; None: not known (no
    cinema date for "in_cinemas", no digital or disc date for "released")."""
    if mode == "announced":
        return date.min
    if mode == "in_cinemas":
        return cinema
    home = [d for d in (digital, physical) if d]
    return min(home) if home else None


def is_out(
    mode: str, today: date, *, cinema: date | None, digital: date | None, physical: date | None
) -> bool:
    """Out now, by a real date (never an estimate)."""
    day = out_on(mode, cinema=cinema, digital=digital, physical=physical)
    return day is not None and day <= today
