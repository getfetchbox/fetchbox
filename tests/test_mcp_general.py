"""fetchbox-mcp's whole-API tools: what's harmless is a reviewed list (every other change,
a new endpoint too, needs the person's say-so); what's sent is looked at (delete_files,
keeping that ends in deletion, a Redownload that deletes); paths are Fetchbox's own; and the
destructive tool does nothing without a yes, asked by fetchbox-mcp itself where the
assistant can show it."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import Client, types

from fetchbox_mcp.general import SAFE, clean_path, why_destructive
from fetchbox_mcp.server import Fetchbox, build
from tests.conftest import Running
from tests.pipeline import Fakes
from tests.test_mcp import DUNE, _key

SPEC = json.loads((Path(__file__).parent.parent / "web" / "openapi.json").read_text("utf-8"))
CHANGES = [
    (m.upper(), p.removeprefix("/api/v1"))
    for p, ops in SPEC["paths"].items()
    for m in ops
    if m in ("post", "put", "patch", "delete")
]


def _filled(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x1", path)


# ---- what's harmless, and what isn't --------------------------------------------------------


def test_every_harmless_entry_is_a_real_endpoint() -> None:
    """(a typo in the list would quietly make nothing harmless, or the wrong thing)"""
    for method, pattern in SAFE:
        rx = re.compile(rf"^{pattern}$")
        assert any(m == method and rx.match(_filled(p)) for m, p in CHANGES), (method, pattern)


@pytest.mark.parametrize(("method", "path"), [c for c in CHANGES if c[0] == "DELETE"])
def test_every_delete_needs_a_yes(method: str, path: str) -> None:
    assert why_destructive(method, _filled(path), None, None)


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/titles/remove"), ("POST", "/downloads/x1/delete-files"),
    ("POST", "/downloads/leftovers/clean"), ("POST", "/downloads/unlinked/remove"),
    ("POST", "/titles/x1/keep/delete"), ("POST", "/system/reset-data"),
    ("POST", "/system/shutdown"), ("POST", "/system/updates/install"),
    ("PATCH", "/system/config"), ("POST", "/backups/x1/restore"), ("POST", "/config/import"),
    ("POST", "/config/export"), ("POST", "/auth/keys"), ("PATCH", "/auth/keys/x1"),
    ("POST", "/auth/keys/x1/rotate"), ("POST", "/users"), ("PATCH", "/users/x1"),
    ("POST", "/users/x1/sign-out"), ("POST", "/library/rename/movie"),
    ("POST", "/library/check/forget"), ("PUT", "/library/naming/movie"),
    ("PUT", "/titles/x1/folder"), ("POST", "/requests/x1/done"), ("POST", "/requests/x1/keep"),
    ("POST", "/plugins/install"), ("POST", "/plugins/install-url"), ("PATCH", "/plugins/x1"),
    ("PUT", "/plugins/x1/settings/x1"), ("POST", "/plugins/x1/update"),
    ("POST", "/plugins/kinds/x1/rename"), ("POST", "/indexers"), ("PATCH", "/indexers/x1"),
    ("POST", "/download-clients"), ("PATCH", "/download-clients/x1"),
    ("POST", "/media-servers"), ("POST", "/quality-profiles"), ("PATCH", "/quality-profiles/x1"),
    ("POST", "/custom-formats"), ("POST", "/destinations"), ("PATCH", "/destinations/x1"),
    ("POST", "/notifications/targets"), ("PUT", "/downloads/limits"),
    ("POST", "/titles/x1/unwant"), ("POST", "/release-scoring/update"),
    ("PATCH", "/automation/schedules/x1"), ("POST", "/backups/upload"),
    ("POST", "/a/new/endpoint/nobody/reviewed"),
])  # fmt: skip
def test_what_needs_a_yes(method: str, path: str) -> None:
    assert why_destructive(method, path, None, {}), (method, path)


@pytest.mark.parametrize(("method", "path", "body"), [
    ("POST", "/titles", {"kind": "movie", "tmdb_id": 1}),
    ("PATCH", "/titles/x1", {"profile_id": "p"}),
    ("POST", "/titles/x1/search", None), ("POST", "/downloads/x1/pause", None),
    ("POST", "/requests/x1/approve", {}), ("POST", "/watchlist/sync", None),
    ("PUT", "/titles/x1/keep", {"mode": "forever"}),
    ("PUT", "/titles/x1/albums/a1/songs", {"songs": [], "delete_files": False}),
    ("POST", "/wanted/x1/redownload", {"blocklist": True, "delete_file": False}),
    ("POST", "/titles/x1/seasons/1/redownload", {"delete_file": False}),
    ("POST", "/plugins/subtitles/actions/subs/find_missing", {"item": "t1"}),
    ("POST", "/requests", {"kind": "movie", "keep": "watched"}),
    ("POST", "/requests/x1/approve", {"keep": "forever"}),
    ("POST", "/wanted/x1/unlock", {}),
    ("POST", "/requests/x1/cancel", None),
])  # fmt: skip
def test_what_is_harmless(method: str, path: str, body: Any) -> None:
    assert why_destructive(method, path, None, body) is None


@pytest.mark.parametrize(("method", "path", "query", "body"), [
    ("PUT", "/titles/x1/albums/a1/songs", None, {"songs": [], "delete_files": True}),
    ("POST", "/wanted/x1/redownload", None, None),  # (its default deletes the file)
    ("POST", "/wanted/x1/redownload", None, {"blocklist": True}),
    ("POST", "/titles/x1/seasons/1/redownload", None, {}),
    ("PUT", "/titles/x1/keep", None, {"mode": "days", "days": 3}),
    ("PUT", "/titles/x1/keep", None, {"mode": "watched"}),
    ("POST", "/titles", None, {"kind": "movie", "tmdb_id": 1, "keep": {"mode": "days", "days": 2}}),
    ("POST", "/titles/x1/search", {"delete_files": "true"}, None),
    ("POST", "/requests/x1/approve", None, {"options": [{"delete_from_disk": 1}]}),
    ("POST", "/requests/x1/approve", None, {"keep": "days", "keep_days": 7}),
    ("POST", "/requests/x1/approve", None, {"keep": "watched"}),
    ("POST", "/wanted/x1/unlock", None, {"delete_file": True}),
])  # fmt: skip
def test_what_is_sent_counts(method: str, path: str, query: Any, body: Any) -> None:
    assert why_destructive(method, path, query, body)


@pytest.mark.parametrize("bad", [
    "http://evil.example/x", "//evil.example/api", "titles", "/titles/../auth/keys",
    "/titles/%2e%2e/auth", "/titles/%2F..", "/titles?limit=1", "/titles#x", "/a b",
    "/titles/{title_id}", "\\titles", "/titles/\x00", "https://example.com",
])  # fmt: skip
def test_only_fetchboxs_own_paths(bad: str) -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError):
        clean_path(bad)


def test_paths_as_given() -> None:
    assert clean_path("/titles/01ABC") == "/titles/01ABC"
    assert clean_path("/api/v1/titles/01ABC/") == "/titles/01ABC"
    assert clean_path(" /system/status ") == "/system/status"


# ---- against a real Fetchbox ----------------------------------------------------------------


@asynccontextmanager
async def _assistant(
    server: Running,
    key: str,
    answer: str | None = None,
    asked: list[str] | None = None,
    mode: str = "auto",
) -> AsyncIterator[Client]:
    """An assistant; with ``answer`` it can show fetchbox-mcp's own question, answered so.
    ``mode``: "legacy", an older assistant's protocol (the question sent mid-call); "auto",
    the newest (the call answered "input required", then made again with the answer)."""
    kw: dict[str, Any] = {"mode": mode}
    if answer is not None:

        async def elicit(_ctx: Any, params: types.ElicitRequestParams) -> types.ElicitResult:
            if asked is not None:
                asked.append(params.message)
            content = {"go_ahead": True} if answer == "accept" else None
            return types.ElicitResult(action=answer, content=content)  # type: ignore[arg-type]

        kw["elicitation_callback"] = elicit
    fb = Fetchbox("http://test", key, transport=httpx.ASGITransport(app=server.app))
    async with Client(build(fb), **kw) as client:
        yield client


async def _call(client: Client, tool: str, **args: Any) -> tuple[bool, Any]:
    r = await client.call_tool(tool, args)
    text = "".join(getattr(b, "text", "") for b in r.content)
    try:
        return bool(r.is_error), json.loads(text)
    except ValueError:
        return bool(r.is_error), text


async def _dune(c: httpx.AsyncClient) -> str:
    r = await c.post("/titles", json={"kind": "movie", "tmdb_id": DUNE, "search": False})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def test_finding_and_reading(server: Running, c: httpx.AsyncClient, fakes: Fakes) -> None:
    async with _assistant(server, await _key(c, ["*"])) as a:
        tools = {t.name: t for t in (await a.list_tools()).tools}
        assert tools["api_call_destructive"].annotations.destructive_hint is True
        assert tools["api_call"].annotations.destructive_hint is False
        assert "ctx" not in json.dumps(tools["api_call_destructive"].input_schema)
        err, found = await _call(a, "api_endpoints", search="indexer test")
        assert not err, found
        row = next(e for e in found["endpoints"] if e["path"] == "/indexers/{indexer_id}/test")
        assert row["method"] == "POST" and row["tool"] == "api_call"
        err, found = await _call(a, "api_endpoints", search="delete title")
        row = next(e for e in found["endpoints"]
                   if e["method"] == "DELETE" and e["path"] == "/titles/{title_id}")  # fmt: skip
        assert row["tool"] == "api_call_destructive" and "parameters" in row
        err, found = await _call(a, "api_endpoints", search="login")
        assert all(not e["path"].startswith("/auth/login") for e in found["endpoints"]
                   if isinstance(found["endpoints"], list))  # fmt: skip
        err, status = await _call(a, "api_call", method="GET", path="/system/status")
        assert not err and status["version"]
        dune = {"kind": "movie", "tmdb_id": DUNE, "search": False}
        err, added = await _call(a, "api_call", method="POST", path="/titles", body=dune)
        assert not err and added["tmdb_id"] == DUNE, added


async def test_nothing_destructive_through_the_everyday_tool(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    tid = await _dune(c)
    async with _assistant(server, await _key(c, ["*"])) as a:
        for method, path, body in [
            ("DELETE", f"/titles/{tid}", None),
            ("POST", "/titles/remove", {"ids": [tid], "delete_files": True}),
            ("PATCH", "/system/config", {"tmdb": {"api_key": "x"}}),
            ("POST", "/system/reset-data", None),
            ("PUT", f"/titles/{tid}/keep", {"mode": "days", "days": 1}),
        ]:
            err, said = await _call(a, "api_call", method=method, path=path, body=body)
            assert err and "needs the person's say-so" in said and "api_call_destructive" in said, (
                said
            )
        for path in ("/auth/login", "/events/stream", "/system/tray/requests", "/sign-in/plex"):
            err, said = await _call(a, "api_call", method="POST", path=path)
            assert err and "Not through this tool" in said, (path, said)
        err, said = await _call(a, "api_call", method="GET", path="http://evil.example/x")
        assert err and "Not a Fetchbox API path" in said
    t = await c.get(f"/titles/{tid}")
    assert t.status_code == 200  # (still there: nothing was removed)
    keep = (await c.get(f"/titles/{tid}/keep")).json()
    assert keep["mode"] == "forever", keep


async def test_the_destructive_tool_needs_a_yes(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    tid = await _dune(c)
    key = await _key(c, ["*"])
    args = {"method": "DELETE", "path": f"/titles/{tid}",
            "what_will_happen": "Remove Dune from the library (its files kept)"}  # fmt: skip
    async with _assistant(server, key) as a:
        err, said = await _call(a, "api_call_destructive", **args, user_agreed=False)
        assert err and "ask the person first" in said
        err, said = await _call(a, "api_call_destructive", **args | {"what_will_happen": "ok"},
                                user_agreed=True)  # fmt: skip
        assert err, "too short to say what will happen"
    assert (await c.get(f"/titles/{tid}")).status_code == 200
    # an assistant that can show fetchbox-mcp's own question: they say no, nothing happens
    asked: list[str] = []
    async with _assistant(server, key, answer="decline", asked=asked) as a:
        err, said = await _call(a, "api_call_destructive", **args, user_agreed=True)
        assert err and "didn't confirm" in said
    assert (await c.get(f"/titles/{tid}")).status_code == 200
    assert "Remove Dune from the library" in asked[0] and f"DELETE /titles/{tid}" in asked[0]
    async with _assistant(server, key, answer="cancel") as a:
        err, said = await _call(a, "api_call_destructive", **args, user_agreed=True)
        assert err and "didn't confirm" in said
    assert (await c.get(f"/titles/{tid}")).status_code == 200
    # they say yes: done
    async with _assistant(server, key, answer="accept") as a:
        err, out = await _call(a, "api_call_destructive", **args, user_agreed=True)
        assert not err, out
    assert (await c.get(f"/titles/{tid}")).status_code == 404
    # an assistant without such questions: the stated yes, and Claude's own permission prompt
    tid = await _dune(c)
    async with _assistant(server, key) as a:
        err, out = await _call(a, "api_call_destructive", **args | {"path": f"/titles/{tid}"},
                               user_agreed=True)  # fmt: skip
        assert not err, out
    assert (await c.get(f"/titles/{tid}")).status_code == 404


async def test_a_read_only_key_changes_nothing(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    tid = await _dune(c)
    ro = await _key(c, ["media:read", "discovery:read", "downloads:read", "library:read",
                        "profiles:read", "storage:read"])  # fmt: skip
    async with _assistant(server, ro, answer="accept") as a:
        err, lib = await _call(a, "api_call", method="GET", path="/titles")
        assert not err and lib["items"]
        err, said = await _call(a, "api_call", method="POST", path=f"/titles/{tid}/search")
        assert err and "isn't allowed" in said
        err, said = await _call(a, "api_call_destructive", method="DELETE", path=f"/titles/{tid}",
                                what_will_happen="Remove Dune from the library",
                                user_agreed=True)  # fmt: skip
        assert err and "isn't allowed" in said
    assert (await c.get(f"/titles/{tid}")).status_code == 200


async def test_long_answers_are_cut_short() -> None:
    def handle(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"id": i, "name": "x" * 200} for i in range(500)])

    fb = Fetchbox("http://fb", "fb_x", transport=httpx.MockTransport(handle))
    async with Client(build(fb)) as a:
        r = await a.call_tool("api_call", {"method": "GET", "path": "/history"})
    out = json.loads("".join(getattr(b, "text", "") for b in r.content))
    assert out["of"] == 500 and 0 < out["shown"] < 500 and "cut short" in out["note"]


@pytest.mark.parametrize("answer", ["decline", "cancel", "accept"])
async def test_an_older_assistants_question_too(
    server: Running, c: httpx.AsyncClient, fakes: Fakes, answer: str
) -> None:
    """(the older protocol: fetchbox-mcp sends its question in the middle of the call)"""
    tid = await _dune(c)
    asked: list[str] = []
    async with _assistant(server, await _key(c, ["*"]), answer=answer, asked=asked,
                          mode="legacy") as a:  # fmt: skip
        err, out = await _call(a, "api_call_destructive", method="DELETE", path=f"/titles/{tid}",
                               what_will_happen="Remove Dune from the library (files kept)",
                               user_agreed=True)  # fmt: skip
    assert asked and "Remove Dune from the library" in asked[0]
    gone = (await c.get(f"/titles/{tid}")).status_code == 404
    assert gone is (answer == "accept"), (answer, out)
    assert err is (answer != "accept")
