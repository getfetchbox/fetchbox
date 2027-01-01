"""searches: what each person searched for on Add, by type (the search box lists them).
Additive.

Revision ID: 0057_searches
Revises: 0056_dubs_looked_for
Create Date: 2027-01-01 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0057_searches"
down_revision: str | None = "0056_dubs_looked_for"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("app_user") as b:
        b.add_column(sa.Column("searches", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("app_user") as b:
        b.drop_column("searches")
