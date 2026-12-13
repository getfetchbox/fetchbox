"""Refresh the TRaSH Guides snapshot Fetchbox ships (src/fetchbox/data/trash_guides.json.gz).

    uv run python scripts/trash_snapshot.py            # from GitHub
    uv run python scripts/trash_snapshot.py guides.tgz # from a downloaded tarball

TRaSH Guides (github.com/TRaSH-Guides/Guides) is MIT-licensed; its notice is in
src/fetchbox/data/TRASH_GUIDES_LICENSE."""

from __future__ import annotations

import gzip
import json
import sys
import time
from pathlib import Path

import httpx

from fetchbox.modules.profiles.trash import BUNDLED, TARBALL, from_tarball, parse


def main() -> None:
    if len(sys.argv) > 1:
        data = Path(sys.argv[1]).read_bytes()
    else:
        r = httpx.get(TARBALL, timeout=120, follow_redirects=True)
        r.raise_for_status()
        data = r.content
    snap = from_tarball(data, time.strftime("%Y-%m-%d"))
    BUNDLED.parent.mkdir(parents=True, exist_ok=True)
    BUNDLED.write_bytes(gzip.compress(json.dumps(snap, separators=(",", ":")).encode(), 9))
    g = parse(snap, "bundled")
    for app, a in g.apps.items():
        bad = [f.name for f in a.formats.values() if not f.supported]
        print(
            f"{app}: {len(a.formats)} formats ({len(bad)} unread: {bad}), "
            f"{len(a.groups)} groups, {len(a.profiles)} profiles"
        )
    print(f"wrote {BUNDLED} ({BUNDLED.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
