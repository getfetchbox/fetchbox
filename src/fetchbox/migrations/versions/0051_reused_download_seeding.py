"""reused_download_seeding: a download reused for the same torrent grabbed again kept its
old "finished seeding" time, so the torrent was never stopped (seeding on, its copy left in
the download folder). Those finished seeding before they were even added: cleared, and
they stop (and their copy goes) as any other finished download does.

Going back changes nothing.

Revision ID: 0051_reused_download_seeding
Revises: 0050_episode_runtime
Create Date: 2026-12-25 07:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0051_reused_download_seeding"
down_revision: str | None = "0050_episode_runtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE download SET seeded_at = NULL "
        "WHERE status = 'completed' AND seeded_at IS NOT NULL AND seeded_at < created_at"
    )


def downgrade() -> None:
    pass
