"""The channel between Fetchbox and a plugin's own process: values cross intact (the API's own
types by name, nothing else imported), and calls go both ways with answers, errors (the
API's own errors as themselves), cancelling and the end of the channel."""

from __future__ import annotations

import asyncio
import datetime as dt
from pathlib import Path
from typing import Any

import httpx
import pytest

from fetchbox_plugin import Choice, Choices, Hit, TitleDetails
from fetchbox_plugin.errors import NotFound, PermissionDenied
from fetchbox_plugin.wire import Peer, RemoteError, WireError, decode, encode, pack, read_frame


def test_values_cross_intact() -> None:
    hit = Hit(ref="cv-1", name="Saga", year=2012, facts=["72 issues"])
    details = TitleDetails(ref="cv-1", name="Saga", extra={"$t": "mine", "n": (1, 2)})
    values = [None, True, 3, 1.5, "x", [1, "a"], (1, 2), {3, 4}, b"\x00\xff",
              Path("/lib/Saga"), dt.date(2026, 12, 31), dt.datetime(2026, 12, 31, 9, 30),
              hit, details, Choices(columns=["Language"],
                                    items=[Choice(id="a", cells={"Language": "en"})])]  # fmt: skip
    for v in values:
        assert decode(encode(v)) == v, v
    r = httpx.Response(200, json={"ok": 1}, request=httpx.Request("GET", "https://api.x/y"))
    back = decode(encode(r))
    assert (
        back.status_code == 200
        and back.json() == {"ok": 1}
        and str(back.request.url) == "https://api.x/y"
    )


def test_only_the_apis_own_types_are_named() -> None:
    with pytest.raises(WireError):
        decode({"$t": "dc", "n": "os:system", "v": {}})
    with pytest.raises(WireError):
        decode({"$t": "model", "n": "subprocess:Popen", "v": {}})

    class Mine:
        pass

    with pytest.raises(WireError):
        encode(Mine())


async def _pair(left: Any, right: Any) -> tuple[Peer, Peer, list[asyncio.Task[None]]]:
    a_to_b, b_to_a = asyncio.StreamReader(), asyncio.StreamReader()

    def sender(r: asyncio.StreamReader) -> Any:
        async def send(data: bytes) -> None:
            r.feed_data(data)

        return send

    a = Peer(b_to_a, sender(a_to_b), left)
    b = Peer(a_to_b, sender(b_to_a), right)
    tasks = [asyncio.create_task(a.run()), asyncio.create_task(b.run())]
    return a, b, tasks


async def test_calls_both_ways() -> None:
    async def fetchbox(method: str, p: dict[str, Any]) -> Any:
        if method == "library.title":
            if p["title_id"] == "gone":
                raise NotFound("title gone")
            return Hit(ref=p["title_id"], name="Dune")
        if method == "http.request":
            raise PermissionDenied("network: api.evil.example isn't a declared host")
        raise LookupError(method)

    async def plugin(method: str, p: dict[str, Any]) -> Any:
        if method == "kind.parse":
            return {"title": p["name"].split(".")[0]}
        if method == "slow":
            await asyncio.sleep(30)
        raise ValueError("no such method")

    host, plug, tasks = await _pair(fetchbox, plugin)
    assert await plug.call("library.title", None, title_id="t1") == Hit(ref="t1", name="Dune")
    with pytest.raises(NotFound, match="title gone"):
        await plug.call("library.title", None, title_id="gone")
    with pytest.raises(PermissionDenied, match="declared host"):
        await plug.call("http.request", None, url="https://api.evil.example")
    assert await host.call("kind.parse", None, name="Saga.061.cbz") == {"title": "Saga"}
    with pytest.raises(ValueError, match="no such method"):
        await host.call("nope", None)
    with pytest.raises(RemoteError, match=r"library\.unknown") as got:
        await plug.call("library.unknown", None)
    assert type(got.value).__name__ == "LookupError" and not isinstance(got.value, LookupError)
    with pytest.raises(TimeoutError):
        await host.call("slow", 0.05)
    # the end of the channel: waiting calls fail, new ones refuse
    pending = asyncio.create_task(host.call("slow", None))
    await asyncio.sleep(0.01)
    host.reader.feed_eof()
    with pytest.raises(ConnectionError):
        await pending
    with pytest.raises(ConnectionError):
        await host.call("kind.parse", None, name="x")
    for t in tasks:
        t.cancel()


async def test_frames_have_a_limit() -> None:
    r = asyncio.StreamReader()
    r.feed_data((2**31).to_bytes(4, "big"))
    with pytest.raises(WireError):
        await read_frame(r)
    r = asyncio.StreamReader()
    r.feed_data(pack({"m": "x"}))
    r.feed_eof()
    assert await read_frame(r) == {"m": "x"}
    assert await read_frame(r) is None


def test_remote_errors_keep_their_name() -> None:
    from fetchbox_plugin.wire import remote_error

    e = remote_error("KeyError", "boom")
    assert isinstance(e, RemoteError) and not isinstance(e, KeyError)
    assert f"{type(e).__name__}: {e}" == "KeyError: boom"
    assert type(remote_error("not a name!", "x")).__name__ == "Error"


def test_a_packed_answer_crosses_as_read() -> None:
    """A gzip answer is sent as read (unpacked): it isn't unpacked a second time."""
    import gzip

    raw = gzip.compress(b'{"ok": 1}')
    r = httpx.Response(200, content=raw, headers={"content-encoding": "gzip",
                       "content-type": "application/json"},
                       request=httpx.Request("GET", "https://api.x/y"))  # fmt: skip
    r.read()
    back = decode(encode(r))
    assert back.json() == {"ok": 1} and "content-encoding" not in back.headers


async def test_an_unreadable_answer_fails_only_its_call() -> None:
    async def nothing(method: str, p: dict[str, Any]) -> Any:
        return {"$t": "nope"}  # (decoded on the other side as an unknown tag)

    async def bad(method: str, p: dict[str, Any]) -> Any:
        return None

    host, plug, tasks = await _pair(bad, nothing)
    plug.handler = nothing
    import fetchbox_plugin.wire as w

    real = w.encode
    w.encode = lambda v: {"$t": "nope"} if v == {"$t": "nope"} else real(v)  # type: ignore[assignment]
    try:
        with pytest.raises(WireError, match="couldn't be read"):
            await host.call("anything", 5)
    finally:
        w.encode = real  # type: ignore[assignment]
    assert await plug.call("x", 5) is None  # the channel still works
    for t in tasks:
        t.cancel()
