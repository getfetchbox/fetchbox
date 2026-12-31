"""For assistants that connect over the internet (Claude's phone and web apps): fetchbox-mcp
at a public HTTPS address, each person signing in with their own Fetchbox account.

The assistant finds out where to sign in (OAuth 2.1: it registers itself, then opens this
server's sign-in page). The page asks for a Fetchbox username and password, signs in to
Fetchbox with them, and keeps that Fetchbox session (never the password) for the tokens it
gives the assistant. Each request then reaches Fetchbox as that person: an admin can do
what an admin can, a friend or family member browse and request. Fetchbox signing them out
ends it: the assistant is told to connect again.

    fetchbox-mcp --public-url https://mcp.example.com      # behind a reverse proxy (HTTPS)
"""

from __future__ import annotations

import html
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from fetchbox_mcp.server import Fetchbox, build

ACCESS_SECONDS = 3600  # an hour; then refreshed
REFRESH_SECONDS = 60 * 24 * 3600  # 60 days unused, then sign in again
CODE_SECONDS = 300
PENDING_SECONDS = 900  # the sign-in page, open this long


class Store:
    """What must outlive a restart (the assistants registered, the tokens given, and each
    sign-in's Fetchbox session), in one JSON file only its owner can read."""

    def __init__(self, path: Path | None):
        self.path = path
        self.data: dict[str, dict[str, Any]] = {
            "clients": {}, "access": {}, "refresh": {}, "people": {}
        }  # fmt: skip
        if path and path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            for k in self.data:
                self.data[k] = dict(loaded.get(k) or {})

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)

    def prune(self) -> None:
        now = time.time()
        for k in ("access", "refresh"):
            self.data[k] = {
                t: v
                for t, v in self.data[k].items()
                if not v.get("expires_at") or v["expires_at"] > now
            }
        alive = {v.get("subject") for k in ("access", "refresh") for v in self.data[k].values()}
        self.data["people"] = {s: p for s, p in self.data["people"].items() if s in alive}


class Provider:
    """The OAuth side: registering assistants, the sign-in page's codes, and tokens."""

    def __init__(self, store: Store, public_url: str):
        self.store = store
        self.public_url = public_url.rstrip("/")
        self.pending: dict[str, tuple[float, str, AuthorizationParams]] = {}
        self.codes: dict[str, AuthorizationCode] = {}

    # (registering an assistant)
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        c = self.store.data["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        assert client_info.client_id
        self.store.data["clients"][client_info.client_id] = client_info.model_dump(mode="json")
        self.store.save()

    # (the sign-in page)
    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        ticket = secrets.token_urlsafe(24)
        assert client.client_id
        self.pending[ticket] = (now + PENDING_SECONDS, client.client_id, params)
        return f"{self.public_url}/signin?ticket={ticket}"

    def signed_in(self, ticket: str, username: str, cookies: dict[str, str]) -> str:
        """The sign-in page's success: a code for the assistant, where to send it back."""
        _, client_id, params = self.pending.pop(ticket)
        subject = secrets.token_urlsafe(16)
        self.store.data["people"][subject] = {"username": username, "cookies": cookies}
        self.store.save()
        code = secrets.token_urlsafe(32)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + CODE_SECONDS,
            client_id=client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource or f"{self.public_url}/mcp",  # (for this server only)
            subject=subject,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        c = self.codes.get(authorization_code)
        if c and c.client_id == client.client_id and c.expires_at > time.time():
            return c
        return None

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        self.codes.pop(authorization_code.code, None)
        return self._tokens(client, authorization_code.scopes, authorization_code.subject,
                            authorization_code.resource)  # fmt: skip

    def _tokens(
        self, client: OAuthClientInformationFull, scopes: list[str], subject: str | None,
        resource: str | None,
    ) -> OAuthToken:  # fmt: skip
        assert client.client_id
        now = int(time.time())
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        base = {"client_id": client.client_id, "scopes": scopes, "subject": subject,
                "resource": resource}  # fmt: skip
        self.store.data["access"][access] = base | {"expires_at": now + ACCESS_SECONDS}
        self.store.data["refresh"][refresh] = base | {"expires_at": now + REFRESH_SECONDS}
        self.store.prune()
        self.store.save()
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_SECONDS,
                          refresh_token=refresh, scope=" ".join(scopes) or None)  # fmt: skip

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        r = self.store.data["refresh"].get(refresh_token)
        if not r or r["client_id"] != client.client_id or r["expires_at"] < time.time():
            return None
        if r.get("subject") not in self.store.data["people"]:
            return None  # (signed out of Fetchbox meanwhile)
        return RefreshToken(token=refresh_token, **r)

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        self.store.data["refresh"].pop(refresh_token.token, None)  # (each used once)
        return self._tokens(client, scopes or refresh_token.scopes, refresh_token.subject,
                            refresh_token.resource)  # fmt: skip

    async def load_access_token(self, token: str) -> AccessToken | None:
        a = self.store.data["access"].get(token)
        if not a or a["expires_at"] < time.time():
            return None
        if a.get("subject") not in self.store.data["people"]:
            return None
        return AccessToken(token=token, **a)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        self.forget(token.subject)

    def forget(self, subject: str | None) -> None:
        """A sign-in over: its tokens and its Fetchbox session gone."""
        for k in ("access", "refresh"):
            self.store.data[k] = {t: v for t, v in self.store.data[k].items()
                                  if v.get("subject") != subject}  # fmt: skip
        self.store.data["people"].pop(subject or "", None)
        self.store.save()


class PerPerson:
    """Fetchbox as the person whose request this is (their sign-in's session)."""

    def __init__(self, url: str, provider: Provider, transport: httpx.AsyncBaseTransport | None):
        self.url, self.provider, self.transport = url, provider, transport
        self.open: dict[str, Fetchbox] = {}

    def _theirs(self) -> tuple[str, Fetchbox]:
        token = get_access_token()
        subject = token.subject if token else None
        person = self.provider.store.data["people"].get(subject or "")
        if not subject or not person:
            raise ToolError("Not signed in to Fetchbox: connect Fetchbox again in your assistant")
        fb = self.open.get(subject)
        if fb is None:
            fb = Fetchbox(self.url, transport=self.transport, session=True)
            for name, value in person["cookies"].items():
                fb.http.cookies.set(name, value)
            self.open[subject] = fb
        return subject, fb

    async def call(self, method: str, path: str, *, params: Any = None, body: Any = None) -> Any:
        subject, fb = self._theirs()
        try:
            return await fb.call(method, path, params=params, body=body)
        except ToolError:
            if fb.signed_out:
                self.open.pop(subject, None)
                self.provider.forget(subject)
            raise
        finally:
            jar = dict(fb.http.cookies.items())
            person = self.provider.store.data["people"].get(subject)
            if person is not None and jar != person["cookies"]:  # (Fetchbox renewed it)
                person["cookies"] = jar
                self.provider.store.save()

    async def get(self, path: str, **params: Any) -> Any:
        q = {k: v for k, v in params.items() if v is not None}
        return await self.call("GET", path, params=q)

    async def post(self, path: str, body: Any = None, **params: Any) -> Any:
        q = {k: v for k, v in params.items() if v is not None}
        return await self.call("POST", path, params=q or None, body=body)


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in to Fetchbox</title><style>
:root{{color-scheme:light dark;--bg:#f6f7f9;--card:#fff;--fg:#1d2330;--muted:#5d6575;
--line:#d5d9e0;--accent:#2f6fde;--bad:#b42318}}
@media (prefers-color-scheme:dark){{:root{{--bg:#12151b;--card:#1b2029;--fg:#e8ebf0;
--muted:#9aa3b2;--line:#2e3542;--accent:#6c9cf0;--bad:#f97066}}}}
*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;
background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
padding:16px}}main{{width:100%;max-width:380px;background:var(--card);border:1px solid var(--line);
border-radius:12px;padding:28px}}h1{{font-size:1.3rem;margin:0 0 4px}}p{{color:var(--muted);
margin:0 0 20px}}label{{display:block;font-weight:600;margin:14px 0 6px}}input{{width:100%;
padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:transparent;
color:inherit;font:inherit}}button{{margin-top:22px;width:100%;padding:11px;border:0;
border-radius:8px;background:#2f6fde;color:#fff;font:inherit;font-weight:600;
cursor:pointer}}.bad{{color:var(--bad);margin:16px 0 0}}</style></head><body><main>
<h1>Sign in to Fetchbox</h1><p>Your assistant asks to use your Fetchbox. It can do what
your account can, and asks you before deleting anything or changing settings.</p>
<form method="post" action="signin"><input type="hidden" name="ticket" value="{ticket}">
<label for="u">Username</label><input id="u" name="username" autocomplete="username"
required value="{username}"><label for="p">Password</label><input id="p" name="password"
type="password" autocomplete="current-password" required><button>Sign in</button>{error}
</form></main></body></html>"""


def page(ticket: str, username: str = "", error: str = "", status: int = 200) -> HTMLResponse:
    bad = f'<p class="bad" role="alert">{html.escape(error)}</p>' if error else ""
    return HTMLResponse(
        PAGE.format(ticket=html.escape(ticket), username=html.escape(username), error=bad),
        status_code=status,
        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                 "frame-ancestors 'none'"},
    )  # fmt: skip


def build_remote(
    url: str,
    public_url: str,
    *,
    state: Path | None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[MCPServer, Provider]:
    public_url = public_url.rstrip("/")
    provider = Provider(Store(state), public_url)
    api = PerPerson(url, provider, transport)
    auth = AuthSettings(
        issuer_url=public_url,
        resource_server_url=f"{public_url}/mcp",
        client_registration_options=ClientRegistrationOptions(enabled=True),
        revocation_options=RevocationOptions(enabled=True),
        validate_token_resource=True,  # (a token issued for another server: refused)
    )
    mcp = build(api, auth=auth, auth_server_provider=provider)

    @mcp.custom_route("/signin", methods=["GET", "POST"])  # type: ignore[untyped-decorator]
    async def signin(request: Request) -> Response:
        if request.method == "GET":
            ticket = request.query_params.get("ticket", "")
            if ticket not in provider.pending:
                return page("", error="This sign-in has expired: start again from your assistant.",
                            status=400)  # fmt: skip
            return page(ticket)
        form = await request.form()
        ticket, username = str(form.get("ticket", "")), str(form.get("username", "")).strip()
        password = str(form.get("password", ""))
        if ticket not in provider.pending or provider.pending[ticket][0] < time.time():
            return page("", error="This sign-in has expired: start again from your assistant.",
                        status=400)  # fmt: skip
        fb = Fetchbox(url, transport=transport, session=True)
        try:
            r = await fb.http.post("/auth/login", json={"username": username, "password": password,
                                                         "remember": True})  # fmt: skip
        except httpx.HTTPError:
            return page(ticket, username, "Fetchbox can't be reached right now.", status=502)
        finally:
            await fb.http.aclose()
        if r.status_code >= 400:
            return page(ticket, username, "Wrong username or password.", status=401)
        where = provider.signed_in(ticket, username, dict(fb.http.cookies.items()))
        return RedirectResponse(where, status_code=302)

    return mcp, provider


def security(public_url: str, port: int) -> TransportSecuritySettings:
    """Requests for the public address (through the proxy) or this computer's."""
    pub = urlparse(public_url)
    return TransportSecuritySettings(
        allowed_hosts=[pub.netloc, f"127.0.0.1:{port}", f"localhost:{port}"],
        allowed_origins=[f"{pub.scheme}://{pub.netloc}", f"http://127.0.0.1:{port}",
                         f"http://localhost:{port}"],
    )  # fmt: skip
