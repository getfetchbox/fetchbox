"""Writes the keys a release carries (src/fetchbox/_built_in.py, never committed) from the
build's environment: FANART_PROJECT_KEY (the repository's secret of that name). Says only
whether each is there, never the key."""

from __future__ import annotations

import os
import pathlib
import sys

OUT = pathlib.Path(__file__).resolve().parent.parent / "src" / "fetchbox" / "_built_in.py"


def main() -> int:
    key = (os.environ.get("FANART_PROJECT_KEY") or "").strip()
    if not key:
        print("fanart key: absent (fanart.tv's music artwork won't be offered)")
        OUT.unlink(missing_ok=True)
        return 0
    if not key.isalnum():
        print("fanart key: not a key (letters and digits only)", file=sys.stderr)
        return 1
    OUT.write_text(
        '"""Written by a release\'s build (scripts/built_in.py); never committed."""\n\n'
        f"FANART_PROJECT_KEY = {key!r}\n",
        encoding="utf-8",
    )
    print("fanart key: present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
