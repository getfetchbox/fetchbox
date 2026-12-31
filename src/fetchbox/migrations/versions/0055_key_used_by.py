"""key used by: the program that last used an API key (its User-Agent), so Settings > Apps &
API keys can say when an AI assistant last connected. Additive.

Revision ID: 0055_key_used_by
Revises: 0054_themes
Create Date: 2026-12-31 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0055_key_used_by"
down_revision: str | None = "0054_themes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("api_key") as b:
        b.add_column(sa.Column("last_used_by", sa.String(length=100), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("api_key") as b:
        b.drop_column("last_used_by")
