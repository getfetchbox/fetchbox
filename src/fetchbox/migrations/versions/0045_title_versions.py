"""title_versions: a movie or show can keep extra versions (another quality profile's copy
beside the main one). New table title_version; wanted_item gets version_id (none: the main
version, as every item so far), and "one item per episode" becomes one per episode in each
version. Existing rows are kept as they are: they're all the main version's.

Revision ID: 0045_title_versions
Revises: 0044_keeping
Create Date: 2026-12-11 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0045_title_versions"
down_revision: str | None = "0044_keeping"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "title_version",
        sa.Column("title_id", sa.String(length=26), nullable=False),
        sa.Column("profile_id", sa.String(length=26), nullable=False),
        sa.Column("scope", sa.String(length=10), nullable=False),
        sa.Column("seasons", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.CheckConstraint("scope IN ('title', 'seasons', 'items')", name="ck_title_version_scope"),
        sa.ForeignKeyConstraint(
            ["title_id"], ["title.id"], name="fk_title_version_title_id_title", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["quality_profile.id"],
            name="fk_title_version_profile_id_quality_profile",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_title_version"),
        sa.UniqueConstraint("title_id", "profile_id", name="uq_title_version_title_id_profile_id"),
    )
    with op.batch_alter_table("wanted_item") as batch_op:
        batch_op.add_column(sa.Column("version_id", sa.String(length=26), nullable=True))
        batch_op.create_foreign_key(
            "fk_wanted_item_version_id_title_version",
            "title_version",
            ["version_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.drop_constraint("uq_wanted_item_title_id_episode_id", type_="unique")
    op.create_index("ix_wanted_item_version_id", "wanted_item", ["version_id"])
    op.create_index(
        "uq_wanted_item_main_episode",
        "wanted_item",
        ["title_id", "episode_id"],
        unique=True,
        sqlite_where=sa.text("version_id IS NULL"),
        postgresql_where=sa.text("version_id IS NULL"),
    )
    op.create_index(
        "uq_wanted_item_version_episode",
        "wanted_item",
        ["version_id", "episode_id"],
        unique=True,
        sqlite_where=sa.text("version_id IS NOT NULL"),
        postgresql_where=sa.text("version_id IS NOT NULL"),
    )


def downgrade() -> None:
    # the extra versions' items go (their files stay on disk, unrecorded); the main
    # version's are every item there was before
    op.execute("DELETE FROM wanted_item WHERE version_id IS NOT NULL")
    op.drop_index("uq_wanted_item_version_episode", table_name="wanted_item")
    op.drop_index("uq_wanted_item_main_episode", table_name="wanted_item")
    op.drop_index("ix_wanted_item_version_id", table_name="wanted_item")
    with op.batch_alter_table("wanted_item") as batch_op:
        batch_op.drop_constraint("fk_wanted_item_version_id_title_version", type_="foreignkey")
        batch_op.drop_column("version_id")
        batch_op.create_unique_constraint(
            "uq_wanted_item_title_id_episode_id", ["title_id", "episode_id"]
        )
    op.drop_table("title_version")
