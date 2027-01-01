"""dubs looked for: a movie's or episode's file that's a dub (not the original audio) isn't at
the top of its list any more, so the original audio of the same quality replaces it when
Fetchbox looks for upgrades. Data only: the files marked "at the top" that are dubs, unmarked.

Revision ID: 0056_dubs_looked_for
Revises: 0055_key_used_by
Create Date: 2027-01-01 12:00:00
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0056_dubs_looked_for"
down_revision: str | None = "0055_key_used_by"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    from fetchbox.modules.releases.decision import is_dubbed
    from fetchbox.modules.releases.parser import parse_release

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT w.id, f.original_name, t.metadata FROM wanted_item w "
            "JOIN media_file_item i ON i.wanted_item_id = w.id "
            "JOIN media_file f ON f.id = i.media_file_id "
            "JOIN title t ON t.id = w.title_id "
            "WHERE w.cutoff_met = :yes AND t.kind IN ('movie', 'series') "
            "AND f.original_name IS NOT NULL"
        ),
        {"yes": True},
    ).all()
    dubs = set()
    for wid, name, meta in rows:
        meta = json.loads(meta) if isinstance(meta, str) else (meta or {})
        if is_dubbed(parse_release(name), (meta or {}).get("original_language")):
            dubs.add(wid)
    for wid in dubs:
        bind.execute(
            sa.text("UPDATE wanted_item SET cutoff_met = :no WHERE id = :id"),
            {"no": False, "id": wid},
        )


def downgrade() -> None:
    pass  # (data only: nothing to undo; a dub looked for again does no harm)
