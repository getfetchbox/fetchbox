"""any_480p_2160p: the built-in "Any" (movies and shows) names its standard-definition row
480p, as everywhere else, and takes a 2160p copy too, above 1080p. It still stops at what it
stopped at (1080p), so nothing already there is swapped for a bigger file.

Revision ID: 0047_any_480p_2160p
Revises: 0046_user_version_profiles
Create Date: 2026-12-12 12:00:00
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0047_any_480p_2160p"
down_revision: str | None = "0046_user_version_profiles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UHD = {
    "name": "2160p",
    "qualities": ["Unknown-2160p", "HDTV-2160p", "WEBRip-2160p", "WEBDL-2160p", "Bluray-2160p"],
}


def _rows(conn: sa.Connection) -> list[tuple[str, list[dict[str, Any]], str]]:
    rows = conn.execute(
        sa.text(
            "SELECT id, ladder, cutoff FROM quality_profile WHERE name = 'Any' AND media = 'video'"
        )
    ).all()
    out = []
    for i, ld, c in rows:
        try:
            ladder = json.loads(ld) if isinstance(ld, str) else ld
        except ValueError:
            continue  # (not one to change: left as it is)
        if isinstance(ladder, list) and all(isinstance(t, dict) for t in ladder):
            out.append((i, ladder, c))
    return out


def upgrade() -> None:
    conn = op.get_bind()
    for pid, ladder, cutoff in _rows(conn):
        names = {t.get("name") for t in ladder}
        out = []
        for t in ladder:
            if t.get("name") == "SD" and "480p" not in names:
                t = {**t, "name": "480p"}
            out.append(t)
        taken = {q for t in out for q in t.get("qualities", [])}
        if "2160p" not in names and not taken & set(UHD["qualities"]):
            out.append(UHD)  # (worst first: the best, at the end)
        conn.execute(
            sa.text("UPDATE quality_profile SET ladder = :l, cutoff = :c WHERE id = :i"),
            {"l": json.dumps(out), "c": "480p" if cutoff == "SD" else cutoff, "i": pid},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for pid, ladder, cutoff in _rows(conn):
        out = [{**t, "name": "SD"} if t.get("name") == "480p" else t for t in ladder if t != UHD]
        conn.execute(
            sa.text("UPDATE quality_profile SET ladder = :l, cutoff = :c WHERE id = :i"),
            {"l": json.dumps(out), "c": "SD" if cutoff == "480p" else cutoff, "i": pid},
        )
