"""The plugins test_plugin_isolation runs in their own processes. Kept apart from the tests:
a plugin's process imports the module its classes are in, and the test module imports all
of Fetchbox (seconds per start, more on a slow disk), which no real plugin does."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
from typing import Any, ClassVar

from fetchbox_plugin import Addon, Permission, Plugin, action, assistant_tool
from fetchbox_plugin.errors import PermissionDenied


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
