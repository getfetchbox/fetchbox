"""Write src/fetchbox/plugin/directory.json: the plugins Fetchbox's releases carry
(plugins/*), described as their own code describes them, for Settings > Plugins' list to
install from. Run after changing a plugin: `uv run python scripts/plugin_directory.py`
(tests/test_plugin_directory.py fails while it's out of date)."""

from __future__ import annotations

import importlib
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "fetchbox" / "plugin" / "directory.json"


def entries() -> list[dict[str, object]]:
    from fetchbox_plugin.describe import describe

    out = []
    for project in sorted((ROOT / "plugins").glob("fetchbox-*/pyproject.toml")):
        meta = tomllib.loads(project.read_text("utf-8"))["project"]
        ref = next(iter(meta["entry-points"]["fetchbox.plugins"].values()))
        module, _, attr = ref.partition(":")
        sys.path.insert(0, str(project.parent / "src"))
        try:
            cls = getattr(importlib.import_module(module), attr)
        finally:
            sys.path.pop(0)
        d = describe(cls, meta["version"])
        needs = []
        for part in d["contributes"]:
            schema = part.get("settings") or {}
            props = schema.get("properties") or {}
            needs += [props[k].get("title") or k for k in schema.get("required") or []]
        dist = meta["name"].replace("-", "_")
        out.append({
            "id": d["id"], "name": d["name"], "description": d["description"],
            "version": meta["version"], "homepage": d["homepage"],
            "wheel": f"{dist}-{meta['version']}-py3-none-any.whl",
            "permissions": d["permissions"], "hosts": d["hosts"],
            "kinds": [p["name"] for p in d["contributes"] if p["type"] == "kind"],
            "applies_to": sorted({k for p in d["contributes"] if p["type"] == "addon"
                                  for k in (p.get("applies_to") or [])}),
            "needs": needs,
        })  # fmt: skip
    return out


def text() -> str:
    return json.dumps(entries(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_text(text(), "utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
