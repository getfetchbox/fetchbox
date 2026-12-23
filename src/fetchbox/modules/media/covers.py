"""Pictures kept by Fetchbox: fetched once and served from the data folder after, so they
come at once (and the browser keeps them too). Albums' covers (the Cover Art Archive's:
asked for there, each is two redirects, to archive.org then one of its servers, a second or
more apiece on every visit to the library), and the pictures chosen for titles (Change
picture: any address, some slow)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import re
import time
from pathlib import Path
from typing import Any, ClassVar

import httpx
import structlog

from fetchbox.providers.metadata.musicbrainz import COVERS, user_agent

log = structlog.get_logger(__name__)

SIZES = (250, 500, 1200)
MBID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
NONE_KEEP = 24 * 3600.0  # an album the archive has no cover for: asked again after a day
MAX_BYTES = 8 * 1024 * 1024
AT_ONCE = 6  # fetches from the archive at a time (a library page asks for many)
TIMEOUT = httpx.Timeout(30.0, connect=10.0)


def image_type(head: bytes) -> str | None:
    """The image's type, from its first bytes; None when it isn't one."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


class Copies:
    """Pictures fetched once into ``folder``, by name; served from there after."""

    # tests: a fake internet for every one, so none reaches the real one
    default_transport: ClassVar[httpx.AsyncBaseTransport | None] = None

    def __init__(self, folder: Path, *, transport: httpx.AsyncBaseTransport | None = None):
        self.folder = folder
        self.transport = transport
        self._fetching: dict[str, asyncio.Task[Path | None]] = {}
        self._at_once = asyncio.Semaphore(AT_ONCE)
        self._warming: set[asyncio.Task[None]] = set()

    async def fetched(self, name: str, url: str) -> Path | None:
        """The picture at ``url``, kept as ``name``: fetched first when it isn't there yet;
        None when there's none there, or it can't be reached now."""
        path = self.folder / name
        if path.is_file():
            return path
        with contextlib.suppress(OSError):
            if time.time() - path.with_suffix(".none").stat().st_mtime < NONE_KEEP:
                return None
        task = self._fetching.get(name)
        if task is None:  # (one fetch for everyone asking at once)
            task = asyncio.create_task(self._fetch(url, path))
            self._fetching[name] = task
            task.add_done_callback(lambda _t: self._fetching.pop(name, None))
        return await asyncio.shield(task)

    def _later(self, run: Any) -> None:
        task = asyncio.create_task(run)
        self._warming.add(task)
        task.add_done_callback(self._warming.discard)

    async def _fetch(self, url: str, path: Path) -> Path | None:
        async with self._at_once:
            try:
                async with httpx.AsyncClient(
                    timeout=TIMEOUT, follow_redirects=True,
                    transport=self.transport or self.default_transport,
                    headers={"User-Agent": user_agent()},
                ) as http, http.stream("GET", url) as r:  # fmt: skip
                    body = b""
                    if r.status_code == 200:
                        async for chunk in r.aiter_bytes():
                            body += chunk
                            if len(body) > MAX_BYTES:  # (too big to be a picture to keep)
                                break
            except httpx.HTTPError as exc:
                log.info("pictures.unreachable", url=url, error=type(exc).__name__)
                return None
        if r.status_code in (404, 410):  # (none: remembered a while, not asked every visit)
            await asyncio.to_thread(self._write, path.with_suffix(".none"), b"")
            return None
        if r.status_code != 200 or len(body) > MAX_BYTES or not image_type(body[:16]):
            log.info("pictures.unexpected", url=url, status=r.status_code)
            return None
        await asyncio.to_thread(self._write, path, body)
        return path

    def _write(self, path: Path, body: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.name}.{os.getpid()}.part")
        part.write_bytes(body)
        part.replace(path)  # (whole, or not there: never half a picture)


class Covers(Copies):
    """Albums' (release groups') front covers, by their MusicBrainz id and size."""

    def _file(self, album: str, size: int) -> Path:
        return self.folder / f"{album}-{size}"

    async def get(self, album: str, size: int = 250) -> Path | None:
        """The album's front cover; None when the archive has none, or can't be reached."""
        if not MBID.match(album) or size not in SIZES:
            return None
        return await self.fetched(f"{album}-{size}", f"{COVERS}/{album}/front-{size}")

    def warm(self, albums: list[str], size: int = 250) -> None:
        """Fetch these albums' covers in the background (an artist just added: their page
        then shows them at once, the first time too); never waited for."""

        async def run() -> None:
            for album in albums:
                with contextlib.suppress(Exception):  # (one that fails: fetched when shown)
                    await self.get(album, size)

        if albums:
            self._later(run())


def picture_key(url: str) -> str:
    """A chosen picture's name in the data folder (and in its address: a new one, new name)."""
    return hashlib.sha256(url.encode()).hexdigest()[:24]


class Pictures(Copies):
    """The pictures chosen for titles (Change picture), by their address."""

    async def get(self, url: str) -> Path | None:
        if not url.startswith(("https://", "http://")):
            return None
        return await self.fetched(picture_key(url), url)

    def warm(self, url: str) -> None:
        """Fetch it in the background (just chosen: shown at once after)."""

        async def run() -> None:
            with contextlib.suppress(Exception):
                await self.get(url)

        self._later(run())
