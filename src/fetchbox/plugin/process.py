"""A plugin's own process: started, watched, stopped and restarted by Fetchbox.

Each plugin runs in a process of its own (``fetchbox_plugin.runner``), talking to Fetchbox
over its stdin and stdout; its stderr is its log, kept per plugin. A process that ends by
itself is started again (waiting longer each time it keeps ending), one that grows past its
memory limit is stopped and started again, and one that doesn't answer a call in time is
stopped too, so a stuck plugin never holds Fetchbox up.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil
import structlog

from fetchbox_plugin.wire import Peer, decode, encode, pack, read_frame

log = structlog.get_logger(__name__)

MEMORY_MB = 512  # a plugin's process larger than this is restarted
CALL_SECONDS = 60.0  # a call that takes longer fails, and the process is restarted
START_SECONDS = 30.0  # importing the plugin and describing it
WATCH_EVERY = 5.0
LOG_LINES = 200
BACKOFF = (1, 5, 15, 60, 300)  # seconds before each restart after ending by itself
STEADY = 300.0  # running this long resets the backoff


class StartError(Exception):
    """The plugin's process couldn't start, or its plugin couldn't be loaded."""


def runner_command() -> list[str]:
    """How to start a plugin's process: this Python with the runner, or in a desktop build
    (no separate Python there) the app itself in its plugin-runner mode."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "plugin-runner"]
    return [sys.executable, "-P", "-m", "fetchbox_plugin.runner"]


@dataclass
class Limits:
    memory_mb: int = MEMORY_MB
    call_seconds: float = CALL_SECONDS


@dataclass
class PluginProcess:
    """One plugin's process. ``handler`` answers its ctx calls (the Bridge)."""

    plugin_id: str
    ref: str  # module:Class
    path: list[str]  # where its package is
    data_dir: Path  # its own folder
    permissions: list[str]
    library_roots: list[str]
    handler: Callable[[str, dict[str, Any]], Awaitable[Any]]
    limits: Limits = field(default_factory=Limits)
    confine: bool = True
    on_restart: Callable[[], Awaitable[None]] | None = None  # settings again, and so on
    lines: deque[str] = field(default_factory=lambda: deque(maxlen=LOG_LINES))

    proc: asyncio.subprocess.Process | None = None
    peer: Peer | None = None
    manifest: dict[str, Any] = field(default_factory=dict)
    confined: dict[str, Any] = field(default_factory=dict)
    restarts: int = 0
    last_end: str | None = None  # why it last stopped by itself
    _tasks: list[asyncio.Task[Any]] = field(default_factory=list)
    _stopping: bool = False
    _started_at: float = 0.0
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    # ---- starting and stopping ------------------------------------------------------------

    async def start(self) -> dict[str, Any]:
        """Start it and load the plugin; its description. StartError when it can't."""
        self._stopping = False
        self.data_dir.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("FETCHBOX_")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env.pop("PYTHONPATH", None)
        self.proc = await asyncio.create_subprocess_exec(
            *runner_command(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self.data_dir),
            env=env,
            limit=2**26,
        )
        assert self.proc.stdin and self.proc.stdout and self.proc.stderr
        self._started_at = time.monotonic()
        self._tasks = [asyncio.create_task(self._read_log(self.proc.stderr),
                                           name=f"plugin-{self.plugin_id}-log")]  # fmt: skip
        hello = {"ref": self.ref, "path": self.path, "data_dir": str(self.data_dir),
                 "permissions": self.permissions, "library_roots": self.library_roots,
                 "confine": self.confine}  # fmt: skip
        stdin = self.proc.stdin
        try:
            stdin.write(pack({"id": 0, "m": "hello", "p": encode(hello)}))
            await stdin.drain()
            async with asyncio.timeout(START_SECONDS):
                first = await read_frame(self.proc.stdout)
        except (TimeoutError, ConnectionError, OSError) as exc:
            await self._kill()
            raise StartError(
                f"its process didn't start ({type(exc).__name__}){self._tail()}"
            ) from None
        if first is None:
            await self._kill()
            raise StartError(f"its process ended while starting{self._tail()}")
        if "e" in first:
            e = first["e"] or {}
            await self._kill()
            said = str(e.get("message"))
            raise StartError(
                said if e.get("type") == "DescribeError" else f"{e.get('type')}: {said}"
            )
        answer = decode(first.get("r")) or {}
        self.manifest = answer.get("manifest") or {}
        self.confined = answer.get("confined") or {}

        async def send(data: bytes) -> None:
            stdin.write(data)
            await stdin.drain()

        self.peer = Peer(self.proc.stdout, send, self.handler)
        self._tasks += [
            asyncio.create_task(self._serve(self.peer), name=f"plugin-{self.plugin_id}"),
            asyncio.create_task(self._watch(), name=f"plugin-{self.plugin_id}-watch"),
        ]
        return self.manifest

    async def stop(self) -> None:
        self._stopping = True
        if self.peer is not None and not self.peer.closed.is_set():
            with contextlib.suppress(Exception):
                await self.peer.call("stop", 2.0)
        await self._kill()
        for t in self._tasks:
            t.cancel()
        self._tasks = []

    async def _kill(self) -> None:
        p = self.proc
        if p is None or p.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            p.kill()
        with contextlib.suppress(Exception):
            async with asyncio.timeout(5):
                await p.wait()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None and self.peer is not None \
            and not self.peer.closed.is_set()  # fmt: skip

    # ---- calls ------------------------------------------------------------------------------

    async def call(self, method: str, seconds: float | None = None, /, **params: Any) -> Any:
        """Call the plugin. A call over its time limit fails with TimeoutError and the
        process is restarted (whatever it was doing can't be trusted to stop)."""
        if not self.running:
            await self._restart_now("it wasn't running")
        assert self.peer is not None
        limit = self.limits.call_seconds if seconds is None else seconds
        try:
            return await self.peer.call(method, limit, **params)
        except TimeoutError:
            self.last_end = f"a call ({method}) took longer than {limit:g} s"
            log.warning("plugin.call_timeout", plugin=self.plugin_id, method=method, seconds=limit)
            asyncio.get_running_loop().create_task(self._restart_now(self.last_end))
            raise TimeoutError(f"{self.plugin_id} didn't answer in {limit:g} s") from None

    # ---- watching ---------------------------------------------------------------------------

    async def _serve(self, peer: Peer) -> None:
        await peer.run()
        if self._stopping:
            return
        code = self.proc.returncode if self.proc else None
        if self.proc is not None and code is None:
            with contextlib.suppress(Exception):
                async with asyncio.timeout(3):
                    code = await self.proc.wait()
        self.last_end = self.last_end or f"its process ended (exit code {code}){self._tail()}"
        log.warning("plugin.process_ended", plugin=self.plugin_id, code=code)
        asyncio.get_running_loop().create_task(self._restart_later())

    async def _restart_later(self) -> None:
        steady = time.monotonic() - self._started_at > STEADY
        if steady:
            self.restarts = 0
        wait = BACKOFF[min(self.restarts, len(BACKOFF) - 1)]
        await asyncio.sleep(wait)
        if not self._stopping:
            await self._restart_now(self.last_end or "it ended")

    async def restart(self, why: str) -> None:
        """Start it again on purpose (not counted as a failure)."""
        await self._restart_now(why, counted=False)

    async def _restart_now(self, why: str, *, counted: bool = True) -> None:
        async with self._lock:
            if self._stopping or (self.running and why == "it wasn't running"):
                return
            if counted:
                self.restarts += 1
            log.info("plugin.restarting", plugin=self.plugin_id, why=why, times=self.restarts)
            for t in self._tasks:
                if t is not asyncio.current_task():
                    t.cancel()
            await self._kill()
            try:
                await self.start()
                if self.on_restart is not None:
                    await self.on_restart()
                self.last_end = None if self.restarts == 0 else self.last_end
            except Exception as exc:
                self.last_end = f"couldn't start again: {exc}"
                log.warning("plugin.restart_failed", plugin=self.plugin_id, error=str(exc))
                asyncio.get_running_loop().create_task(self._restart_later())

    async def _watch(self) -> None:
        """Memory: over the limit, it's restarted."""
        while self.proc is not None and self.proc.returncode is None:
            await asyncio.sleep(WATCH_EVERY)
            try:
                p = psutil.Process(self.proc.pid)
                rss = p.memory_info().rss + sum(
                    c.memory_info().rss for c in p.children(recursive=True)
                )
            except (psutil.Error, ProcessLookupError):
                return
            if rss > self.limits.memory_mb * 2**20:
                self.last_end = f"it used {rss // 2**20} MB, over its {self.limits.memory_mb} MB"
                log.warning("plugin.memory", plugin=self.plugin_id, mb=rss // 2**20)
                asyncio.get_running_loop().create_task(self._restart_now(self.last_end))
                return

    async def _read_log(self, stream: asyncio.StreamReader) -> None:
        plog = structlog.get_logger("fetchbox.plugin").bind(plugin=self.plugin_id)
        while line := await stream.readline():
            text = line.decode("utf-8", "replace").rstrip()
            if not text:
                continue
            self.lines.append(text)
            try:
                rec = json.loads(text)
                if not isinstance(rec, dict) or "event" not in rec:
                    raise ValueError
            except ValueError:
                plog.info("plugin.output", line=text[:2000])
                continue
            level = str(rec.pop("level", "info"))
            event = str(rec.pop("event"))
            rec.pop("plugin", None)
            getattr(plog, level if level in ("debug", "info", "warning", "error") else "info")(
                event, **{k: v for k, v in rec.items() if isinstance(k, str)}
            )

    def _tail(self) -> str:
        last = [x for x in self.lines if x.strip()][-3:]
        return (": " + " | ".join(t[-300:] for t in last)) if last else ""
