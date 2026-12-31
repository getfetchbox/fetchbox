"""Which of the API's changes are harmless: they add, look, search, pause or resume,
answer, choose, test or preview, and never delete anything or change a setting, a user or a
file. Marked on each operation in the API description (``x-fetchbox-harmless``), for apps
and AI assistants to tell what they may do without asking the person first. Not on the list:
not harmless (a route added later included, until it's reviewed and added here). What's sent
can still make a harmless one delete (``delete_files``, Redownload's default): an app checks
that too."""

from __future__ import annotations

import re
from typing import Any

ID = r"[^/]+"

SAFE: tuple[tuple[str, str], ...] = (
    ("PUT", rf"/albums/{ID}/edition"),
    ("PATCH", r"/auth/me"),
    ("POST", r"/blocklist"),
    ("POST", rf"/destinations/{ID}/check"),
    ("POST", rf"/download-clients/{ID}/(test|ip-check)"),
    ("POST", r"/download-rules/preview"),
    ("POST", r"/downloads/(other|pause-all|resume-all|reorder)"),
    ("PATCH", rf"/downloads/{ID}"),
    ("POST", rf"/downloads/{ID}/(download-again|pause|recheck|resume)"),
    ("POST", r"/grabs"),
    ("POST", rf"/imports/{ID}/retry"),
    ("POST", rf"/indexers/{ID}/test"),
    ("POST", rf"/jobs/{ID}/(cancel|retry)"),
    ("POST", r"/library/(check|scan|import|migrate/scan|migrate/apply)"),
    ("POST", rf"/library/naming/{ID}/preview"),
    ("POST", rf"/media-servers/{ID}/test"),
    ("POST", r"/music/(artists|want|want-later)"),
    ("POST", r"/naming-templates/preview"),
    ("POST", r"/notices/read"),
    ("POST", rf"/notifications/targets/{ID}/test"),
    ("POST", rf"/plugins/kinds/{ID}/naming/preview"),
    ("POST", rf"/plugins/kinds/{ID}/titles"),
    ("PUT", rf"/plugins/titles/{ID}/(monitored|qualities)"),
    ("POST", rf"/plugins/titles/{ID}/(refresh|search)"),
    ("POST", rf"/plugins/{ID}/(actions|choosers)/{ID}/{ID}"),
    ("POST", rf"/plugins/{ID}/settings/{ID}/test"),
    ("POST", rf"/quality-profiles/{ID}/evaluate"),
    ("POST", rf"/release-scoring/{ID}/(paste|resolve|try)"),
    ("POST", r"/requests"),
    ("POST", r"/requests/files/link"),
    ("POST", rf"/requests/{ID}/(approve|ask-keep|cancel|decline|restore)"),
    ("POST", r"/storage/test-folder"),
    ("POST", r"/system/selftest"),
    ("POST", r"/titles"),
    ("PATCH", rf"/titles/{ID}"),
    ("PUT", rf"/titles/{ID}/albums/{ID}/songs"),
    ("PUT", rf"/titles/{ID}/(background|picture|keep)"),
    ("POST", rf"/titles/{ID}/keep/extend"),
    ("POST", rf"/titles/{ID}/(refresh|rescan|search|versions)"),
    ("PATCH", rf"/titles/{ID}/seasons/{ID}"),
    ("POST", rf"/titles/{ID}/seasons/{ID}/(search|redownload)"),
    ("POST", r"/trending/(match|read)"),
    ("POST", r"/upgrades/(confirm|dismiss)"),
    ("POST", rf"/users/{ID}/(notify-test|watchlist/check)"),
    ("PATCH", rf"/wanted/{ID}"),
    ("POST", rf"/wanted/{ID}/(search|unlock|redownload)"),
    ("POST", r"/watchlist/(sync|lists|trakt|accounts/from-server)"),
    ("POST", rf"/watchlist/items/{ID}/(approve|dismiss)"),
)

_SAFE = [(m, re.compile(rf"^{p}$")) for m, p in SAFE]
API = "/api/v1"


def harmless(method: str, path: str) -> bool:
    """An API change (its method, and its path under /api/v1) on the harmless list."""
    m = method.upper()
    return m == "GET" or any(m == sm and rx.match(path) for sm, rx in _SAFE)


def mark(schema: dict[str, Any]) -> dict[str, Any]:
    """The API description, each harmless change marked ``x-fetchbox-harmless: true``."""
    for path, ops in (schema.get("paths") or {}).items():
        if not path.startswith(API):
            continue
        filled = re.sub(r"\{[^}]+\}", "x1", path[len(API) :])
        for method, op in ops.items():
            if method in ("post", "put", "patch", "delete") and harmless(method, filled):
                op["x-fetchbox-harmless"] = True
    return schema
