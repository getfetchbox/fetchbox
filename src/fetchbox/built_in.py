"""Keys built into a release (never in the source code): fanart.tv's project key, which
fanart.tv asks an app to send along with each user's own personal key. A release's build
writes them to ``_built_in.py`` (scripts/built_in.py, from the repository's secrets); a
copy run from the source code has none, and what needs one is simply not offered there.
``FETCHBOX_FANART_PROJECT_KEY`` sets it for a run (development, tests)."""

from __future__ import annotations

import os


def fanart_project_key() -> str | None:
    if (v := os.environ.get("FETCHBOX_FANART_PROJECT_KEY")) is not None:
        return v.strip() or None
    try:
        from fetchbox import _built_in  # type: ignore[attr-defined]
    except ImportError:
        return None
    key = getattr(_built_in, "FANART_PROJECT_KEY", None)
    return key.strip() or None if isinstance(key, str) else None
