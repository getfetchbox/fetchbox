"""Deezer names things in the country's language when asked in none (from Japan, ABBA is
"アバ" in its charts): Fetchbox asks for English names, as the artists write them; genre
names alone follow the reader's language."""

from __future__ import annotations

import httpx

from fetchbox.providers.metadata.deezer import Deezer

ALBUM = {"id": 1, "title": "Gold", "artist": {"id": 180, "name": "ABBA"}, "record_type": "album"}


def deezer(asked: list[str | None]) -> httpx.MockTransport:
    """Deezer as from Japan: names in Japanese unless asked in English."""

    def handle(req: httpx.Request) -> httpx.Response:
        lang = req.headers.get("accept-language")
        asked.append(lang)
        name = "ABBA" if lang == "en" else "アバ"
        if req.url.path == "/genre":
            pop = "ポップ" if lang == "ja" else "Pop"
            return httpx.Response(200, json={"data": [{"id": 0, "name": "All"},
                                                      {"id": 132, "name": pop}]})  # fmt: skip
        if req.url.path.startswith("/chart/"):
            album = {**ALBUM, "artist": {"id": 180, "name": name}}
            return httpx.Response(200, json={"data": [album]})
        return httpx.Response(200, json={"data": [{"id": 180, "name": name, "nb_fan": 1}]})

    return httpx.MockTransport(handle)


async def test_names_as_the_artists_write_them() -> None:
    asked: list[str | None] = []
    dz = Deezer(transport=deezer(asked))
    try:
        chart = await dz.chart_albums(0, 10)
        assert [a.artist for a in chart] == ["ABBA"]
        assert [a.name for a in await dz.artists("abba")] == ["ABBA"]
        # genres: in the reader's language
        assert [g.name for g in await dz.genres("ja")] == ["ポップ"]
    finally:
        await dz.aclose()
    assert asked == ["en", "en", "ja"]
