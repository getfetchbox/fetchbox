"""user_version_profiles: the quality profiles a requester may also ask for as extra
versions (a 2160p copy beside the main one). A new column, empty: everyone may ask for the
main version only, as before.

Revision ID: 0046_user_version_profiles
Revises: 0045_title_versions
Create Date: 2026-12-11 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0046_user_version_profiles"
down_revision: str | None = "0045_title_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("app_user", sa.Column("version_profiles", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("app_user") as batch_op:
        batch_op.drop_column("version_profiles")
