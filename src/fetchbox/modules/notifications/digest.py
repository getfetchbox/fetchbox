"""The weekly digest: what arrived and was upgraded in the past week, what's coming out in
the next, what's stuck, and what's leaving soon, as one message to the notification targets
that chose it (event ``digest.weekly``, off unless chosen). A week with nothing to say sends
nothing."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from fetchbox.core.db import Database, utcnow

DIGEST_JOB = "notifications.weekly_digest"
DIGEST_EVERY = timedelta(days=7)
SHOWN = 8  # names in a line before "and N more"


def _names(names: list[str]) -> str:
    unique = list(dict.fromkeys(n for n in names if n))
    more = len(unique) - SHOWN
    return ", ".join(unique[:SHOWN]) + (f", and {more} more" if more > 0 else "")


async def compose(
    db: Database, *, downloads: Any = None, keeping: Any = None, now: datetime | None = None
) -> tuple[str, str] | None:
    """(title, body), or None when the week had nothing to say."""
    from fetchbox.modules.downloads.models import Download
    from fetchbox.modules.media.models import HistoryEvent, Title
    from fetchbox.modules.media.service import calendar

    now = now or utcnow()
    since = now - timedelta(days=7)
    lines: list[str] = []
    async with db.sessionmaker() as s:
        rows = (await s.execute(
            select(HistoryEvent.type, Title.name)
            .join(Title, Title.id == HistoryEvent.title_id)
            .where(HistoryEvent.created_at >= since,
                   HistoryEvent.type.in_(("imported", "upgraded")))
            .order_by(HistoryEvent.created_at.desc())
        )).all()  # fmt: skip
        arrived = [n for t, n in rows if t == "imported"]
        upgraded = [n for t, n in rows if t == "upgraded"]
        active = list((await s.execute(
            select(Download).where(Download.status.in_(("queued", "downloading", "paused")))
        )).scalars())  # fmt: skip
        names = {t.id: t.name for t in (await s.execute(select(Title))).scalars()}
    if arrived:
        lines.append(f"Arrived ({len(set(arrived))}): {_names(arrived)}")
    if upgraded:
        lines.append(f"Upgraded ({len(set(upgraded))}): {_names(upgraded)}")
    today: date = now.date()
    coming = await calendar(db, today, today + timedelta(days=6))
    if coming:
        shown = []
        for e in coming:
            what = e.get("name") or ""
            if e.get("kind") == "episode" and e.get("episode"):
                what = f"{what} S{int(e.get('season') or 0):02d}E{int(e['episode']):02d}"
            elif e.get("kind") == "album" and e.get("album"):
                what = f"{e['album']} by {what}"
            shown.append(what)
        lines.append(f"Coming this week ({len(coming)}): {_names(shown)}")
    stuck = [d.name for d in active if downloads is not None and downloads.stuck(d)]
    if stuck:
        lines.append(f"Looks stuck ({len(stuck)}): {_names(stuck)}")
    if keeping is not None:
        going = {tid: when for tid, when in (await keeping.leaving()).items()
                 if when <= now + timedelta(days=7)}  # fmt: skip
        if going:
            lines.append(f"Leaving this week ({len(going)}): "
                         f"{_names([names.get(t, '') for t in going])}")  # fmt: skip
    if not lines:
        return None
    return "Your week in Fetchbox", "\n".join(lines)
