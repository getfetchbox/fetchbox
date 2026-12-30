"""fetchbox-mcp for assistants over the internet (--public-url): the whole OAuth sign-in as
an assistant does it (register, the sign-in page, the code, tokens, refreshing), then tools
as the person who signed in, against a real Fetchbox; signing out of Fetchbox ends it."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from fetchbox_mcp.remote import build_remote, security
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_mcp import DUNE

CALLBACK = "http://127.0.0.1:9/callback"


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@asynccontextmanager
async def _serving(server: Running, state: Path, port: int = 0) -> AsyncIterator[str]:
    port = port or _port()
    public = f"http://127.0.0.1:{port}"
    mcp, _ = build_remote("http://test", public, state=state,
                          transport=httpx.ASGITransport(app=server.app))  # fmt: skip
    app = mcp.streamable_http_app(transport_security=security(public, port))
    web = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(web.serve())
    for _ in range(100):
        if web.started:
            break
        await asyncio.sleep(0.05)
    try:
        yield public
    finally:
        web.should_exit = True
        await task


async def _sign_in(public: str, username: str, password: str) -> dict[str, Any]:
    """What an assistant does: register, open the sign-in page, trade the code for tokens."""
    async with httpx.AsyncClient(base_url=public) as h:
        meta = (await h.get("/.well-known/oauth-authorization-server")).json()
        assert meta["registration_endpoint"].endswith("/register")
        reg = await h.post("/register", json={
            "client_name": "An assistant", "redirect_uris": [CALLBACK],
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "token_endpoint_auth_method": "none"})  # fmt: skip
        assert reg.status_code == 201, reg.text
        client_id = reg.json()["client_id"]
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(
            b"="
        )
        r = await h.get("/authorize", params={
            "response_type": "code", "client_id": client_id, "redirect_uri": CALLBACK,
            "code_challenge": challenge.decode(), "code_challenge_method": "S256",
            "state": "s1"})  # fmt: skip
        assert r.status_code == 302, r.text
        page = await h.get(r.headers["location"])
        assert page.status_code == 200 and "Sign in to Fetchbox" in page.text
        ticket = re.search(r'name="ticket" value="([^"]+)"', page.text)
        assert ticket
        r = await h.post("/signin", data={"ticket": ticket[1], "username": username,
                                          "password": password})  # fmt: skip
        if r.status_code != 302:
            return {"refused": r.status_code, "page": r.text}
        back = urlparse(r.headers["location"])
        q = parse_qs(back.query)
        assert f"{back.scheme}://{back.netloc}{back.path}" == CALLBACK and q["state"] == ["s1"]
        tok = await h.post("/token", data={
            "grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": CALLBACK,
            "client_id": client_id, "code_verifier": verifier})  # fmt: skip
        assert tok.status_code == 200, tok.text
        return dict(tok.json()) | {"client_id": client_id}


@asynccontextmanager
async def _assistant(public: str, token: str) -> AsyncIterator[Client]:
    http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    async with Client(streamable_http_client(f"{public}/mcp", http_client=http)) as c:
        yield c


async def _call(c: Client, tool: str, **args: Any) -> tuple[bool, Any]:
    r = await c.call_tool(tool, args)
    text = "".join(getattr(b, "text", "") for b in r.content)
    try:
        return bool(r.is_error), json.loads(text)
    except ValueError:
        return bool(r.is_error), text


async def _set_password(server: Running, password: str) -> str:
    await server.app.state.auth.set_password(password)
    return "admin"


async def test_signing_in_and_using_it(
    server: Running, c: httpx.AsyncClient, fakes: Fakes, tmp_path: Path
) -> None:
    name = await _set_password(server, "a-long-admin-pass")
    state = tmp_path / "mcp" / "state.json"
    port = _port()
    async with _serving(server, state, port) as public:
        # without a token: told where to sign in
        async with httpx.AsyncClient() as h:
            r = await h.post(f"{public}/mcp", json={})
            assert r.status_code == 401 and "resource_metadata" in r.headers["www-authenticate"]
        bad = await _sign_in(public, name, "wrong")
        assert bad["refused"] == 401 and "Wrong username or password" in bad["page"]
        tokens = await _sign_in(public, name, "a-long-admin-pass")
        async with _assistant(public, tokens["access_token"]) as a:
            err, found = await _call(a, "search", query="Dune", kind="movie")
            assert not err and any(m["tmdb_id"] == DUNE for m in found["movies"])
            err, added = await _call(a, "add_movie_or_show", kind="movie", tmdb_id=DUNE,
                                     search_now=False)  # fmt: skip
            assert not err, added
        acts = (await c.get("/activity")).json()["items"]
        assert any(x["actor"] == name and "Dune" in x["message"] for x in acts)

        # the state file: only its owner reads it, and never the password
        assert "a-long-admin-pass" not in state.read_text()
        if not sys.platform.startswith("win"):
            assert state.stat().st_mode & 0o077 == 0

        # refreshed tokens work; the old refresh token is used up
        async with httpx.AsyncClient(base_url=public) as h:
            r = await h.post("/token", data={"grant_type": "refresh_token",
                                             "refresh_token": tokens["refresh_token"],
                                             "client_id": tokens["client_id"]})  # fmt: skip
            assert r.status_code == 200, r.text
            fresh = r.json()
            again = await h.post("/token", data={"grant_type": "refresh_token",
                                                 "refresh_token": tokens["refresh_token"],
                                                 "client_id": tokens["client_id"]})  # fmt: skip
            assert again.status_code == 400
        async with _assistant(public, fresh["access_token"]) as a:
            err, lib = await _call(a, "library", name="dune")
            assert not err and len(lib["titles"]) == 1

    # a restart keeps the sign-in
    # (at the same address: a token is for this server only)
    async with (
        _serving(server, state, port) as public,
        _assistant(public, fresh["access_token"]) as a,
    ):
        err, lib = await _call(a, "library", name="dune")
        assert not err and len(lib["titles"]) == 1, lib


async def test_signed_out_of_fetchbox_ends_it(
    server: Running, c: httpx.AsyncClient, fakes: Fakes, tmp_path: Path
) -> None:
    name = await _set_password(server, "a-long-admin-pass")
    async with _serving(server, tmp_path / "state.json") as public:
        tokens = await _sign_in(public, name, "a-long-admin-pass")
        # Fetchbox ends every session of theirs (as a password change does)
        from sqlalchemy import delete

        from fetchbox.modules.auth.models import AuthSession

        async with server.app.state.fb.db.sessionmaker() as s:
            await s.execute(delete(AuthSession))
            await s.commit()
        async with _assistant(public, tokens["access_token"]) as a:
            err, said = await _call(a, "library")
            assert err and "sign-in has ended" in said
        # and its tokens are gone: the assistant has to sign in again
        async with httpx.AsyncClient() as h:
            bearer = {"Authorization": f"Bearer {tokens['access_token']}"}
            r = await h.post(f"{public}/mcp", json={}, headers=bearer)
            assert r.status_code == 401


async def test_a_friend_signs_in_as_themselves(
    server: Running, c: httpx.AsyncClient, fakes: Fakes, tmp_path: Path
) -> None:
    from tests.test_requests import requester

    async def media_server() -> tuple[str, str]:
        return ("plex", "Plex")

    server.app.state.integrations.media_server = media_server
    async with requester(server, c, "Sam"), _serving(server, tmp_path / "s.json") as public:
        tokens = await _sign_in(public, "Sam", "family-pass")
        async with _assistant(public, tokens["access_token"]) as a:
            err, asked = await _call(a, "request", kind="movie", name="Dune", tmdb_id=DUNE)
            assert not err, asked
            err, said = await _call(a, "library")
            assert err and "This account isn't allowed" in said


def test_public_url_must_be_https(monkeypatch: pytest.MonkeyPatch) -> None:
    from fetchbox_mcp.server import main

    with pytest.raises(SystemExit, match="https"):
        main(["--public-url", "http://mcp.example.com"])
