"""keeping: a title kept only until it's watched, or for some days (title_keep), and each
of its items on its way to being deleted (item_keep). New tables; nothing else changes.

Revision ID: 0044_keeping
Revises: 0043_item_text
Create Date: 2026-12-06 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044_keeping"
down_revision: str | None = "0043_item_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "title_keep",
        sa.Column("title_id", sa.String(length=26), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("days", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.String(length=26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["title_id"], ["title.id"], name="fk_title_keep_title_id_title", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("title_id"),
    )
    op.create_table(
        "item_keep",
        sa.Column("wanted_item_id", sa.String(length=26), nullable=False),
        sa.Column("title_id", sa.String(length=26), nullable=False),
        sa.Column("arrived_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("watched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("warned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["wanted_item_id"],
            ["wanted_item.id"],
            name="fk_item_keep_wanted_item_id_wanted_item",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["title_id"], ["title.id"], name="fk_item_keep_title_id_title", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("wanted_item_id"),
    )
    op.create_index("ix_item_keep_title_id", "item_keep", ["title_id"])


def downgrade() -> None:
    op.drop_index("ix_item_keep_title_id", table_name="item_keep")
    op.drop_table("item_keep")
    op.drop_table("title_keep")
