"""A person's page through the API: TMDB's answer, its titles
checked ahead for an admin; one TMDB doesn't know: 404; TMDB down: 502."""

from __future__ import annotations

from typing import Any

import httpx

from fetchbox.modules.trending.explore import PersonInfo, PersonItem, PersonOut, PersonRow
from fetchbox.providers.metadata import MetadataError
from tests.conftest import Running


async def test_someone_tmdb_doesnt_know(c: httpx.AsyncClient) -> None:
    r = await c.get("/trending/explore/person/42")  # (the fake TMDB: no one by that id)
    assert r.status_code == 404, r.text
    assert (await c.get("/trending/explore/person/0")).status_code == 422


async def test_a_persons_page_through_the_api(c: httpx.AsyncClient, server: Running) -> None:
    ex = server.app.state.explore
    ready = server.app.state.ready
    warmed: list[tuple[str, list[int]]] = []
    ready.warm = lambda kind, ids: warmed.append((kind, ids))

    async def person(pid: int) -> PersonOut:
        if pid == 404:
            raise MetadataError("not_found", "TMDB has no /person/404")
        if pid == 502:
            raise MetadataError("unavailable", "TMDB unreachable: ConnectError")
        items = [PersonItem(kind="movie", tmdb_id=1, name="Film", part="Hero"),
                 PersonItem(kind="series", tmdb_id=2, name="Show"),
                 PersonItem(kind="movie", tmdb_id=3, name="Mine", title_id="t3")]  # fmt: skip
        return PersonOut(source="tmdb", person=PersonInfo(tmdb_id=pid, name="Somebody"),
                         rows=[PersonRow(key="person_acting", items=items)])  # fmt: skip

    ex.person = person
    r = await c.get("/trending/explore/person/7")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    assert body["person"]["name"] == "Somebody"
    assert [i["part"] for i in body["rows"][0]["items"]] == ["Hero", None, None]
    # an admin's: what isn't in the library checked ahead, each kind its own
    assert warmed == [("movie", [1]), ("series", [2])]
    r = await c.get("/trending/explore/person/404")
    assert r.status_code == 404 and "404" in r.text
    assert (await c.get("/trending/explore/person/502")).status_code == 502
