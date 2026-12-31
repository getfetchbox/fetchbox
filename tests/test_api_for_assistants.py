"""What Fetchbox's API says for apps and assistants: a library folder's free space (numbers,
not just its words), and a busy MusicBrainz said plainly when an album's songs are chosen."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from fetchbox.providers.metadata.musicbrainz import BUSY, MusicBrainzError
from tests.conftest import Running


async def test_a_folders_free_space(server: Running, client: httpx.AsyncClient) -> None:
    storage = server.app.state.storage
    dests = (await client.get("/destinations")).json()
    assert dests and all("free_bytes" in d for d in dests)
    for d in dests:
        await storage.check(d["id"])
    after = (await client.get("/destinations")).json()
    online = [d for d in after if d["status"] in ("online", "low_space")]
    assert online, after
    for d in online:
        assert d["free_bytes"] > 0 and d["total_bytes"] >= d["free_bytes"]


async def test_choosing_songs_while_musicbrainz_is_busy(
    server: Running, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    music = server.app.state.music

    async def album_item(*_a: Any) -> str:
        return "w1"

    async def set_songs(*_a: Any, **_k: Any) -> list[str]:
        raise MusicBrainzError(BUSY)

    monkeypatch.setattr(music, "album_item", album_item)
    monkeypatch.setattr(music, "set_songs", set_songs)
    song = {"recording": "4f1e2bf4-7ad8-4f5a-9e6a-3c1d2f8b9a10", "title": "Airbag"}
    r = await client.put("/titles/t1/albums/a1/songs", json={"songs": [song]})
    assert r.status_code == 409, r.text
    assert "MusicBrainz is busy" in r.json()["detail"]
