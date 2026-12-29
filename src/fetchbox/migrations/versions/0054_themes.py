"""themes: colour themes the admin makes (Settings > Appearance), each a unique name, light
or dark, and its colours. Additive.

Revision ID: 0054_themes
Revises: 0053_save_files
Create Date: 2026-12-29 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0054_themes"
down_revision: str | None = "0053_save_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "theme",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("name_key", sa.String(length=80), nullable=False),
        sa.Column("scheme", sa.String(length=5), nullable=False),
        sa.Column("colors", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_theme")),
        sa.UniqueConstraint("name_key", name=op.f("uq_theme_name_key")),
    )


def downgrade() -> None:
    op.drop_table("theme")
