"""Torrents you give Fetchbox yourself (Upload torrent: a .torrent file or a magnet link),
and asking trackers how many seeders a torrent has right now (an indexer's count can be
stale: YTS's often is).

No network here except ``live_seeders``, which only scrapes (asks a tracker for counts): it
never announces, so nothing is downloaded or shared by asking."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import random
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_from_bytes, unquote, urlsplit, urlunsplit

import httpx
import structlog

log = structlog.get_logger(__name__)

# asked as well as a torrent's own trackers (a magnet without any relies on these)
PUBLIC_TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
)
MAX_TORRENT = 10 * 1024 * 1024  # a .torrent this big isn't one
UPLOAD_PREFIX = "upload:"  # a candidate's download_url for a .torrent kept in the uploads folder


class TorrentError(ValueError):
    """Not a torrent we can read: why, in a sentence."""


# ---- bencode ----------------------------------------------------------------------------------


def _decode(b: bytes, i: int, spans: dict[str, tuple[int, int]], top: bool) -> tuple[Any, int]:
    c = b[i : i + 1]
    if c == b"i":
        end = b.index(b"e", i)
        return int(b[i + 1 : end]), end + 1
    if c == b"l":
        out: list[Any] = []
        i += 1
        while b[i : i + 1] != b"e":
            v, i = _decode(b, i, spans, False)
            out.append(v)
        return out, i + 1
    if c == b"d":
        d: dict[bytes, Any] = {}
        i += 1
        while b[i : i + 1] != b"e":
            k, i = _decode(b, i, spans, False)
            start = i
            v, i = _decode(b, i, spans, False)
            if top and k == b"info":
                spans["info"] = (start, i)  # (hashed as it was written)
            d[k] = v
        return d, i + 1
    if c.isdigit():
        colon = b.index(b":", i)
        n = int(b[i:colon])
        return b[colon + 1 : colon + 1 + n], colon + 1 + n
    raise ValueError(f"bad bencode at {i}")


def bdecode(b: bytes) -> tuple[Any, dict[str, tuple[int, int]]]:
    """(the value, where its top-level "info" was): raises ValueError if it isn't bencode."""
    spans: dict[str, tuple[int, int]] = {}
    try:
        v, end = _decode(b, 0, spans, True)
    except (IndexError, ValueError) as exc:
        raise ValueError(str(exc)) from None
    if end != len(b):
        raise ValueError("trailing data")
    return v, spans


def _text(v: Any) -> str:
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)


# ---- what a torrent is ------------------------------------------------------------------------


@dataclass(frozen=True)
class TorrentInfo:
    name: str
    info_hash: str  # 40 hex
    size: int | None
    trackers: tuple[str, ...] = ()
    private: bool = False
    magnet: str | None = None  # given as a magnet link
    data: bytes | None = field(default=None, repr=False)  # given as a .torrent file


def parse_torrent(data: bytes) -> TorrentInfo:
    if len(data) > MAX_TORRENT:
        raise TorrentError("that file is too big to be a .torrent")
    try:
        meta, spans = bdecode(data)
    except ValueError:
        raise TorrentError("that isn't a .torrent file") from None
    info = meta.get(b"info") if isinstance(meta, dict) else None
    if not isinstance(info, dict) or "info" not in spans:
        raise TorrentError("that isn't a .torrent file (it has no info)")
    if b"pieces" not in info and b"meta version" in info:
        raise TorrentError("a BitTorrent v2-only torrent isn't supported: use its magnet link")
    start, end = spans["info"]
    files = info.get(b"files")
    size = (
        sum(int(f.get(b"length", 0)) for f in files if isinstance(f, dict))
        if isinstance(files, list)
        else int(info.get(b"length", 0)) or None
    )
    trackers: list[str] = []
    if isinstance(meta.get(b"announce"), bytes):
        trackers.append(_text(meta[b"announce"]))
    for tier in meta.get(b"announce-list") or []:
        trackers += (
            [_text(t) for t in tier if isinstance(t, bytes)] if isinstance(tier, list) else []
        )
    return TorrentInfo(
        name=_text(info.get(b"name", b"")) or "torrent",
        info_hash=hashlib.sha1(data[start:end]).hexdigest(),  # (BitTorrent's hash)
        size=size,
        trackers=tuple(dict.fromkeys(trackers)),
        private=info.get(b"private") == 1,
        data=data,
    )


def parse_magnet(link: str) -> TorrentInfo:
    from fetchbox.providers.indexers.torznab import info_hash_from_magnet

    link = link.strip()
    if not link.lower().startswith("magnet:?"):
        raise TorrentError("a magnet link starts with magnet:?")
    h = info_hash_from_magnet(link)
    if not h:
        raise TorrentError("that magnet link has no BitTorrent hash (urn:btih:…)")
    q = parse_qs(link[len("magnet:?") :])
    size = q.get("xl", [None])[0]
    return TorrentInfo(
        name=unquote((q.get("dn") or [""])[0]) or h,
        info_hash=h,
        size=int(size) if size and size.isdigit() else None,
        trackers=tuple(dict.fromkeys(q.get("tr", []))),
        magnet=link,
    )


def keep(folder: Path, t: TorrentInfo) -> str:
    """A .torrent saved in the uploads folder: the candidate's download_url for it."""
    folder.mkdir(parents=True, exist_ok=True)
    if t.data is not None:
        (folder / f"{t.info_hash}.torrent").write_bytes(t.data)
    return f"{UPLOAD_PREFIX}{t.info_hash}"


def kept(folder: Path, download_url: str) -> bytes | None:
    """The .torrent an upload: download_url names (None: not one, or gone)."""
    h = download_url[len(UPLOAD_PREFIX) :]
    if not download_url.startswith(UPLOAD_PREFIX) or not all(c in "0123456789abcdef" for c in h):
        return None
    path = folder / f"{h}.torrent"
    return path.read_bytes() if path.is_file() else None


# ---- live seeders ------------------------------------------------------------------------------


class _Udp(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.answers: asyncio.Queue[bytes] = asyncio.Queue()

    def datagram_received(self, data: bytes, addr: Any) -> None:
        self.answers.put_nowait(data)


async def _udp_scrape(
    url: str, hashes: list[str], local: str | None, wait: float
) -> dict[str, int]:
    u = urlsplit(url)
    if not u.hostname or not u.port:
        return {}
    loop = asyncio.get_running_loop()
    transport, proto = await loop.create_datagram_endpoint(
        _Udp, remote_addr=(u.hostname, u.port), local_addr=(local, 0) if local else None
    )
    try:

        async def ask(packet: bytes) -> bytes:
            transport.sendto(packet)
            return await asyncio.wait_for(proto.answers.get(), wait)

        tid = random.getrandbits(32)
        r = await ask(struct.pack(">QII", 0x41727101980, 0, tid))
        action, rtid, conn = struct.unpack(">IIQ", r[:16])
        if action != 0 or rtid != tid:
            return {}
        tid = random.getrandbits(32)
        hs = hashes[:70]  # (a scrape takes up to about 74)
        r = await ask(struct.pack(">QII", conn, 2, tid) + b"".join(bytes.fromhex(h) for h in hs))
        action, rtid = struct.unpack(">II", r[:8])
        if action != 2 or rtid != tid:
            return {}
        out = {}
        for n, h in enumerate(hs):
            chunk = r[8 + 12 * n : 20 + 12 * n]
            if len(chunk) == 12:
                out[h] = struct.unpack(">III", chunk)[0]  # (seeders, completed, leechers)
        return out
    finally:
        transport.close()


async def _http_scrape(
    url: str, hashes: list[str], local: str | None, wait: float, transport: Any = None
) -> dict[str, int]:
    u = urlsplit(url)
    head, _, last = u.path.rpartition("/")
    if not last.startswith("announce"):
        return {}  # (no scrape address to be had)
    path = f"{head}/scrape{last[len('announce') :]}"
    qs = "&".join(f"info_hash={quote_from_bytes(bytes.fromhex(h))}" for h in hashes[:50])
    full = urlunsplit((u.scheme, u.netloc, path, (u.query + "&" if u.query else "") + qs, ""))
    t = transport or httpx.AsyncHTTPTransport(local_address=local)
    async with httpx.AsyncClient(transport=t, timeout=wait) as h:
        r = await h.get(full)
    if r.status_code != 200:
        return {}
    meta, _ = bdecode(r.content)
    files = meta.get(b"files") if isinstance(meta, dict) else None
    return {
        k.hex(): int(v.get(b"complete", 0))
        for k, v in (files or {}).items()
        if isinstance(k, bytes) and len(k) == 20 and isinstance(v, dict)
    }


async def live_seeders(
    torrents: dict[str, tuple[str, ...]],
    *,
    local: str | None = None,
    wait: float = 4.0,
    http_transport: Any = None,
) -> dict[str, int]:
    """Seeders right now, by info hash: the most any of its trackers (and the well-known
    public ones) reports. ``torrents``: info hash -> its own trackers. ``local``: the
    address to ask from (the torrent engine's VPN address). Whatever doesn't answer within
    ``wait`` seconds is left out; nothing raises."""
    by_tracker: dict[str, list[str]] = {}
    for h, own in torrents.items():
        if len(h) != 40:
            continue
        for tr in dict.fromkeys([*own[:6], *PUBLIC_TRACKERS]):
            by_tracker.setdefault(tr, []).append(h)

    async def one(tr: str, hs: list[str]) -> dict[str, int]:
        try:
            if tr.startswith("udp://"):
                return await _udp_scrape(tr, hs, local, wait)
            if tr.startswith(("http://", "https://")):
                return await _http_scrape(tr, hs, local, wait, http_transport)
        except (OSError, TimeoutError, ValueError, httpx.HTTPError, struct.error) as exc:
            log.debug("seeders.scrape_failed", tracker=tr, error=str(exc))
        return {}

    tasks = [asyncio.ensure_future(one(tr, hs)) for tr, hs in list(by_tracker.items())[:16]]
    best: dict[str, int] = {}
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(wait + 1):
            for f in asyncio.as_completed(tasks):
                for h, n in (await f).items():
                    best[h] = max(best.get(h, 0), n)
    for t in tasks:
        t.cancel()
    return best
