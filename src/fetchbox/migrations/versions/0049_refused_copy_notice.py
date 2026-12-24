"""refused_copy_notice: a download that isn't the copy asked for (the wrong language, cut
short) isn't imported, and says so: notifications that already tell you a finished download
couldn't be imported (import.failed) now tell you this too (import.refused).

Going back takes it out of them again.

Revision ID: 0049_refused_copy_notice
Revises: 0048_cutoff_on_top
Create Date: 2026-12-24 12:00:00
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0049_refused_copy_notice"
down_revision: str | None = "0048_cutoff_on_top"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WITH = "import.failed"
NEW = "import.refused"


def _events(raw: object) -> list[str] | None:
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    return v if isinstance(v, list) else None


def _retarget(add: bool) -> None:
    conn = op.get_bind()
    for tid, raw in conn.execute(sa.text("SELECT id, events FROM notification_target")).all():
        events = _events(raw)
        if events is None:
            continue
        if add and WITH in events and NEW not in events:
            new = [*events, NEW]
        elif not add and NEW in events:
            new = [e for e in events if e != NEW]
        else:
            continue
        conn.execute(
            sa.text("UPDATE notification_target SET events = :e WHERE id = :id"),
            {"e": json.dumps(new), "id": tid},
        )


def upgrade() -> None:
    _retarget(add=True)


def downgrade() -> None:
    _retarget(add=False)
