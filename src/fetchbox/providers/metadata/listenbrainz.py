"""ListenBrainz: the albums most listened to across its users this week (its sitewide
statistics, free, no key). Each with its MusicBrainz ids, so Add can take it."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import httpx

API = "https://api.listenbrainz.org"
LABS = "https://labs.api.listenbrainz.org"  # (its similar artists, by MusicBrainz id)
SIMILAR = (  # (the algorithm its own site uses for an artist's similar artists)
    "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30"
)
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
# Its servers sometimes answer with a "verifying your browser" page (against scrapers), or
# that they're busy: asked again after these pauses (seconds)
RETRY_WAITS = (2.0, 4.0)


class ListenBrainzError(Exception):
    pass


@dataclass(frozen=True)
class TopAlbum:
    album_mbid: str
    album: str
    artist_mbid: str
    artist: str
    listens: int


class ListenBrainz:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        from fetchbox.providers.metadata.musicbrainz import user_agent

        self._http = httpx.AsyncClient(
            base_url=API, timeout=TIMEOUT, transport=transport,
            headers={"User-Agent": user_agent(), "Accept": "application/json"},
        )  # fmt: skip

    async def aclose(self) -> None:
        await self._http.aclose()

    async def similar_artists(self, mbid: str, limit: int = 20) -> list[tuple[str, str]]:
        """Artists its listeners also listen to, by MusicBrainz id (never a namesake's):
        each (MusicBrainz id, name), the most alike first."""
        try:
            ask = {"artist_mbids": mbid, "algorithm": SIMILAR}
            r = await self._http.get(f"{LABS}/similar-artists/json", params=ask)
        except httpx.HTTPError as exc:
            raise ListenBrainzError(f"ListenBrainz unreachable: {type(exc).__name__}") from None
        if r.status_code >= 400:
            raise ListenBrainzError(f"ListenBrainz returned HTTP {r.status_code}")
        try:
            rows = r.json()
        except ValueError:
            raise ListenBrainzError("ListenBrainz sent something unexpected") from None
        out = [(str(x["artist_mbid"]), str(x["name"])) for x in rows if isinstance(x, dict)
               and x.get("artist_mbid") and x.get("name") and x["artist_mbid"] != mbid]  # fmt: skip
        return out[:limit]

    async def top_albums(self, range_: str = "week", count: int = 40) -> list[TopAlbum]:
        rows: list[dict[str, Any]] = []
        for wait in (0.0, *RETRY_WAITS):
            if wait:
                await asyncio.sleep(wait)
            try:
                r = await self._http.get(
                    "/1/stats/sitewide/release-groups", params={"range": range_, "count": count}
                )
            except httpx.HTTPError as exc:
                problem = f"ListenBrainz unreachable: {type(exc).__name__}"
                continue
            if r.status_code == 204:  # not computed yet
                return []
            if r.status_code in (429, 502, 503, 504):
                problem = "ListenBrainz is busy; try again shortly"
                continue
            if r.status_code >= 400:
                raise ListenBrainzError(f"ListenBrainz returned HTTP {r.status_code}")
            try:
                data = r.json()
            except ValueError:  # (its "verifying your browser" page, now and then)
                problem = "ListenBrainz sent something unexpected"
                continue
            rows = ((data if isinstance(data, dict) else {}).get("payload") or {}).get(
                "release_groups"
            ) or []
            break
        else:
            raise ListenBrainzError(problem)
        out = []
        seen: set[tuple[str, str]] = set()
        for g in rows:
            artists = g.get("artist_mbids") or []
            if not g.get("release_group_mbid") or not artists:
                continue  # without MusicBrainz ids Add couldn't take it
            same = (artists[0], (g.get("release_group_name") or "").casefold().strip())
            if same in seen:
                continue  # one album under two MusicBrainz entries: listed once
            seen.add(same)
            out.append(TopAlbum(g["release_group_mbid"], g.get("release_group_name") or "?",
                                artists[0], g.get("artist_name") or "?",
                                int(g.get("listen_count") or 0)))  # fmt: skip
        return out
