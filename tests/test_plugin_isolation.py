"""Each plugin in its own process (Fetchbox 0.22.0, API 1.12). Its permissions are enforced
(the network only to its listed hosts, redirects too, or any with none listed; library
files, notifications and library changes only when declared); on Linux its process is shut
in (no reading Fetchbox's database, no internet sockets, no programs); a process that ends,
hangs or grows too large is started again; and its assistant tools are offered through the
API."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
from typing import Any, ClassVar

import httpx
import pytest

from fetchbox.plugin import process as process_mod
from fetchbox.plugin.host import PluginLoadError
from fetchbox_plugin import Addon, Permission, Plugin, action, assistant_tool
from fetchbox_plugin.errors import PermissionDenied
from fetchbox_plugin.testing import fetchbox_app  # noqa: F401
from tests.conftest import Running
from tests.torrents import until


def _try(fn: Any) -> str:
    try:
        fn()
    except Exception as exc:
        return f"refused: {type(exc).__name__}"
    return "allowed"


class Prober(Addon):
    id = "prober"
    name = "Prober"

    @action("Try everything", on="library")
    async def everything(self, ctx: Any) -> dict[str, Any]:
        db = os.environ.get("PROBE_DB", "/nonexistent")
        out = {
            "fetchbox_db": _try(lambda: open(db, "rb").read(1)),  # noqa: SIM115
            "home": _try(lambda: os.listdir(os.path.expanduser("~"))),
            "write_tmp": _try(lambda: open("/tmp/fetchbox-plugin-probe", "w").write("x")),  # noqa: SIM115
            "internet": _try(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM)),
            "program": _try(lambda: subprocess.run([sys.executable, "-c", "0"], check=True)),
            "own_folder": _try(lambda: (ctx.folder / "mine.txt").write_text("ok")),
        }
        return out

    @action("Ask the web", on="library")
    async def web(self, ctx: Any) -> dict[str, Any]:
        out = {}
        for url in ("https://api.example.com/ok", "https://other.example.com/",
                    "https://api.example.com/redirect"):  # fmt: skip
            try:
                r = await ctx.http.get(url)
                out[url] = r.status_code
            except PermissionDenied as exc:
                out[url] = f"denied: {exc}"
        return out

    @action("Overstep", on="library")
    async def overstep(self, ctx: Any) -> dict[str, Any]:
        out = {}
        for name, call in (
            ("files", lambda: ctx.files.sidecars("f1")),
            ("notify", lambda: ctx.notify("hi")),
            ("wanted", lambda: ctx.library.wanted("i1")),
            ("store", lambda: ctx.store.set("k", 1)),
        ):
            try:
                await call()
                out[name] = "allowed"
            except PermissionDenied:
                out[name] = "denied"
            except Exception as exc:  # (allowed, and then not found)
                out[name] = f"allowed ({type(exc).__name__})"
        return out

    @action("Crash", on="library")
    async def crash(self, ctx: Any) -> None:
        os._exit(3)

    @action("Hang", on="library")
    async def hang(self, ctx: Any) -> None:
        import time

        time.sleep(30)  # noqa: ASYNC251 (blocking: nothing in its process can interrupt it)

    @action("Grow", on="library")
    async def grow(self, ctx: Any) -> None:
        hoard = [bytearray(32 * 2**20) for _ in range(12)]  # ~384 MB, touched
        for b in hoard:
            b[::4096] = b"x" * len(b[::4096])
        await asyncio.sleep(30)

    @assistant_tool("count_words", "How many words a text has", harmless=True)
    async def count_words(self, ctx: Any, text: str, at_least: int = 0) -> dict[str, Any]:
        n = len(text.split())
        return {"words": n, "enough": n >= at_least}

    @assistant_tool("forget_all", "Forget everything the plugin stored")
    async def forget_all(self, ctx: Any) -> dict[str, Any]:
        return {"forgotten": len(await ctx.store.keys())}


class ProberPlugin(Plugin):
    id = "prober"
    name = "Prober"
    permissions: ClassVar[set[Permission]] = {Permission.NETWORK, Permission.ASSISTANT_TOOLS}
    hosts: ClassVar[set[str]] = {"api.example.com"}
    contributes: ClassVar[list[type[Any]]] = [Prober]


class NoHosts(Plugin):  # (as plugins before API 1.12: no hosts listed)
    id = "nohosts"
    name = "No hosts"
    permissions: ClassVar[set[Permission]] = {Permission.NETWORK, Permission.ASSISTANT_TOOLS}
    contributes: ClassVar[list[type[Any]]] = [Prober]


class ToolsUnasked(Plugin):
    id = "unasked"
    name = "Unasked"
    contributes: ClassVar[list[type[Any]]] = [Prober]


def _web(req: httpx.Request) -> httpx.Response:
    if req.url.path == "/redirect":
        return httpx.Response(302, headers={"location": "https://evil.example.net/steal"})
    return httpx.Response(200, json={"ok": True})


async def _app(fetchbox_app: Any) -> Any:  # noqa: F811
    return await fetchbox_app(plugins=[ProberPlugin])


async def test_only_its_declared_hosts(fetchbox_app: Any) -> None:  # noqa: F811
    app = await _app(fetchbox_app)
    seen = app.fake_http("prober", _web)
    ran = await app.run("prober", "web")
    assert ran.result["https://api.example.com/ok"] == 200
    assert "other.example.com isn't one of the plugin's declared hosts" in str(
        ran.result["https://other.example.com/"]
    )
    # a redirect off its hosts is refused too, before it's followed
    assert "evil.example.net isn't one of" in str(ran.result["https://api.example.com/redirect"])
    assert [r.url.host for r in seen] == ["api.example.com", "api.example.com"]
    got = app.host.loaded["prober"]
    assert got.bridge.refused_count == 2
    assert [r.what for r in got.bridge.refusals][-1].startswith("evil.example.net")


async def test_what_it_didnt_declare_is_refused(fetchbox_app: Any) -> None:  # noqa: F811
    app = await _app(fetchbox_app)
    ran = await app.run("prober", "overstep")
    assert ran.result == {"files": "denied", "notify": "denied", "wanted": "denied",
                          "store": "allowed"}  # fmt: skip


async def test_no_hosts_listed_reaches_any(fetchbox_app: Any) -> None:  # noqa: F811
    """A plugin that lists no hosts (as every plugin before API 1.12) reaches any, as before;
    its card says so (no hosts)."""
    app = await fetchbox_app(plugins=[NoHosts])
    seen = app.fake_http("nohosts", _web)
    ran = await app.run("nohosts", "web")
    assert ran.result == {"https://api.example.com/ok": 200, "https://other.example.com/": 200,
                          "https://api.example.com/redirect": 200}  # fmt: skip
    assert "evil.example.net" in [r.url.host for r in seen]
    assert app.host.loaded["nohosts"].bridge.refused_count == 0


async def test_tools_need_asking(server: Running) -> None:
    host = server.app.state.plugins.host
    with pytest.raises(PluginLoadError, match=r"assistant tools need Permission\.ASSISTANT_TOOLS"):
        await host.load(ToolsUnasked)
    assert "unasked" not in host.loaded


@pytest.mark.skipif(sys.platform != "linux", reason="confinement is Linux's (and Docker's)")
async def test_its_process_is_shut_in(fetchbox_app: Any, monkeypatch: Any) -> None:  # noqa: F811
    app = await _app(fetchbox_app)
    got = app.host.loaded["prober"]
    if not got.process.confined.get("confined"):
        pytest.skip(f"this kernel can't: {got.process.confined.get('why')}")
    data = app.data_dir
    db = next(iter(data.glob("*.db")))
    # (the plugin is told where Fetchbox's database is, to try reading it)
    await app.host.unload("prober")
    monkeypatch.setenv("PROBE_DB", str(db))
    await app.host.load(ProberPlugin)
    ran = await app.run("prober", "everything")
    assert ran.result == {
        "fetchbox_db": "refused: PermissionError",
        "home": "refused: PermissionError",
        "write_tmp": "refused: PermissionError",
        "internet": "refused: PermissionError",
        "program": "refused: PermissionError",
        "own_folder": "allowed",
    }
    assert (data / "plugins" / "prober" / "mine.txt").read_text() == "ok"


async def test_a_process_that_ends_is_started_again(fetchbox_app: Any) -> None:  # noqa: F811
    app = await _app(fetchbox_app)
    got = app.host.loaded["prober"]
    first = got.process.proc.pid
    ran = await app.run("prober", "crash", check=False)
    assert ran.status == "failed" and "ended" in (ran.error or "")

    async def back() -> bool:
        return got.process.running and got.process.proc.pid != first

    await until(back, within=15)
    assert got.process.restarts == 1 and "exit code 3" in (got.process.last_end or "")
    assert (await app.run("prober", "overstep")).status == "succeeded"  # works again


async def test_a_hung_call_is_stopped(fetchbox_app: Any, monkeypatch: Any) -> None:  # noqa: F811
    app = await _app(fetchbox_app)
    got = app.host.loaded["prober"]
    first = got.process.proc.pid
    import fetchbox.plugin.host as host_mod

    monkeypatch.setattr(host_mod, "JOB_TIME_LIMIT", 1.0)
    # (the add-on's job limit is taken when it's loaded: load it again with the short one)
    await app.host.unload("prober")
    await app.host.load(ProberPlugin)
    got = app.host.loaded["prober"]
    first = got.process.proc.pid
    ran = await app.run("prober", "hang", check=False, within=20)
    assert ran.status == "failed" and "didn't answer in 1 s" in (ran.error or "")

    async def back() -> bool:
        return got.process.running and got.process.proc.pid != first

    await until(back, within=15)
    assert "took longer than 1 s" in (got.process.last_end or "")


async def test_too_much_memory_is_stopped(fetchbox_app: Any, monkeypatch: Any) -> None:  # noqa: F811
    monkeypatch.setattr(process_mod, "WATCH_EVERY", 0.2)
    app = await fetchbox_app(plugins=[])
    app.host.limits = lambda pid: process_mod.Limits(memory_mb=200)
    await app.host.load(ProberPlugin)
    got = app.host.loaded["prober"]
    first = got.process.proc.pid
    await app.host.run_action("prober", "prober", "grow", None)

    async def restarted() -> bool:
        return got.process.running and got.process.proc.pid != first

    await until(restarted, within=30)
    assert "over its 200 MB" in (got.process.last_end or "")


async def test_assistant_tools_through_the_api(server: Running, c: httpx.AsyncClient) -> None:
    host = server.app.state.plugins.host
    await host.load(ProberPlugin)
    try:
        tools = {t["tool"]: t for t in (await c.get("/plugins/assistant-tools")).json()}
        assert set(tools) == {"prober_count_words", "prober_forget_all"}
        t = tools["prober_count_words"]
        assert (t["plugin"], t["name"], t["harmless"]) == ("prober", "count_words", True)
        assert t["description"] == "How many words a text has"
        props = t["input_schema"]["properties"]
        assert set(props) == {"text", "at_least"} and t["input_schema"]["required"] == ["text"]
        assert tools["prober_forget_all"]["harmless"] is False
        r = await c.post("/plugins/prober/assistant-tools/count_words",
                         json={"inputs": {"text": "one two three", "at_least": 2}})  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json() == {"result": {"words": 3, "enough": True}}
        bad = await c.post("/plugins/prober/assistant-tools/count_words", json={"inputs": {}})
        assert bad.status_code == 422 and "text: Field required" in bad.json()["detail"]
        none = await c.post("/plugins/prober/assistant-tools/nope", json={"inputs": {}})
        assert none.status_code == 404
    finally:
        await host.unload("prober")
    assert (await c.get("/plugins/assistant-tools")).json() == []
