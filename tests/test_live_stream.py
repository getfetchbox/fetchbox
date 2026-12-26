"""The pages' live updates: the event stream as plain messages, from a running server."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import uvicorn

from tests.conftest import Running
from tests.pipeline import Fakes, _movie
from tests.torrents import until


async def test_a_page_hears_a_title_added_and_removed(
    c: httpx.AsyncClient, server: Running, fakes: Fakes
) -> None:
    got: list[dict[str, Any]] = []
    # a real HTTP server (the in-process client holds a response until it ends)
    web = uvicorn.Server(
        uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    )
    serving = asyncio.create_task(web.serve())

    async def started() -> bool:
        return bool(web.started)

    await until(started, within=10)
    port = web.servers[0].sockets[0].getsockname()[1]
    live = httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}/api/v1", headers=c.headers, timeout=20
    )

    async def listen() -> None:
        async with live.stream("GET", "/events/stream", params={"messages": "true"}) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            async for line in r.aiter_lines():
                assert not line.startswith("event:")  # (plain messages: onmessage hears all)
                if line.startswith("data: "):
                    got.append(json.loads(line[6:]))
                    if got[-1]["type"] == "title.removed":
                        return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0.5)  # (connected)
    movie = await _movie(c, search=False)
    r = await c.delete(f"/titles/{movie['id']}", headers={"If-Match": movie["etag"]})
    assert r.status_code in (200, 204), r.text
    try:
        await asyncio.wait_for(task, 15)
    finally:
        await live.aclose()
        web.should_exit = True
        await serving
    types = [e["type"] for e in got]
    assert "title.added" in types and types[-1] == "title.removed"
    removed = got[-1]
    assert removed["subject"] == {"type": "title", "id": movie["id"]}
