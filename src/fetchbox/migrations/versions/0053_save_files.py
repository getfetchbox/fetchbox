"""Can save files: app_user.can_save (off for everyone already there), a request's
saved_at, and file_save (each person's save links and how far each got). Additive.

Revision ID: 0053_save_files
Revises: 0052_upgrade_offer
Create Date: 2026-12-27 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0053_save_files"
down_revision: str | None = "0052_upgrade_offer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("app_user", schema=None) as batch_op:
        batch_op.add_column(sa.Column("can_save", sa.Boolean(), nullable=False, server_default="0"))
    with op.batch_alter_table("media_request", schema=None) as batch_op:
        batch_op.add_column(sa.Column("saved_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "file_save",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("user_id", sa.String(length=26), nullable=False),
        sa.Column("target", sa.String(length=10), nullable=False),
        sa.Column("target_id", sa.String(length=26), nullable=False),
        sa.Column("part", sa.String(length=64), nullable=True),
        sa.Column("title_id", sa.String(length=26), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent", sa.JSON(), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name="fk_file_save_user_id_app_user", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_file_save"),
        sa.UniqueConstraint("token_hash", name="uq_file_save_token_hash"),
    )
    op.create_index("ix_file_save_user_id", "file_save", ["user_id"])
    op.create_index("ix_file_save_title_id", "file_save", ["title_id"])


def downgrade() -> None:
    op.drop_index("ix_file_save_title_id", table_name="file_save")
    op.drop_index("ix_file_save_user_id", table_name="file_save")
    op.drop_table("file_save")
    with op.batch_alter_table("media_request", schema=None) as batch_op:
        batch_op.drop_column("saved_at")
    with op.batch_alter_table("app_user", schema=None) as batch_op:
        batch_op.drop_column("can_save")
