"""What a test plugin did, seen from the test: a plugin runs in its own process, so it notes
what happened in its own store (``await note(ctx, "added", title_id)``) and the test reads
the store from Fetchbox's side (``await notes(db, "hello")``)."""

from __future__ import annotations

import time
from typing import Any

from fetchbox.core.db import Database
from fetchbox.modules.plugins.store import PluginStore
from tests.torrents import until

PREFIX = "seen:"


async def note(ctx: Any, what: str, value: Any = None) -> None:
    """In the plugin: something happened (kept in order, one key each: none overwritten)."""
    await ctx.store.set(f"{PREFIX}{time.time_ns():020d}:{what}", value)


async def notes(db: Database, plugin_id: str) -> list[tuple[str, Any]]:
    """In the test: what the plugin noted, oldest first, as (what, value)."""
    store = PluginStore(db, plugin_id)
    keys = sorted(await store.keys(PREFIX))
    return [(k.split(":", 2)[2], await store.get(k)) for k in keys]


async def forget(db: Database, plugin_id: str) -> None:
    store = PluginStore(db, plugin_id)
    for k in await store.keys(PREFIX):
        await store.delete(k)


async def wait_for(db: Database, plugin_id: str, what: str, within: float = 15) -> list[Any]:
    """The values noted as `what`, once there's at least one."""

    async def got() -> bool:
        return any(k == what for k, _ in await notes(db, plugin_id))

    await until(got, within=within)
    return [v for k, v in await notes(db, plugin_id) if k == what]
