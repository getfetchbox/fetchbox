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
        {
            "label": "Looking for it",
            "tone": "missing",
            "held": False,
            "detail": "0 of 19 episodes in your library",
        }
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
        {
            "label": "Still to get",
            "tone": "waiting",
            "held": True,
            "detail": "0 of 19 episodes in your library",
        }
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


# ---- not out until there's a date; a title its source no longer has --------------------


async def _undated(c: httpx.AsyncClient, fakes: Fakes, status: str = "Planned") -> dict:
    """Dune as a film with no date of any kind yet (Armor Wars, say)."""
    m = fakes.tmdb.movies[438631]
    m.update(release_date="", status=status)
    m.pop("release_dates", None)
    return await _movie(c)


async def test_a_film_with_no_release_date_is_not_out_and_not_searched(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    movie = await _undated(c, fakes)
    t = (await c.get(f"/titles/{movie['id']}")).json()
    assert t["no_release_date"] is True and t["theatrical_date"] is None
    w = t["wanted"][0]
    got = await server.app.state.autosearch.search(w["id"], reason="automatic")
    assert got == {"skipped": "no release date yet"}
    library = (await c.get("/requests/library", params={"kind": "movie"})).json()
    assert [f["state"]["tone"] for f in library] == ["upcoming"]
    # asked: searched (Search on its page still works)
    got = await server.app.state.autosearch.search(w["id"], reason="manual")
    assert got != {"skipped": "no release date yet"}


async def test_marked_released_without_dates_counts_as_out(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    movie = await _undated(c, fakes, status="Released")  # (an old film nobody dated)
    assert (await c.get(f"/titles/{movie['id']}")).json()["no_release_date"] is False


async def test_as_soon_as_announced_still_searches_an_undated_film(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    movie = await _undated(c, fakes)
    r = await c.patch(f"/titles/{movie['id']}", json={"minimum_availability": "announced"},
                      headers={"If-Match": movie["etag"]})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["no_release_date"] is False


async def test_the_cinema_date_falls_back_to_tmdbs_release_date(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    m = fakes.tmdb.movies[438631]
    m.update(release_date="2028-12-13", status="Planned")
    m.pop("release_dates", None)
    t = await _movie(c)
    assert t["theatrical_date"] == "2028-12-13" and t["no_release_date"] is False


async def test_a_title_tmdb_no_longer_has_says_so_and_isnt_searched(
    server: Running, c: httpx.AsyncClient, fakes: Fakes
) -> None:
    movie = await _movie(c)
    dune = fakes.tmdb.movies.pop(438631)  # TMDB removed it (Constantine 2)
    r = await c.post(f"/titles/{movie['id']}/refresh")
    assert r.status_code == 404
    t = (await c.get(f"/titles/{movie['id']}")).json()
    assert t["gone"]
    got = await server.app.state.autosearch.search(t["wanted"][0]["id"], reason="automatic")
    assert got["skipped"].startswith("its source no longer has it")
    library = (await c.get("/requests/library", params={"kind": "movie"})).json()
    assert [f["state"]["tone"] for f in library] == ["waiting"]
    # back on TMDB: found again
    fakes.tmdb.movies[438631] = dune
    assert (await c.post(f"/titles/{movie['id']}/refresh")).status_code == 200
    assert (await c.get(f"/titles/{movie['id']}")).json()["gone"] is None


def test_a_show_with_nothing_listed_yet_is_not_out_yet() -> None:
    from types import SimpleNamespace

    from fetchbox.modules.media_requests.router import _stage

    stats = SimpleNamespace(episodes=0, monitored=0, acquired=0, missing=0)
    t = SimpleNamespace(episodes=stats, albums=None, items=None, gone=None)
    assert _stage(t).tone == "upcoming"
