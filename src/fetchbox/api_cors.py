"""Web pages on other websites calling the API from a browser (CORS), when Settings > Apps
allows it: any website, or those listed. Off by default (a browser then blocks them, as
always). Only for /api/; never with the browser's sign-in cookie (no
Access-Control-Allow-Credentials: a page elsewhere can't act as whoever's signed in here),
so a request still needs an API key. Read from the settings on each request: a change
counts at once. Pure ASGI, as SecurityHeaders.
"""

from __future__ import annotations

from typing import Any

PREFLIGHT_MAX_AGE = b"600"
METHODS = b"GET, POST, PUT, PATCH, DELETE"
EXPOSED = b"ETag, Location, Retry-After"


def _header(scope: dict[str, Any], name: bytes) -> bytes | None:
    for k, v in scope.get("headers", []):
        if k.lower() == name:
            return bytes(v)
    return None


def allowed_origin(scope: dict[str, Any], origin: bytes) -> bytes | None:
    """What Access-Control-Allow-Origin says for this website: * (any), it (listed), or
    nothing (not allowed, or the settings not read yet)."""
    config = getattr(getattr(scope.get("app"), "state", None), "config", None)
    net = getattr(getattr(config, "current", None), "network", None)
    mode = getattr(net, "api_websites", "none")
    if mode == "any":
        return b"*"
    if mode == "listed":
        want = origin.decode("latin-1").strip().rstrip("/").lower()
        if want in (getattr(net, "api_website_list", None) or []):
            return origin
    return None


class ApiCors:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not str(scope.get("path", "")).startswith("/api/"):
            await self.app(scope, receive, send)
            return
        origin = _header(scope, b"origin")
        allow = allowed_origin(scope, origin) if origin else None
        if allow is None:
            await self.app(scope, receive, send)
            return
        if scope["method"] == "OPTIONS" and _header(scope, b"access-control-request-method"):
            # the browser asking first: yes, with what it may send (its own headers back:
            # an API key, If-Match, Idempotency-Key...)
            asked = _header(scope, b"access-control-request-headers") or b""
            headers = [
                (b"access-control-allow-origin", allow),
                (b"access-control-allow-methods", METHODS),
                (b"access-control-max-age", PREFLIGHT_MAX_AGE),
                (b"vary", b"Origin"),
            ]
            if asked:
                headers.append((b"access-control-allow-headers", asked))
            await send({"type": "http.response.start", "status": 204, "headers": headers})
            await send({"type": "http.response.body", "body": b""})
            return

        async def with_cors(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = [h for h in message.get("headers", [])
                           if h[0].lower() != b"access-control-allow-origin"]  # fmt: skip
                headers += [
                    (b"access-control-allow-origin", allow),
                    (b"access-control-expose-headers", EXPOSED),
                    (b"vary", b"Origin"),
                ]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_cors)
