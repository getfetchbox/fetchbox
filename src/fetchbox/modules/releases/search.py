"""Fan a search out to every release source, then decide and rank the results.

Sources (Torznab and YAML indexers, later) implement ``ReleaseSource``. One slow or
failing source never fails the search: it is reported in ``SearchOutcome.failures``
and the others' results are still decided.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

import structlog

from fetchbox.modules.releases.decision import (
    Candidate,
    Decision,
    DecisionContext,
    Target,
    decide_all,
    select,
)
from fetchbox.providers.indexers import SearchQuery

log = structlog.get_logger(__name__)


class ReleaseSource(Protocol):
    id: str
    name: str
    priority: int  # lower wins ties

    async def search(self, query: SearchQuery) -> list[Candidate]: ...


@dataclass(frozen=True)
class SourceFailure:
    source_id: str
    source_name: str
    error: str


@dataclass(frozen=True)
class SearchOutcome:
    decisions: list[Decision]  # ranked, rejected ones included
    picks: list[Decision]  # what an automatic search grabs
    failures: list[SourceFailure]


def dedupe(candidates: Sequence[Candidate]) -> list[Candidate]:
    """The same torrent from several indexers is listed once, from the best indexer."""
    best: dict[str, Candidate] = {}
    out: list[Candidate] = []
    for c in candidates:
        if not c.info_hash:
            out.append(c)
            continue
        h = c.info_hash.lower()
        prev = best.get(h)
        if prev is None or (c.priority, -(c.seeders or 0)) < (prev.priority, -(prev.seeders or 0)):
            best[h] = c
    return out + list(best.values())


async def search(
    sources: Sequence[ReleaseSource],
    query: SearchQuery,
    target: Target,
    ctx: DecisionContext,
    *,
    source_timeout: float = 30.0,
    recheck: Recheck | None = None,
) -> SearchOutcome:
    candidates, failures = await gather(sources, query, source_timeout=source_timeout)
    decisions = decide_all(dedupe(candidates), target, ctx)
    if recheck is not None:
        decisions = await recheck_seeders(decisions, target, ctx, recheck)
    return SearchOutcome(decisions, select(decisions, target), failures)


# info hash -> its trackers, in; info hash -> seeders now, out
Recheck = Callable[[dict[str, tuple[str, ...]]], Awaitable[dict[str, int]]]
LIVE_MAX = 10  # torrents asked about per search


async def recheck_seeders(
    decisions: list[Decision], target: Target, ctx: DecisionContext, recheck: Recheck
) -> list[Decision]:
    """The torrents turned down only for too few seeders (by the indexer's count, which
    can be stale), public ones with a magnet link: their trackers asked for the live count,
    and judged again with the higher of the two."""
    from fetchbox.modules.releases.torrents import TorrentError, parse_magnet

    low: dict[str, tuple[str, ...]] = {}
    for d in decisions:
        c = d.candidate
        if (
            {r.code for r in d.rejections} == {"too_few_seeders"}
            and c.protocol == "torrent" and c.info_hash and c.magnet_url
            and len(low) < LIVE_MAX
        ):  # fmt: skip
            try:
                low[c.info_hash.lower()] = parse_magnet(c.magnet_url).trackers
            except TorrentError:
                continue
    if not low:
        return decisions
    live = await recheck(low)
    if not any(live.get(h, 0) for h in low):
        return decisions
    log.info("search.live_seeders", torrents=len(low), answered=len(live))
    again = [
        d.candidate.model_copy(update={"seeders": max(d.candidate.seeders or 0, n)})
        if (n := live.get((d.candidate.info_hash or "").lower(), 0))
        else d.candidate
        for d in decisions
    ]
    return decide_all(again, target, ctx)


async def search_source(
    src: ReleaseSource, query: SearchQuery, *, source_timeout: float = 30.0
) -> list[Candidate] | SourceFailure:
    """One source's results for the query (each marked with its source), or its failure."""
    try:
        found = await asyncio.wait_for(src.search(query), source_timeout)
    except TimeoutError:
        log.warning("search.source_timed_out", source=src.name, seconds=source_timeout)
        return SourceFailure(src.id, src.name, f"timed out after {source_timeout:g}s")
    except Exception as exc:
        log.warning("search.source_failed", source=src.name, error=str(exc))
        return SourceFailure(src.id, src.name, str(exc) or type(exc).__name__)
    return [
        c.model_copy(update={"source_id": src.id, "source_name": src.name,
                             "priority": src.priority})
        for c in found
    ]  # fmt: skip


async def gather(
    sources: Sequence[ReleaseSource], query: SearchQuery, *, source_timeout: float = 30.0
) -> tuple[list[Candidate], list[SourceFailure]]:
    """Every source's results for the query (each marked with its source), and the sources
    that failed."""
    results = await asyncio.gather(
        *(search_source(s, query, source_timeout=source_timeout) for s in sources)
    )
    candidates = [c for r in results if isinstance(r, list) for c in r]
    return candidates, [r for r in results if isinstance(r, SourceFailure)]
