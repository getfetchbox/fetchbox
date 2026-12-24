"""Statuses say what's true: something out, monitored and not here is "Looking for it"
while automatic search looks for it, and "Still to get" when it's searched for only when
asked (locked, held because a media server had it, or Search automatically off). The API
says which: ``asked_only`` on wanted items, counts and calendar entries, and
``automatic_search`` in /system/state; request and library statuses say ``waiting``."""

from __future__ import annotations

import httpx
from sqlalchemy import update

from fetchbox.modules.media.models import HELD_UNTIL, WantedItem
from tests.conftest import Running
from tests.pipeline import Fakes, _movie, standard_hd


async def _show(c: httpx.AsyncClient) -> dict:
    body = {"kind": "series", "tmdb_id": 95396, "monitor_mode": "all",
            "profile_id": await standard_hd(c), "search": False}  # fmt: skip
    r = await c.post("/titles", json=body)
    assert r.status_code == 201, r.text
    return dict(r.json())


async def _set(server: Running, title_id: str, **values: object) -> None:
    async with server.app.state.fb.db.sessionmaker() as s:
        await s.execute(update(WantedItem).where(WantedItem.title_id == title_id).values(**values))
        await s.commit()


async def test_items_searched_for_only_when_asked_say_so(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    movie = await _movie(c)
    show = await _show(c)
    # looked for by itself: nothing says otherwise
    t = (await c.get(f"/titles/{movie['id']}")).json()
    assert t["wanted"][0]["asked_only"] is False
    eps = (await c.get(f"/titles/{show['id']}")).json()["episodes"]
    assert eps["missing"] > 0 and eps["asked_only"] == 0
    cal = (await c.get("/calendar", params={"start": "2022-01-10", "end": "2022-02-12"})).json()
    assert cal and not any(x["asked_only"] for x in cal)
    library = (await c.get("/requests/library", params={"kind": "series"})).json()
    assert [f["state"] for f in library] == [
        {"label": "Looking for it", "tone": "missing", "held": False}
    ]

    # the movie locked, the show's episodes held (a media server had it when it was added)
    await _set(server, movie["id"], lock="manual")
    await _set(server, show["id"], next_search_at=HELD_UNTIL)
    t = (await c.get(f"/titles/{movie['id']}")).json()
    assert t["wanted"][0]["asked_only"] is True
    eps = (await c.get(f"/titles/{show['id']}")).json()["episodes"]
    assert eps["asked_only"] == eps["missing"] > 0
    cal = (await c.get("/calendar", params={"start": "2022-01-10", "end": "2022-02-12"})).json()
    assert all(x["asked_only"] for x in cal if x["kind"] == "episode")
    library = (await c.get("/requests/library", params={"kind": "series"})).json()
    # (held: what's missing of it was added while a media server had it; pages show "In Plex"
    # while the media server still has it)
    assert [f["state"] for f in library] == [
        {"label": "Still to get", "tone": "waiting", "held": True}
    ]
    assert eps["held"] == eps["missing"] and t["wanted"][0]["held"] is False  # (locked, not held)
    assert all(x["held"] and x["tmdb_id"] == 95396 for x in cal if x["kind"] == "episode")


async def test_search_automatically_off_makes_everything_still_to_get(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    await _show(c)
    assert (await c.get("/system/state")).json()["automatic_search"] is True
    r = await c.patch("/system/config", json={"search": {"automatic": False}})
    assert r.status_code == 200, r.text
    assert (await c.get("/system/state")).json()["automatic_search"] is False
    library = (await c.get("/requests/library", params={"kind": "series"})).json()
    assert [f["state"]["tone"] for f in library] == ["waiting"]
