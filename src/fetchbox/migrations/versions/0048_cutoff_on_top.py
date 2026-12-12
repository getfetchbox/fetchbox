"""cutoff_on_top: a list stops upgrading at its top kind, so each list's cutoff (what it
stopped at) moves to the top, the others keeping their order. Nothing already there is
swapped because of it: a file that had reached the cutoff keeps its "done upgrading" mark.

What changes: when two kinds turn up in the same search, the top one now wins (the built-in
1080p takes WEB 1080p over Blu-ray 1080p, Any 1080p over 2160p).

Going back puts each list as it was, unless it was changed since (the list as it is then
stays).

Revision ID: 0048_cutoff_on_top
Revises: 0047_any_480p_2160p
Create Date: 2026-12-12 18:00:00
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0048_cutoff_on_top"
down_revision: str | None = "0047_any_480p_2160p"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Each moved list as it was and as it was made, kept for going back: a row of its own in
# app_config (the settings are row "system"; nothing else reads this one)
KEPT = "order_0048"


def _ladder(raw: Any) -> list[dict[str, Any]] | None:
    try:
        ladder = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None  # (not one to change: left as it is)
    if isinstance(ladder, list) and ladder and all(isinstance(t, dict) for t in ladder):
        return ladder
    return None


def upgrade() -> None:
    conn = op.get_bind()
    kept: dict[str, dict[str, Any]] = {}
    for pid, raw, cutoff in conn.execute(
        sa.text("SELECT id, ladder, cutoff FROM quality_profile")
    ).all():
        ladder = _ladder(raw)
        if ladder is None:
            continue
        top = [t for t in ladder if t.get("name") == cutoff]
        if len(top) != 1 or ladder[-1] is top[0]:
            continue  # already on top (or no such tier: left as it is)
        out = [t for t in ladder if t is not top[0]] + top  # (worst first: the top, last)
        conn.execute(
            sa.text("UPDATE quality_profile SET ladder = :l WHERE id = :i"),
            {"l": json.dumps(out), "i": pid},
        )
        kept[pid] = {"before": ladder, "after": out}
    if kept:
        conn.execute(
            sa.text(
                "INSERT INTO app_config (id, data, updated_at, version) VALUES (:i, :d, :u, 1)"
            ),
            {"i": KEPT, "d": json.dumps(kept), "u": datetime.now(UTC).replace(tzinfo=None)},
        )


def downgrade() -> None:
    conn = op.get_bind()
    raw = conn.execute(sa.text("SELECT data FROM app_config WHERE id = :i"), {"i": KEPT}).scalar()
    kept = (json.loads(raw) if isinstance(raw, str) else raw) or {}
    for pid, k in kept.items():
        now = conn.execute(
            sa.text("SELECT ladder FROM quality_profile WHERE id = :i"), {"i": pid}
        ).scalar()
        if now is not None and _ladder(now) == k["after"]:  # (unchanged since)
            conn.execute(
                sa.text("UPDATE quality_profile SET ladder = :l WHERE id = :i"),
                {"l": json.dumps(k["before"]), "i": pid},
            )
    conn.execute(sa.text("DELETE FROM app_config WHERE id = :i"), {"i": KEPT})
