"""upgrade_offer: better copies found while Look for upgrades is Ask first, waiting to be
confirmed (or dismissed). A new table; nothing else changes.

Revision ID: 0052_upgrade_offer
Revises: 0051_download_content
Create Date: 2026-12-25 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0052_upgrade_offer"
down_revision: str | None = "0051_download_content"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "upgrade_offer",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("title_id", sa.String(length=26), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("release", sa.JSON(), nullable=False),
        sa.Column("release_title", sa.Text(), nullable=False),
        sa.Column("info_hash", sa.String(length=40), nullable=True),
        sa.Column("quality", sa.String(length=60), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("found_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["title_id"], ["title.id"], name="fk_upgrade_offer_title_id_title", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_upgrade_offer"),
    )
    op.create_index("ix_upgrade_offer_title_id", "upgrade_offer", ["title_id"])
    op.create_index("ix_upgrade_offer_key", "upgrade_offer", ["key"])


def downgrade() -> None:
    op.drop_index("ix_upgrade_offer_key", table_name="upgrade_offer")
    op.drop_index("ix_upgrade_offer_title_id", table_name="upgrade_offer")
    op.drop_table("upgrade_offer")
