"""What a plugin's process asks of Fetchbox (its ``ctx`` calls), carried out here and checked
against the plugin's permissions first. A call outside them is refused with
PermissionDenied, counted, and shown on the plugin's card and in Health; nothing a plugin
sends can reach past this list.

    http.*      Permission.NETWORK, and only to the plugin's listed hosts (redirects too);
                none listed: any host (as plugins before API 1.12)
    files.*     Permission.LIBRARY_FILES
    library.wanted / library.search   Permission.LIBRARY
    notify      Permission.NOTIFY
    store.*, library reads, jobs, job progress: every plugin
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import structlog

from fetchbox.core.jobs import JobContext
from fetchbox.plugin.context import PluginContext, PluginHttp
from fetchbox_plugin.errors import PermissionDenied
from fetchbox_plugin.manifest import Permission

log = structlog.get_logger(__name__)

HTTP_KWARGS = frozenset({"params", "headers", "json", "data", "content", "files", "cookies",
                         "timeout", "follow_redirects"})  # fmt: skip
MAX_RESPONSE = 32 * 1024 * 1024  # a response body larger than this isn't carried back


@dataclass
class Refusal:
    at: float
    what: str


@dataclass
class Bridge:
    """One plugin's ctx calls, by name."""

    plugin_id: str
    permissions: frozenset[str]
    hosts: frozenset[str]
    ctx: PluginContext
    define_job: Callable[[str, int], None] = lambda name, attempts: None
    jobs: dict[str, JobContext] = field(default_factory=dict)  # running, by id
    refusals: deque[Refusal] = field(default_factory=lambda: deque(maxlen=20))
    refused_count: int = 0

    def __post_init__(self) -> None:
        self.use_http(self.ctx.http)

    def use_http(self, http: PluginHttp) -> None:
        """The client its requests go through (the test kit's fake one too): every request,
        and every redirect it follows, to a declared host only."""
        http._client.event_hooks["request"].append(self._host_check)
        self.ctx.http = http

    # ---- permissions --------------------------------------------------------------------

    def _need(self, perm: Permission, what: str) -> None:
        if perm.value not in self.permissions:
            self._refuse(f"{what} needs the {perm.value} permission")

    def _refuse(self, why: str) -> None:
        self.refused_count += 1
        self.refusals.append(Refusal(time.time(), why))
        log.warning("plugin.refused", plugin=self.plugin_id, why=why)
        raise PermissionDenied(why)

    def allowed_host(self, host: str) -> bool:
        return not self.hosts or host.lower().rstrip(".") in self.hosts

    async def _host_check(self, request: httpx.Request) -> None:
        host = request.url.host
        if not self.allowed_host(host):
            self._refuse(f"{host} isn't one of the plugin's declared hosts")

    # ---- calls --------------------------------------------------------------------------

    async def handle(self, method: str, p: dict[str, Any]) -> Any:
        fn = CALLS.get(method)
        if fn is None:
            self._refuse(f"there's no ctx call {method!r}")
            raise AssertionError  # (unreachable: refused)
        return await fn(self, p)

    async def note(self, method: str, p: dict[str, Any]) -> None:
        """Calls that want no answer."""
        await self.handle(method, p)


async def _http_request(b: Bridge, p: dict[str, Any]) -> httpx.Response:
    b._need(Permission.NETWORK, "a web request")
    url = str(p.get("url") or "")
    try:
        host = httpx.URL(url).host
    except Exception:  # (not an address)
        raise ValueError(f"not a web address: {url!r}") from None
    if httpx.URL(url).scheme not in ("http", "https"):
        raise ValueError(f"not a web address: {url!r}")
    if not b.allowed_host(host):
        b._refuse(f"{host} isn't one of the plugin's declared hosts")
    kwargs = dict(p.get("kwargs") or {})
    unknown = sorted(set(kwargs) - HTTP_KWARGS)
    if unknown:
        raise TypeError(f"ctx.http doesn't take {', '.join(unknown)}")
    r = await b.ctx.http.request(str(p.get("method") or "GET"), url, **kwargs)
    if len(r.content) > MAX_RESPONSE:
        raise ValueError(f"the answer from {host} is over {MAX_RESPONSE // 2**20} MB")
    return r


async def _http_limit(b: Bridge, p: dict[str, Any]) -> None:
    b._need(Permission.NETWORK, "a rate limit")
    b.ctx.http.limit(str(p["host"]), per_second=float(p["per_second"]))


def _store(name: str) -> Callable[[Bridge, dict[str, Any]], Awaitable[Any]]:
    async def call(b: Bridge, p: dict[str, Any]) -> Any:
        return await getattr(b.ctx.store, name)(**p)

    return call


def _files(name: str) -> Callable[[Bridge, dict[str, Any]], Awaitable[Any]]:
    async def call(b: Bridge, p: dict[str, Any]) -> Any:
        b._need(Permission.LIBRARY_FILES, "the library's files")
        return await getattr(b.ctx.files, name)(**p)

    return call


def _library(
    name: str, perm: Permission | None = None
) -> Callable[[Bridge, dict[str, Any]], Awaitable[Any]]:
    async def call(b: Bridge, p: dict[str, Any]) -> Any:
        if perm is not None:
            b._need(perm, f"library.{name}")
        return await getattr(b.ctx.library, name)(**p)

    return call


async def _notify(b: Bridge, p: dict[str, Any]) -> int:
    b._need(Permission.NOTIFY, "a notification")
    return await b.ctx.notify(str(p["title"]), str(p.get("body") or ""),
                              level=str(p.get("level") or "info"))  # fmt: skip


async def _enqueue(b: Bridge, p: dict[str, Any]) -> str | None:
    return await b.ctx.jobs.enqueue(str(p["name"]), dict(p.get("payload") or {}),
                                    dedupe_key=p.get("dedupe_key"))  # fmt: skip


async def _define(b: Bridge, p: dict[str, Any]) -> None:
    b.define_job(str(p["name"]), int(p.get("max_attempts") or 3))


def _job(b: Bridge, p: dict[str, Any]) -> JobContext:
    job = b.jobs.get(str(p["job_id"]))
    if job is None:
        raise LookupError("that job isn't running")
    return job


async def _progress(b: Bridge, p: dict[str, Any]) -> None:
    await _job(b, p).progress(float(p["value"]), p.get("message"))


async def _cancelled(b: Bridge, p: dict[str, Any]) -> bool:
    try:
        await _job(b, p).check_cancelled()
    except BaseException:  # (cancelled: the plugin's side raises it)
        return True
    return False


CALLS: dict[str, Callable[[Bridge, dict[str, Any]], Awaitable[Any]]] = {
    "http.request": _http_request,
    "http.limit": _http_limit,
    "store.get": _store("get"),
    "store.set": _store("set"),
    "store.delete": _store("delete"),
    "store.keys": _store("keys"),
    "files.path": _files("path"),
    "files.sidecars": _files("sidecars"),
    "files.add_sidecar": _files("add_sidecar"),
    "files.remove_sidecar": _files("remove_sidecar"),
    "library.titles": _library("titles"),
    "library.title": _library("title"),
    "library.items": _library("items"),
    "library.item": _library("item"),
    "library.files": _library("files"),
    "library.file": _library("file"),
    "library.subtitle_languages": _library("subtitle_languages"),
    "library.wanted": _library("wanted", Permission.LIBRARY),
    "library.search": _library("search", Permission.LIBRARY),
    "notify": _notify,
    "jobs.enqueue": _enqueue,
    "jobs.define": _define,
    "job.progress": _progress,
    "job.cancelled": _cancelled,
}
