"""fanart.tv's music artwork, by MusicBrainz id: an artist's wide backgrounds and photos,
and their albums' disc images (the CD itself, cut out). Only asked for when the user has
entered their own fanart.tv personal key (Settings > Posters & info); it's sent with
Fetchbox's project key, as fanart.tv's terms ask. It adds to the music pictures Fetchbox
has from elsewhere (Cover Art Archive, Deezer, Wikimedia Commons), never replaces them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

import httpx

from fetchbox.providers.metadata.open import USER_AGENT

API = "https://webservice.fanart.tv/v3"
SITE = "https://fanart.tv"
TIMEOUT = httpx.Timeout(15.0, connect=8.0)


class FanartError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class AlbumArt:
    cover: str | None = None
    disc: str | None = None  # (a transparent PNG of the disc, 1000 px)


@dataclass(frozen=True)
class ArtistArt:
    backgrounds: list[str] = field(default_factory=list)  # 1920x1080, best liked first
    photos: list[str] = field(default_factory=list)  # 1000x1000
    albums: dict[str, AlbumArt] = field(default_factory=dict)  # release group id -> art


NONE = ArtistArt()


def _likes(i: dict[str, Any]) -> int:
    try:
        return int(i.get("likes") or 0)
    except (TypeError, ValueError):
        return 0


def _urls(items: Any) -> list[str]:
    """The pictures' addresses, the best liked first (fanart.tv's own order otherwise)."""
    if not isinstance(items, list):
        return []
    good = [i for i in items if isinstance(i, dict) and isinstance(i.get("url"), str)
            and i["url"].startswith("https://")]  # fmt: skip
    return [i["url"] for i in sorted(good, key=lambda i: -_likes(i))]


def _disc(items: Any) -> str | None:
    """An album's disc image: the first disc's (a set's disc 1), the best liked of those."""
    if not isinstance(items, list):
        return None
    firsts = [i for i in items if isinstance(i, dict) and str(i.get("disc") or "1") == "1"]
    got = _urls(firsts) or _urls(items)
    return got[0] if got else None


def parse(data: Any) -> ArtistArt:
    if not isinstance(data, dict):
        return NONE
    albums: dict[str, AlbumArt] = {}
    for rg, a in (data.get("albums") or {}).items():
        if not isinstance(rg, str) or len(rg) != 36 or not isinstance(a, dict):
            continue
        covers = _urls(a.get("albumcover"))
        art = AlbumArt(cover=covers[0] if covers else None, disc=_disc(a.get("cdart")))
        if art.cover or art.disc:
            albums[rg] = art
    return ArtistArt(
        backgrounds=_urls(data.get("artistbackground")),
        photos=_urls(data.get("artistthumb")),
        albums=albums,
    )


class Fanart:
    # tests: a fake fanart.tv for every client, so none reaches the internet
    default_transport: ClassVar[httpx.AsyncBaseTransport | None] = None

    def __init__(
        self, project_key: str, personal_key: str, *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:  # fmt: skip
        self._keys = {"api_key": project_key, "client_key": personal_key}
        self._http = httpx.AsyncClient(
            base_url=API, timeout=TIMEOUT, transport=transport or self.default_transport,
            headers={"User-Agent": USER_AGENT},
        )  # fmt: skip

    async def aclose(self) -> None:
        await self._http.aclose()

    async def artist(self, mbid: str) -> ArtistArt:
        """An artist's artwork; nothing when fanart.tv has none for them."""
        try:
            r = await self._http.get(f"/music/{mbid}", params=self._keys)
        except httpx.HTTPError as exc:
            raise FanartError(f"fanart.tv couldn't be reached ({type(exc).__name__})") from None
        if r.status_code == 404:
            return NONE
        if r.status_code in (401, 403):
            raise FanartError("fanart.tv didn't accept the key")
        if r.status_code != 200:
            raise FanartError(f"fanart.tv answered {r.status_code}")
        try:
            return parse(r.json())
        except ValueError:
            raise FanartError("fanart.tv sent something unreadable") from None
