"""What was watched on the media servers, for the API (and AI assistants): one title's
watching, and what was watched lately. The servers' own answers are tested with each
server (test_explore_personal, test_keeping); here, what the endpoints make of them."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from fetchbox.providers.media_servers import Watched
from tests.conftest import Running

WHEN = datetime(2026, 12, 1, 20, 30, tzinfo=UTC)


async def test_a_titles_watching(server: Running, client: httpx.AsyncClient) -> None:
    integrations = server.app.state.integrations
    asked: list[tuple[str, list[str]]] = []

    async def last_watched(kind: str, guids: list[str], *_a: Any) -> datetime | None:
        asked.append((kind, guids))
        return WHEN if "tmdb://603" in guids or kind == "series" else None

    async def watched_episodes(guids: list[str], *_a: Any, **_k: Any) -> dict[str, datetime]:
        return {"1:1": WHEN, "1:2": WHEN}

    integrations.last_watched = last_watched
    integrations.watched_episodes = watched_episodes

    r = await client.get("/media-servers/watched",
                         params={"kind": "movie", "name": "The Matrix", "tmdb_id": 603,
                                 "imdb_id": "tt0133093"})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json() == {"watched_at": "2026-12-01T20:30:00Z", "episodes": {}, "whose": "anyone"}
    assert asked[-1] == ("movie", ["tmdb://603", "imdb://tt0133093"])
    r = await client.get("/media-servers/watched", params={"kind": "movie", "name": "Dune"})
    assert r.json() == {"watched_at": None, "episodes": {}, "whose": "anyone"}
    show = {"kind": "series", "name": "Severance", "tvdb_id": 371980}
    r = await client.get("/media-servers/watched", params=show)
    assert r.json()["episodes"] == {"1:1": "2026-12-01T20:30:00Z", "1:2": "2026-12-01T20:30:00Z"}


async def test_watched_lately(server: Running, client: httpx.AsyncClient) -> None:
    async def recently_watched(kind: str, **_k: Any) -> list[Watched]:
        return [
            Watched(guids=["tmdb://603", "imdb://tt0133093"], name="The Matrix", when=WHEN),
            Watched(guids=["tmdb://603"], name="The Matrix", when=WHEN),  # (on two servers)
            Watched(guids=[], name="Home Video", when=WHEN),
        ]

    server.app.state.integrations.recently_watched = recently_watched
    r = await client.get("/media-servers/recently-watched", params={"kind": "movie"})
    assert r.status_code == 200, r.text
    assert r.json() == [
        {"name": "The Matrix", "tmdb_id": 603, "imdb_id": "tt0133093",
         "when": "2026-12-01T20:30:00Z"},
        {"name": "Home Video", "tmdb_id": None, "imdb_id": None, "when": "2026-12-01T20:30:00Z"},
    ]  # fmt: skip


async def test_needs_the_media_servers_scope(server: Running, client: httpx.AsyncClient) -> None:
    r = await client.post("/auth/keys", json={"name": "k", "scopes": ["media:read"]})
    async with server.client(r.json()["key"]) as k:
        got = await k.get("/media-servers/recently-watched")
        assert got.status_code == 403 and "integrations:read" in got.text


async def test_played_lately(server: Running, client: httpx.AsyncClient) -> None:
    asked: list[str] = []

    async def recently_watched(kind: str, **_k: Any) -> list[Watched]:
        asked.append(kind)
        return [Watched(guids=[], name="Portishead", when=WHEN)]

    server.app.state.integrations.recently_watched = recently_watched
    r = await client.get("/media-servers/recently-watched", params={"kind": "music"})
    assert r.status_code == 200, r.text
    assert asked == ["music"] and r.json()[0]["name"] == "Portishead"


async def test_watched_by_you(server: Running, client: httpx.AsyncClient) -> None:
    from sqlalchemy import update

    from fetchbox.modules.auth.models import AppUser
    from tests.test_auth import ui_session

    integrations = server.app.state.integrations
    asked: list[dict[str, Any]] = []

    async def watched(kind: str, guids: list[str], *_a: Any, **who: Any) -> datetime | None:
        asked.append(who)
        return WHEN

    integrations.watched = watched
    q = {"kind": "movie", "name": "The Matrix", "tmdb_id": 603, "mine": "true"}
    # an API key has no watching of its own
    r = await client.get("/media-servers/watched", params=q)
    assert r.status_code == 409 and "API key" in r.text
    async with ui_session(server) as me:
        r = await me.get("/media-servers/watched", params=q)
        assert r.status_code == 409 and "isn't linked" in r.text
        async with server.app.state.fb.db.sessionmaker() as s:
            await s.execute(update(AppUser).values(media_kind="plex", media_user_id="42",
                                                   media_user_name="sam"))  # fmt: skip
            await s.commit()
        r = await me.get("/media-servers/watched", params=q)
        assert r.status_code == 200, r.text
        assert r.json() == {"watched_at": "2026-12-01T20:30:00Z", "episodes": {}, "whose": "you"}
        assert asked == [{"media_kind": "plex", "user_id": "42", "user_name": "sam"}]
