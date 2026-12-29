"""TV episodes by their name (Wikidata's), for Add's search of shows: "Ozymandias" is
Breaking Bad's S5 E14. Its numbers from its statements (the episode's in its season, the
season's in the show), else its description; only with its show's TMDB id; only those with
the words in their own name, an exact one first."""

from __future__ import annotations

from typing import Any

import httpx

from fetchbox.providers.metadata import SeriesDetail
from fetchbox.providers.metadata.episodes import EpisodeSearch
from tests.conftest import Running


def _item(qid: str, label: str, desc: str = "", **claims: Any) -> dict[str, Any]:
    return {"id": qid, "labels": {"en": {"value": label}} if label else {},
            "descriptions": {"en": {"value": desc}} if desc else {}, "claims": claims}  # fmt: skip


def _link(qid: str, ordinal: str | None = None) -> list[dict[str, Any]]:
    st: dict[str, Any] = {"mainsnak": {"datavalue": {"value": {"id": qid}}}, "rank": "normal"}
    if ordinal is not None:
        st["qualifiers"] = {"P1545": [{"datavalue": {"value": ordinal}}]}
    return [st]


def _text(v: str) -> list[dict[str, Any]]:
    return [{"mainsnak": {"datavalue": {"value": v}}, "rank": "normal"}]


ITEMS = {
    # Breaking Bad's: numbers from its statements
    "Q15015260": _item(
        "Q15015260",
        "Ozymandias",
        "episode of Breaking Bad (S5 E14)",
        P179=_link("Q1079", "60"),
        P4908=_link("Q2585769", "14"),
    ),
    "Q1079": _item("Q1079", "Breaking Bad", P4983=_text("1396")),
    "Q2585769": _item("Q2585769", "Breaking Bad, season 5", P179=_link("Q1079", "5")),
    # Black Mirror's: no English label (the neutral one), numbers from its description
    "Q28": {
        **_item("Q28", "", "episode of Black Mirror (S3 E4) (2016)", P179=_link("Q99")),
        "labels": {"mul": {"value": "San Junipero"}},
    },
    "Q99": _item("Q99", "Black Mirror", P4983=_text("42009")),
    # a show without a TMDB id: left out
    "Q5": _item("Q5", "Ozymandias", "episode of Somewhere (S1 E2)", P179=_link("Q6")),
    "Q6": _item("Q6", "Somewhere"),
    # no numbers anywhere: left out
    "Q7": _item("Q7", "Ozymandias", "episode of Beauty and the Beast", P179=_link("Q99")),
    # its words not in its name (its show's): left out
    "Q8": _item("Q8", "Pilot", "episode of Ozymandias Show (S1 E1)", P179=_link("Q99")),
    # the words in its name, not all of it: after the exact ones
    "Q9": _item("Q9", "Ozymandias Returns", "episode of Black Mirror (S9 E9)", P179=_link("Q99")),
}


def fake_wikidata(order: list[str]) -> httpx.MockTransport:
    def handle(req: httpx.Request) -> httpx.Response:
        p = req.url.params
        if req.url.host != "www.wikidata.org":
            return httpx.Response(404)
        if p.get("list") == "search":
            assert "haswbstatement:P31=Q21191270" in p["srsearch"]  # (episodes only)
            return httpx.Response(200, json={"query": {"search": [{"title": q} for q in order]}})
        ids = p["ids"].split("|")
        return httpx.Response(200, json={"entities": {i: ITEMS[i] for i in ids if i in ITEMS}})

    return httpx.MockTransport(handle)


async def test_episodes_by_name() -> None:
    s = EpisodeSearch(transport=fake_wikidata(["Q9", "Q5", "Q15015260", "Q7", "Q8"]))
    hits = await s.search("Ozymandias")
    await s.aclose()
    assert [(h.name, h.show, h.tmdb_id, h.season, h.episode) for h in hits] == [
        ("Ozymandias", "Breaking Bad", 1396, 5, 14),
        ("Ozymandias Returns", "Black Mirror", 42009, 9, 9),
    ]
    s = EpisodeSearch(transport=fake_wikidata(["Q28"]))
    [junipero] = await s.search("san junipero")
    await s.aclose()
    assert (junipero.name, junipero.season, junipero.episode) == ("San Junipero", 3, 4)


async def test_the_endpoint_gives_each_with_its_show(server: Running) -> None:
    """Each with its show as a search result gives it (to open Add's dialog for it); a show
    that can't be read, or Wikidata not answering: left out, nothing said."""
    disc = server.app.state.discovery
    disc.transport = fake_wikidata(["Q15015260", "Q9"])

    async def quick(tmdb_id: int) -> SeriesDetail:
        if tmdb_id != 1396:
            raise RuntimeError("TMDB doesn't have it")
        return SeriesDetail(tmdb_id=1396, name="Breaking Bad", year=2008, overview="Walter.")

    disc.series_quick = quick
    async with server.client() as c:
        r = await c.get("/discovery/episodes", params={"q": "Ozymandias"})
        assert r.status_code == 200, r.text
        assert r.json() == [{
            "name": "Ozymandias", "season": 5, "episode": 14, "wikidata": "Q15015260",
            "show": {**r.json()[0]["show"], "kind": "series", "tmdb_id": 1396,
                     "name": "Breaking Bad", "year": 2008},
        }]  # fmt: skip

        def down(req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no network")

        disc.transport = httpx.MockTransport(down)
        r = await c.get("/discovery/episodes", params={"q": "Hush"})
        assert r.status_code == 200 and r.json() == []
