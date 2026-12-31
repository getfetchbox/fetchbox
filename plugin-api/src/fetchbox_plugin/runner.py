"""A plugin's own process: ``python -m fetchbox_plugin.runner``, started by Fetchbox.

Fetchbox talks to it over its stdin and stdout (``fetchbox_plugin.wire``); anything the
plugin prints, and its log, goes to stderr, which Fetchbox keeps. The first message says
which plugin to load and what it may do; the process then confines itself where the system
allows (``fetchbox_plugin.confine``), imports the plugin, and answers with its description.
From then on Fetchbox calls the plugin's methods, and the plugin's ``ctx`` calls Fetchbox,
which checks each call against the plugin's permissions.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.metadata as md
import inspect
import json
import os
import sys
import threading
import time
import traceback
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, BinaryIO, TypeVar

import httpx

from fetchbox_plugin import confine
from fetchbox_plugin.addon import Addon
from fetchbox_plugin.describe import DescribeError, describe
from fetchbox_plugin.kind import MediaKind
from fetchbox_plugin.manifest import Plugin
from fetchbox_plugin.wire import Peer, decode, encode, pack

T = TypeVar("T")
HTTP_KWARGS = {"params", "headers", "json", "data", "content", "files", "cookies", "timeout",
               "follow_redirects"}  # fmt: skip


# ---- the plugin's ctx, carried to Fetchbox -----------------------------------------------------


class Log:
    """``ctx.log``: structured lines to stderr, which Fetchbox files under the plugin."""

    def __init__(self, plugin_id: str) -> None:
        self.plugin_id = plugin_id

    def _say(self, level: str, event: str, **kw: Any) -> None:
        line = {"level": level, "event": event, "plugin": self.plugin_id,
                **{k: v if isinstance(v, (str, int, float, bool, type(None))) else repr(v)
                   for k, v in kw.items()}}  # fmt: skip
        sys.stderr.write(json.dumps(line, ensure_ascii=False) + "\n")
        sys.stderr.flush()

    def debug(self, event: str, **kw: Any) -> None:
        self._say("debug", event, **kw)

    def info(self, event: str, **kw: Any) -> None:
        self._say("info", event, **kw)

    def warning(self, event: str, **kw: Any) -> None:
        self._say("warning", event, **kw)

    warn = warning

    def error(self, event: str, **kw: Any) -> None:
        self._say("error", event, **kw)

    def exception(self, event: str, **kw: Any) -> None:
        self._say("error", event, error=traceback.format_exc(), **kw)


class Cache:
    """``ctx.cache``: answers kept for a while, in the plugin's own memory."""

    def __init__(self, max_entries: int = 1000) -> None:
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._max = max_entries

    def get(self, key: str, default: Any = None) -> Any:
        hit = self._data.get(key)
        if hit is None or hit[0] < time.monotonic():
            self._data.pop(key, None)
            return default
        self._data.move_to_end(key)
        return hit[1]

    def set(self, key: str, value: Any, seconds: float) -> None:
        self._data[key] = (time.monotonic() + seconds, value)
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)

    async def remember(self, key: str, seconds: float, fetch: Callable[[], Awaitable[T]]) -> T:
        missing = object()
        hit = self.get(key, missing)
        if hit is not missing:
            return hit  # type: ignore[no-any-return]
        value = await fetch()
        self.set(key, value, seconds)
        return value

    def clear(self) -> None:
        self._data.clear()


class _Remote:
    def __init__(self, peer: Peer, prefix: str) -> None:
        self._peer, self._prefix = peer, prefix

    async def _call(self, name: str, /, **params: Any) -> Any:
        return await self._peer.call(f"{self._prefix}.{name}", None, **params)


class Http(_Remote):
    """``ctx.http``: Fetchbox makes the request (to the plugin's declared hosts only)."""

    def limit(self, host: str, *, per_second: float) -> None:
        asyncio.get_running_loop().create_task(
            self._peer.note("http.limit", host=host, per_second=per_second)
        )

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        unknown = sorted(set(kwargs) - HTTP_KWARGS)
        if unknown:
            raise TypeError(f"ctx.http doesn't take {', '.join(unknown)}")
        r: httpx.Response = await self._call("request", method=method, url=str(url), kwargs=kwargs)
        return r

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("POST", url, **kwargs)


class Store(_Remote):
    async def get(self, key: str, default: Any = None) -> Any:
        return await self._call("get", key=key, default=default)

    async def set(self, key: str, value: Any) -> None:
        await self._call("set", key=key, value=value)

    async def delete(self, key: str) -> bool:
        return bool(await self._call("delete", key=key))

    async def keys(self, prefix: str = "") -> list[str]:
        return list(await self._call("keys", prefix=prefix))


class Files(_Remote):
    async def path(self, file_id: str) -> Path:
        return Path(await self._call("path", file_id=file_id))

    async def sidecars(self, file_id: str, *, suffix: str | None = None) -> list[Any]:
        return list(await self._call("sidecars", file_id=file_id, suffix=suffix))

    async def add_sidecar(
        self, file_id: str, suffix: str, data: bytes, *, meta: dict[str, Any] | None = None
    ) -> Any:
        return await self._call("add_sidecar", file_id=file_id, suffix=suffix, data=data, meta=meta)

    async def remove_sidecar(self, file_id: str, suffix: str) -> bool:
        return bool(await self._call("remove_sidecar", file_id=file_id, suffix=suffix))


class Library(_Remote):
    async def titles(self, *, kind: str | None = None) -> list[Any]:
        return list(await self._call("titles", kind=kind))

    async def title(self, title_id: str) -> Any:
        return await self._call("title", title_id=title_id)

    async def items(self, title_id: str) -> list[Any]:
        return list(await self._call("items", title_id=title_id))

    async def item(self, item_id: str) -> Any:
        return await self._call("item", item_id=item_id)

    async def files(self, title_id: str) -> list[Any]:
        return list(await self._call("files", title_id=title_id))

    async def file(self, file_id: str) -> Any:
        return await self._call("file", file_id=file_id)

    async def wanted(self, item_id: str, monitored: bool = True) -> None:
        await self._call("wanted", item_id=item_id, monitored=monitored)

    async def search(self, item_id: str) -> str | None:
        found = await self._call("search", item_id=item_id)
        return None if found is None else str(found)

    async def subtitle_languages(self) -> list[str]:
        return list(await self._call("subtitle_languages"))


class Job:
    """A running job (``ctx.jobs``): its payload, and how it reports progress."""

    def __init__(self, peer: Peer, job_id: str, payload: dict[str, Any], attempt: int = 1) -> None:
        self._peer, self.job_id, self.payload, self.attempt = peer, job_id, payload, attempt
        self.id = job_id

    async def progress(self, value: float, message: str | None = None) -> None:
        await self._peer.call("job.progress", None, job_id=self.id, value=value, message=message)

    async def check_cancelled(self) -> None:
        if await self._peer.call("job.cancelled", None, job_id=self.id):
            raise asyncio.CancelledError


class Jobs(_Remote):
    def __init__(self, peer: Peer) -> None:
        super().__init__(peer, "jobs")
        self.handlers: dict[str, Callable[[Any], Awaitable[Any]]] = {}

    def job(self, name: str, *, max_attempts: int = 3) -> Callable[[Any], Any]:
        def deco(fn: Any) -> Any:
            self.handlers[name] = fn
            asyncio.get_running_loop().create_task(
                self._peer.note("jobs.define", name=name, max_attempts=max_attempts)
            )
            return fn

        return deco

    async def enqueue(
        self, name: str, payload: dict[str, Any] | None = None, *, dedupe_key: str | None = None
    ) -> str | None:
        found = await self._call("enqueue", name=name, payload=payload or {}, dedupe_key=dedupe_key)
        return None if found is None else str(found)


class Notify(_Remote):
    async def __call__(self, title: str, body: str = "", *, level: str = "info") -> int:
        return int(await self._peer.call("notify", None, title=title, body=body, level=level))


class Context:
    """``ctx`` in a plugin's own process."""

    def __init__(self, peer: Peer, plugin_id: str, folder: Path) -> None:
        self.plugin_id = plugin_id
        self.log = Log(plugin_id)
        self._folder = folder
        self.http = Http(peer, "http")
        self.cache = Cache()
        self.store = Store(peer, "store")
        self.files = Files(peer, "files")
        self.library = Library(peer, "library")
        self.jobs = Jobs(peer)
        self.notify = Notify(peer, "notify")

    @property
    def folder(self) -> Path:
        self._folder.mkdir(parents=True, exist_ok=True)
        return self._folder


# ---- serving Fetchbox's calls -------------------------------------------------------------------


class Runner:
    def __init__(
        self, plugin: type[Plugin], manifest: dict[str, Any], hello: dict[str, Any]
    ) -> None:
        self.plugin = plugin
        self.manifest = manifest
        self.hello = hello
        self.peer: Peer | None = None
        self.ctx: Context | None = None
        self.addons: dict[str, Addon] = {}
        self.kinds: dict[str, MediaKind] = {}
        self.provider_classes: dict[str, type] = {}
        self.providers: dict[int, Any] = {}
        self._next = 0
        for part in plugin.contributes:
            if isinstance(part, type) and issubclass(part, MediaKind):
                self.kinds[part.id] = part()
            elif isinstance(part, type) and issubclass(part, Addon):
                self.addons[part.id] = part()
            else:
                self.provider_classes[part.__qualname__] = part

    def _part(self, part: str) -> Any:
        found = self.addons.get(part) or self.kinds.get(part)
        if found is None:
            raise LookupError(f"no add-on or media kind {part!r}")
        return found

    @staticmethod
    def _validate(model: Any, values: dict[str, Any]) -> Any:
        from pydantic import ValidationError

        try:
            return model.model_validate(values)
        except ValidationError as exc:
            wrong = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'settings'}: {e['msg']}"
                              for e in exc.errors())  # fmt: skip
            raise ValueError(wrong) from None

    async def handle(self, method: str, p: dict[str, Any]) -> Any:
        ctx = self.ctx
        assert ctx is not None
        if method == "ping":
            return "pong"
        if method in ("settings.check", "settings.set", "settings.test"):
            target = self._part(p["part"])
            model = type(target).settings_model
            if model is None:
                return None
            ok = self._validate(model, p.get("values") or {})
            if method == "settings.test":
                from fetchbox_plugin.settings import Settings

                if type(ok).test is Settings.test:
                    raise LookupError("this plugin has no test")
                return str(await ok.test(ctx))
            if method == "settings.set":
                target.settings = ok
            return ok.model_dump(mode="json")
        if method in ("addon.call", "kind.call"):
            target = (self.addons if method == "addon.call" else self.kinds).get(p["part"])
            if target is None:
                raise LookupError(f"no {method.split('.')[0]} {p['part']!r}")
            fn = getattr(target, p["method"])
            args = list(p.get("args") or [])
            out = fn(ctx, *args) if p.get("with_ctx", True) else fn(*args)
            return await out if inspect.isawaitable(out) else out
        if method == "tool.call":
            target = self.addons.get(p["part"])
            fn = getattr(target, p["method"], None)
            if target is None or getattr(fn, "__fetchbox_tool__", None) is None:
                raise LookupError(f"no assistant tool {p['part']}.{p['method']}")
            assert fn is not None
            inputs = _tool_inputs(fn, p.get("inputs") or {})
            out = fn(ctx, **inputs)
            return await out if inspect.isawaitable(out) else out
        if method == "provider.new":
            cls = self.provider_classes.get(p["cls"])
            if cls is None:
                raise LookupError(f"no provider {p['cls']!r}")
            settings = self._validate(cls.Settings, p.get("settings") or {})  # type: ignore[attr-defined]
            self._next += 1
            try:
                inst = cls(settings, **(p.get("kwargs") or {}))
            except TypeError:  # (a provider that takes only its settings)
                inst = cls(settings)
            inst.ctx = ctx  # its way to the network (ctx.http) and its store, as any part's
            self.providers[self._next] = inst
            return self._next
        if method == "provider.call":
            inst = self.providers.get(int(p["handle"]))
            if inst is None:
                raise LookupError("that provider is gone")
            out = getattr(inst, p["method"])(*(p.get("args") or []), **(p.get("kwargs") or {}))
            return await out if inspect.isawaitable(out) else out
        if method == "provider.drop":
            inst = self.providers.pop(int(p["handle"]), None)
            close = getattr(inst, "aclose", None)
            if close is not None:
                await close()
            return None
        if method == "job.run":
            fn = ctx.jobs.handlers.get(p["name"])
            if fn is None:
                raise LookupError(f"no job {p['name']!r}")
            assert self.peer is not None
            job = Job(self.peer, p["job_id"], p.get("payload") or {}, int(p.get("attempt") or 1))
            return await fn(job)
        if method == "stop":
            asyncio.get_running_loop().call_later(0.05, os._exit, 0)
            return None
        raise LookupError(f"unknown call {method!r}")


def _tool_inputs(fn: Any, given: dict[str, Any]) -> dict[str, Any]:
    """A tool's inputs checked against its method's typed arguments (ValueError: which are
    wrong, said to the assistant)."""
    from pydantic import ValidationError, create_model

    from fetchbox_plugin.describe import tool_fields

    model: Any = create_model(f"{fn.__name__}_inputs", **tool_fields(fn))
    try:
        checked = model.model_validate(given)
    except ValidationError as exc:
        wrong = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'inputs'}: {e['msg']}"
                          for e in exc.errors())  # fmt: skip
        raise ValueError(wrong) from None
    return {k: getattr(checked, k) for k in type(checked).model_fields}


# ---- the process ------------------------------------------------------------------------------


def _channel() -> tuple[BinaryIO, BinaryIO]:
    """Fetchbox's channel (the real stdin and stdout), kept apart from what the plugin prints:
    its stdout becomes stderr, its stdin is empty."""
    chan_in = os.fdopen(os.dup(0), "rb", buffering=0)
    chan_out = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)
    with open(os.devnull, "rb") as null:
        os.dup2(null.fileno(), 0)
    sys.stdout = sys.stderr
    return chan_in, chan_out


def _read_first(chan_in: BinaryIO) -> dict[str, Any]:
    head = chan_in.read(4)
    if len(head) < 4:
        raise SystemExit("no hello from Fetchbox")
    body = chan_in.read(int.from_bytes(head, "big"))
    msg = json.loads(body)
    if msg.get("m") != "hello":
        raise SystemExit("the first message isn't a hello")
    return msg  # type: ignore[no-any-return]


def _load(ref: str) -> type[Plugin]:
    module, _, attr = ref.partition(":")
    obj: Any = importlib.import_module(module)
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj  # type: ignore[no-any-return]


def _version(ref: str) -> str | None:
    top = ref.partition(":")[0].split(".")[0]
    for dist in md.packages_distributions().get(top, []):
        try:
            return md.version(dist)
        except md.PackageNotFoundError:
            continue
    return None


async def _serve(chan_in: BinaryIO, chan_out: BinaryIO, hello_id: Any, answer: Any,
                 runner: Runner | None) -> None:  # fmt: skip
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    lock = asyncio.Lock()

    def pump() -> None:
        while chunk := chan_in.read(65536):
            loop.call_soon_threadsafe(reader.feed_data, chunk)
        loop.call_soon_threadsafe(reader.feed_eof)

    threading.Thread(target=pump, daemon=True, name="fetchbox-channel").start()

    async def send(data: bytes) -> None:
        async with lock:
            if len(data) > 65536:
                await loop.run_in_executor(None, chan_out.write, data)
            else:
                chan_out.write(data)

    async def refuse(method: str, p: dict[str, Any]) -> Any:
        raise RuntimeError("this plugin couldn't be loaded")

    peer = Peer(reader, send, runner.handle if runner else refuse)
    if runner is not None:
        runner.peer = peer
        runner.ctx = Context(peer, runner.manifest["id"], Path(runner.hello["data_dir"]))
    await send(pack(answer | {"id": hello_id}))
    await peer.run()


def main() -> None:
    chan_in, chan_out = _channel()
    hello = _read_first(chan_in)
    p = decode(hello.get("p") or {})
    for entry in p.get("path") or []:
        if entry not in sys.path:
            sys.path.append(entry)
    confined = confine.apply(p) if p.get("confine") else {"confined": False, "why": "not asked"}
    runner: Runner | None = None
    try:
        plugin = _load(str(p["ref"]))
        manifest = describe(plugin, _version(str(p["ref"])))
        runner = Runner(plugin, manifest, p)
        answer: dict[str, Any] = {"r": encode({"manifest": manifest, "confined": confined})}
    except DescribeError as exc:
        answer = {"e": {"type": "DescribeError", "message": str(exc)}}
    except Exception as exc:  # (the plugin's own import failing: said to Fetchbox)
        answer = {"e": {"type": type(exc).__name__, "message": str(exc) or repr(exc)}}
    asyncio.run(_serve(chan_in, chan_out, hello.get("id"), answer, runner))


if __name__ == "__main__":
    main()
