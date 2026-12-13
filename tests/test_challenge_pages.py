"""MetaBrainz's sites (ListenBrainz, MusicBrainz) now and then answer with a "verifying your
browser" page instead of their data: asked again; still failing, Popular keeps the last
list it had rather than an error."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from fetchbox.providers.metadata import listenbrainz as lbmod
from fetchbox.providers.metadata.listenbrainz import ListenBrainz, ListenBrainzError
from fetchbox.providers.metadata.musicbrainz import MusicBrainzClient

PAGE = "<!DOCTYPE html><html><head><title>Verifying your browser</title></head></html>"
TOP = {"payload": {"release_groups": [{
    "release_group_mbid": "rg1", "release_group_name": "Dummy", "artist_mbids": ["a1"],
    "artist_name": "Portishead", "listen_count": 9}]}}  # fmt: skip


def flaky(pages: int, body: dict[str, Any]) -> tuple[httpx.MockTransport, list[int]]:
    asked: list[int] = []

    def handle(req: httpx.Request) -> httpx.Response:
        asked.append(1)
        if len(asked) <= pages:
            return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handle), asked


async def test_listenbrainz_asks_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lbmod, "RETRY_WAITS", (0.0, 0.0))
    t, asked = flaky(2, TOP)
    lb = ListenBrainz(transport=t)
    got = await lb.top_albums()
    assert [a.album for a in got] == ["Dummy"] and len(asked) == 3
    t, asked = flaky(9, TOP)
    lb = ListenBrainz(transport=t)
    with pytest.raises(ListenBrainzError, match="unexpected"):
        await lb.top_albums()
    assert len(asked) == 3  # (three tries, then it says so)


async def test_musicbrainz_asks_again() -> None:
    t, asked = flaky(1, {"artists": [{"id": "a1", "name": "Portishead", "score": 100}]})
    mb = MusicBrainzClient(transport=t, interval=0.0)
    found = await mb.search_artists("portishead")
    assert found and len(asked) == 2
    await mb.aclose()
