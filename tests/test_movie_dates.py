"""Add's lists: a batch of movies' home-release dates (digital, disc) and cinema date, for
the cards to say when each can be downloaded. Looked up with the same (cached) details the
Add dialog uses; one that can't be looked up is left out, not an error."""

from __future__ import annotations

import httpx

from tests.pipeline import Fakes


async def test_digital_disc_and_cinema_dates_for_a_batch(
    c: httpx.AsyncClient, fakes: Fakes
) -> None:
    fakes.tmdb.movies[438631]["release_dates"] = {
        "results": [
            {"iso_3166_1": "US", "release_dates": [
                {"type": 3, "release_date": "2021-10-22T00:00:00.000Z"},
                {"type": 4, "release_date": "2021-12-01T00:00:00.000Z"},
                {"type": 5, "release_date": "2022-01-11T00:00:00.000Z"}]},
        ]
    }  # fmt: skip
    r = await c.get("/discovery/movies/dates", params={"ids": "438631,999999999"})
    assert r.status_code == 200, r.text
    assert r.json() == [
        {"tmdb_id": 438631, "cinema": "2021-10-22", "digital": "2021-12-01", "disc": "2022-01-11"}
    ]  # (the unknown one left out)


async def test_at_most_forty_at_once(c: httpx.AsyncClient, fakes: Fakes) -> None:
    ids = ",".join(str(i) for i in range(1, 42))
    r = await c.get("/discovery/movies/dates", params={"ids": ids})
    assert r.status_code == 422
