"""download_content: what each download is on disk (its top-level folder or files in its
save path, not always named as the release is), so its copy can be found and deleted.

And: a download reused for the same torrent grabbed again kept its old "finished seeding"
time, so the torrent was never stopped (it seeded on, its copy left in the download
folder). Those that finished seeding before they were even added are cleared, and stop
(their copy going) as any other finished download does.

Going back drops the column (the seeding times stay as they are).

Revision ID: 0051_download_content
Revises: 0050_episode_runtime
Create Date: 2026-12-25 07:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0051_download_content"
down_revision: str | None = "0050_episode_runtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("download", schema=None) as batch_op:
        batch_op.add_column(sa.Column("content", sa.JSON(), nullable=True))
    op.execute(
        "UPDATE download SET seeded_at = NULL "
        "WHERE status = 'completed' AND seeded_at IS NOT NULL AND seeded_at < created_at"
    )


def downgrade() -> None:
    with op.batch_alter_table("download", schema=None) as batch_op:
        batch_op.drop_column("content")
