"""episode_runtime: each episode's running time (minutes, from TMDB or TVmaze), so a
downloaded episode that's clearly shorter (a clip, a cut copy) isn't imported. Filled in as
shows are refreshed.

Going back drops it.

Revision ID: 0050_episode_runtime
Revises: 0049_refused_copy_notice
Create Date: 2026-12-24 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0050_episode_runtime"
down_revision: str | None = "0049_refused_copy_notice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("episode", schema=None) as batch_op:
        batch_op.add_column(sa.Column("runtime", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("episode", schema=None) as batch_op:
        batch_op.drop_column("runtime")
