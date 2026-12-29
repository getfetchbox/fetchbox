"""TV episodes by their name, from Wikidata: "Ozymandias" is Breaking Bad's S5 E14. TMDB and
TVmaze search shows by title only; Wikidata has an item for many episodes (the well-known
shows' nearly all), each linked to its show (which carries its TMDB id) and its season
(the episode's number in it; the season's in the show). An episode is only offered with
its show's TMDB id and both numbers. Three requests a search; no key is needed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx

from fetchbox.providers.metadata.open import (
    P_TMDB_TV,
    WIKIDATA_API,
    OpenProvider,
    _claims,
    _first,
    _label,
    _qid,
    _snak,
)

EPISODE = "Q21191270"  # television series episode
P_SERIES, P_SEASON, P_ORDINAL = "P179", "P4908", "P1545"
ASK = 10  # Wikidata's hits looked at (a few aren't usable: no show id, no numbers)
# its numbers as its description says them, when its statements don't: "episode of
# Breaking Bad (S5 E14)", "Pretty Little Liars, Season 6, Episode 20"
_NUMBERS = (
    re.compile(r"\bS(\d{1,3})\s*E(\d{1,4})\b"),
    re.compile(r"\bseason\s+(\d{1,3}),?\s+episode\s+(\d{1,4})\b", re.I),
)


@dataclass(frozen=True)
class EpisodeHit:
    name: str
    show: str  # (its name on Wikidata: Fetchbox shows TMDB's)
    tmdb_id: int  # the show's
    season: int
    episode: int
    wikidata: str


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.casefold())


def _ordinal(statement: dict[str, Any] | None) -> int | None:
    """A statement's series ordinal qualifier ("14"), as a number."""
    for q in ((statement or {}).get("qualifiers") or {}).get(P_ORDINAL, []):
        v = _snak(q)
        if isinstance(v, str) and v.isdigit():
            return int(v)
    return None


def _first_claim(e: dict[str, Any], prop: str) -> dict[str, Any] | None:
    rows = _claims(e, prop)
    return rows[0] if rows else None


class EpisodeSearch:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._open = OpenProvider(transport=transport)

    async def aclose(self) -> None:
        await self._open.aclose()

    async def _entities(self, ids: list[str]) -> dict[str, Any]:
        if not ids:
            return {}
        data = await self._open._get(
            WIKIDATA_API, "Wikidata", action="wbgetentities", ids="|".join(ids),
            props="labels|descriptions|claims", languages="en", format="json",
        )  # fmt: skip
        return {k: v for k, v in (data.get("entities") or {}).items()
                if isinstance(v, dict) and "missing" not in v}  # fmt: skip

    async def search(self, query: str, limit: int = 5) -> list[EpisodeHit]:
        """Episodes called ``query`` (or with it in their name), the best-known first, an
        exact name ahead of the rest; at most ``limit``. Wikidata failing: raised
        (MetadataError), for the caller to leave the episodes out."""
        query = query.strip()
        if not query:
            return []
        found = await self._open._get(
            WIKIDATA_API, "Wikidata", action="query", list="search", format="json",
            srsearch=f"{query} haswbstatement:P31={EPISODE}", srlimit=ASK,
        )  # fmt: skip
        ids = [x["title"] for x in (found.get("query") or {}).get("search") or []
               if isinstance(x, dict) and str(x.get("title", "")).startswith("Q")]  # fmt: skip
        episodes = await self._entities(ids)
        # its show and its season, each read once (several episodes can share them)
        linked: list[str] = []
        for e in episodes.values():
            for prop in (P_SERIES, P_SEASON):
                if (q := _qid(_snak(_first_claim(e, prop) or {}))) and q not in linked:
                    linked.append(q)
        more: dict[str, Any] = {}
        for i in range(0, len(linked), 50):
            more.update(await self._entities(linked[i : i + 50]))
        out: list[EpisodeHit] = []
        for qid in ids:
            e = episodes.get(qid)
            if e is None:
                continue
            series = more.get(_qid(_snak(_first_claim(e, P_SERIES) or {})) or "")
            tmdb = _first(series, P_TMDB_TV) if series else None
            if not (isinstance(tmdb, str) and tmdb.isdigit()):
                continue
            season_claim = _first_claim(e, P_SEASON)
            episode = _ordinal(season_claim)
            season_item = more.get(_qid(_snak(season_claim or {})) or "")
            season = _ordinal(_first_claim(season_item, P_SERIES)) if season_item else None
            desc = ((e.get("descriptions") or {}).get("en") or {}).get("value") or ""
            if season is None or episode is None:
                for rx in _NUMBERS:
                    if m := rx.search(desc):
                        season, episode = int(m.group(1)), int(m.group(2))
                        break
            name = _label(e.get("labels")) or _first(e, "P1476")
            if isinstance(name, dict):  # (a title statement: its text)
                name = name.get("text")
            if season is None or episode is None or not name:
                continue
            show = _label((series or {}).get("labels")) or ""
            out.append(EpisodeHit(name=str(name), show=show,
                                  tmdb_id=int(tmdb), season=season, episode=episode,
                                  wikidata=qid))  # fmt: skip
        # only those with the words in their own name (searching a show's name finds its
        # episodes too: Breaking Bad's Pilot, for "breaking bad"), an exact one first
        q = _key(query)
        out = [h for h in out if q in _key(h.name)]
        out.sort(key=lambda h: _key(h.name) != q)  # (stable: Wikidata's order otherwise)
        return out[:limit]
