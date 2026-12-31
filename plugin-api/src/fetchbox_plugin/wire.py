"""How Fetchbox and a plugin's own process talk: framed JSON over a pipe, and calls both
ways (Fetchbox calls the plugin's methods; the plugin calls ``ctx``, which Fetchbox
carries out and checks against its permissions).

A frame is 4 bytes of length (big-endian) and that many bytes of UTF-8 JSON. A message is a
call ``{"id": 7, "m": "library.title", "p": {...}}``, its answer ``{"id": 7, "r": ...}`` or
``{"id": 7, "e": {"type": "NotFound", "message": "..."}}``, a note with no answer ``{"m":
..., "p": ...}``, or ``{"cancel": 7}``.

Values cross as JSON, with a tag for what JSON doesn't have: tuples, sets, bytes, paths,
dates, the API's own dataclasses and models (by name, from ``fetchbox_plugin`` or
``fetchbox`` only: nothing else is ever imported on the other side), and an HTTP response.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import datetime as dt
import importlib
import itertools
import json
import struct
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePath
from typing import Any

import httpx
from pydantic import BaseModel

from fetchbox_plugin.errors import NotFound, PermissionDenied, Refused

MAX_FRAME = 64 * 1024 * 1024  # a frame larger than this is a broken peer
TAG = "$t"
TRUSTED = ("fetchbox_plugin.", "fetchbox.")  # where a named type may come from
UNPACKED = frozenset({"content-encoding", "content-length", "transfer-encoding"})


class WireError(Exception):
    """A frame or value that can't be read: the other side is broken (or not a peer)."""


class RemoteError(Exception):
    """The other side's call failed with an exception that isn't one of the API's own: raised
    here as a RemoteError subclass of the same name ("RuntimeError: ..." reads as it did in
    the plugin), never as the real built-in, so Fetchbox never mistakes a plugin's
    LookupError for its own."""

    kind = "Error"

    def __init__(self, message: str = "") -> None:
        super().__init__(message)
        self.message = message


_REMOTE: dict[str, type[RemoteError]] = {}


def remote_error(kind: str, message: str) -> RemoteError:
    name = kind if kind.isidentifier() else "Error"
    cls = _REMOTE.get(name)
    if cls is None:
        cls = _REMOTE[name] = type(name, (RemoteError,), {"kind": name, "__module__": "plugin"})
    return cls(message)


KNOWN_ERRORS: dict[str, type[Exception]] = {
    "NotFound": NotFound,
    "Refused": Refused,
    "PermissionDenied": PermissionDenied,
    "TimeoutError": TimeoutError,
    "ValueError": ValueError,
}


# ---- values ----------------------------------------------------------------------------------


def _named(cls: type) -> str:
    return f"{cls.__module__}:{cls.__qualname__}"


def _class(name: str) -> type:
    module, _, qual = name.partition(":")
    if not module.startswith(TRUSTED) and module != "fetchbox_plugin":
        raise WireError(f"not a type that may cross: {name}")
    obj: Any = importlib.import_module(module)
    for part in qual.split("."):
        obj = getattr(obj, part)
    if not isinstance(obj, type):
        raise WireError(f"not a type: {name}")
    return obj


def encode(v: Any) -> Any:
    """A value as JSON can carry it."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, list):
        return [encode(x) for x in v]
    if isinstance(v, tuple):
        return {TAG: "tuple", "v": [encode(x) for x in v]}
    if isinstance(v, (set, frozenset)):
        return {TAG: "set", "v": [encode(x) for x in v]}
    if isinstance(v, dict):
        out = {str(k): encode(x) for k, x in v.items()}
        return {TAG: "dict", "v": out} if TAG in out else out
    if isinstance(v, (bytes, bytearray)):
        return {TAG: "bytes", "v": base64.b64encode(bytes(v)).decode()}
    if isinstance(v, PurePath):
        return {TAG: "path", "v": str(v)}
    if isinstance(v, dt.datetime):
        return {TAG: "datetime", "v": v.isoformat()}
    if isinstance(v, dt.date):
        return {TAG: "date", "v": v.isoformat()}
    if isinstance(v, httpx.Response):
        # (its content is sent as read, so the headers saying how it was packed go)
        return {TAG: "response", "status": v.status_code,
                "headers": [[k, x] for k, x in v.headers.multi_items()
                            if k.lower() not in UNPACKED],
                "content": base64.b64encode(v.content).decode(),
                "url": str(v.request.url) if v._request is not None else "",
                "method": v.request.method if v._request is not None else "GET"}  # fmt: skip
    if isinstance(v, BaseModel):
        return {TAG: "model", "n": _named(type(v)), "v": v.model_dump(mode="json")}
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        fields = {f.name: encode(getattr(v, f.name)) for f in dataclasses.fields(v)}
        return {TAG: "dc", "n": _named(type(v)), "v": fields}
    raise WireError(f"can't send a {type(v).__name__}")


def decode(v: Any) -> Any:
    """A value back from JSON."""
    if isinstance(v, list):
        return [decode(x) for x in v]
    if not isinstance(v, dict):
        return v
    tag = v.get(TAG)
    if tag is None:
        return {k: decode(x) for k, x in v.items()}
    if tag == "dict":
        return {k: decode(x) for k, x in v["v"].items()}
    if tag == "tuple":
        return tuple(decode(x) for x in v["v"])
    if tag == "set":
        return {decode(x) for x in v["v"]}
    if tag == "bytes":
        return base64.b64decode(v["v"])
    if tag == "path":
        return Path(v["v"])
    if tag == "datetime":
        return dt.datetime.fromisoformat(v["v"])
    if tag == "date":
        return dt.date.fromisoformat(v["v"])
    if tag == "response":
        request = httpx.Request(v.get("method") or "GET", v.get("url") or "http://invalid/")
        return httpx.Response(int(v["status"]), headers=[tuple(h) for h in v["headers"]],
                              content=base64.b64decode(v["content"]), request=request)  # fmt: skip
    if tag == "model":
        cls = _class(v["n"])
        if not issubclass(cls, BaseModel):
            raise WireError(f"not a model: {v['n']}")
        return cls.model_validate(v["v"])
    if tag == "dc":
        cls = _class(v["n"])
        if not dataclasses.is_dataclass(cls):
            raise WireError(f"not a dataclass: {v['n']}")
        return cls(**{k: decode(x) for k, x in v["v"].items()})
    raise WireError(f"unknown tag {tag!r}")


def pack(message: dict[str, Any]) -> bytes:
    body = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > MAX_FRAME:
        raise WireError(f"message of {len(body)} bytes is over {MAX_FRAME}")
    return struct.pack(">I", len(body)) + body


async def read_frame(reader: asyncio.StreamReader) -> dict[str, Any] | None:
    """The next message, or None at the end of the stream."""
    try:
        head = await reader.readexactly(4)
    except asyncio.IncompleteReadError:
        return None
    (size,) = struct.unpack(">I", head)
    if size > MAX_FRAME:
        raise WireError(f"frame of {size} bytes is over {MAX_FRAME}")
    try:
        body = await reader.readexactly(size)
    except asyncio.IncompleteReadError:
        return None
    msg = json.loads(body)
    if not isinstance(msg, dict):
        raise WireError("a message is a JSON object")
    return msg


# ---- calls both ways -------------------------------------------------------------------------

Handler = Callable[[str, dict[str, Any]], Awaitable[Any]]
Send = Callable[[bytes], Awaitable[None]]


class Peer:
    """One end of the channel: calls the other side, and answers its calls with
    ``handler(method, params)``."""

    def __init__(self, reader: asyncio.StreamReader, send: Send, handler: Handler) -> None:
        self.reader = reader
        self._send = send
        self.handler = handler
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        self._running: dict[int, asyncio.Task[None]] = {}
        self.closed = asyncio.Event()

    async def call(self, method: str, seconds: float | None = None, /, **params: Any) -> Any:
        """Call the other side and wait for its answer (its error raised here)."""
        if self.closed.is_set():
            raise ConnectionError("the plugin's process isn't running")
        n = next(self._ids)
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[n] = fut
        try:
            await self._send(pack({"id": n, "m": method, "p": encode(params)}))
            if seconds is None:
                return await fut
            async with asyncio.timeout(seconds):
                return await fut
        except (asyncio.CancelledError, TimeoutError):
            if not self.closed.is_set():
                with contextlib.suppress(Exception):  # (the other side gone)
                    await self._send(pack({"cancel": n}))
            raise
        finally:
            self._waiting.pop(n, None)

    async def note(self, method: str, /, **params: Any) -> None:
        """Tell the other side something; no answer."""
        if not self.closed.is_set():
            await self._send(pack({"m": method, "p": encode(params)}))

    async def run(self) -> None:
        """Read and answer until the channel closes."""
        try:
            while (msg := await read_frame(self.reader)) is not None:
                if "cancel" in msg:
                    task = self._running.get(int(msg["cancel"]))
                    if task is not None:
                        task.cancel()
                elif "m" in msg:
                    n = msg.get("id")
                    task = asyncio.get_running_loop().create_task(
                        self._answer(n, str(msg["m"]), msg.get("p") or {})
                    )
                    if n is not None:
                        self._running[int(n)] = task
                elif "id" in msg:
                    fut = self._waiting.get(int(msg["id"]))
                    if fut is None or fut.done():
                        continue
                    if "e" in msg:
                        e = msg["e"] or {}
                        fut.set_exception(
                            _error(str(e.get("type", "Error")), str(e.get("message", "")))
                        )
                    else:
                        try:  # (an answer that can't be read fails its call, not the channel)
                            fut.set_result(decode(msg.get("r")))
                        except Exception as exc:
                            fut.set_exception(WireError(f"an answer couldn't be read: {exc}"))
        finally:
            self.closed.set()
            for fut in self._waiting.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("the plugin's process ended"))
            for task in self._running.values():
                task.cancel()

    async def _answer(self, n: Any, method: str, params: Any) -> None:
        try:
            result = await self.handler(method, decode(params))
            reply = {"id": n, "r": encode(result)}
        except asyncio.CancelledError:
            if n is not None:
                self._running.pop(int(n), None)
            return
        except Exception as exc:  # (the other side gets it as its own exception)
            reply = {"id": n, "e": {"type": type(exc).__name__, "message": str(exc)}}
        if n is not None:
            self._running.pop(int(n), None)
            with contextlib.suppress(Exception):  # (the other side gone)
                await self._send(pack(reply))


def _error(kind: str, message: str) -> Exception:
    known = KNOWN_ERRORS.get(kind)
    return known(message) if known is not None else remote_error(kind, message)
