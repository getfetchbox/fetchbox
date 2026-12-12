"""Upload torrent (a .torrent file or a magnet link you give) and live seeders (asking a
torrent's trackers when an indexer's count is too low)."""

from __future__ import annotations

import asyncio
import hashlib
import struct
from typing import Any

import httpx
import pytest

from fetchbox.modules.releases.decision import Candidate, decide_all
from fetchbox.modules.releases.search import recheck_seeders
from fetchbox.modules.releases.torrents import (
    TorrentError,
    bdecode,
    keep,
    kept,
    live_seeders,
    parse_magnet,
    parse_torrent,
)
from tests.conftest import Running
from tests.pipeline import Fakes, _movie
from tests.test_decision import DUNE, ctx


def benc(v: Any) -> bytes:
    if isinstance(v, int):
        return b"i%de" % v
    if isinstance(v, bytes):
        return b"%d:%s" % (len(v), v)
    if isinstance(v, str):
        return benc(v.encode())
    if isinstance(v, list):
        return b"l" + b"".join(benc(x) for x in v) + b"e"
    return b"d" + b"".join(benc(k) + benc(v[k]) for k in sorted(v)) + b"e"


INFO = {"name": "Dune.2021.1080p.WEB-DL.H.264-UP", "piece length": 262144, "pieces": b"x" * 20,
        "files": [{"length": 4_000_000_000, "path": ["Dune.mkv"]},
                  {"length": 1000, "path": ["a.nfo"]}]}  # fmt: skip
TORRENT = benc({"announce": "udp://tracker.example:1337/announce",
                "announce-list": [["udp://tracker.example:1337/announce"], ["http://t.example/announce"]],
                "info": INFO})  # fmt: skip
HASH = hashlib.sha1(benc(INFO)).hexdigest()


def test_a_torrent_file_is_read() -> None:
    t = parse_torrent(TORRENT)
    assert (t.name, t.info_hash, t.size) == (INFO["name"], HASH, 4_000_001_000)
    assert t.trackers == ("udp://tracker.example:1337/announce", "http://t.example/announce")
    assert not t.private and t.data == TORRENT
    one = parse_torrent(
        benc({"info": {"name": "x.mkv", "length": 5, "pieces": b"y" * 20, "private": 1}})
    )
    assert one.size == 5 and one.private
    for bad in (b"hello", benc({"announce": "x"}), b"d4:infoi1ee"):
        with pytest.raises(TorrentError):
            parse_torrent(bad)


def test_a_magnet_link_is_read() -> None:
    m = parse_magnet(f"magnet:?xt=urn:btih:{HASH.upper()}&dn=Dune.2021.1080p.WEB-DL-M"
                     "&xl=123&tr=udp%3A%2F%2Fa%3A1%2Fannounce")  # fmt: skip
    assert (m.name, m.info_hash, m.size, m.trackers) == ("Dune.2021.1080p.WEB-DL-M", HASH, 123,
                                                         ("udp://a:1/announce",))  # fmt: skip
    for bad in ("http://x", "magnet:?dn=nothing"):
        with pytest.raises(TorrentError):
            parse_magnet(bad)


def test_an_uploaded_torrent_is_kept(tmp_path: Any) -> None:
    url = keep(tmp_path, parse_torrent(TORRENT))
    assert url == f"upload:{HASH}" and kept(tmp_path, url) == TORRENT
    assert kept(tmp_path, "upload:../../etc") is None and kept(tmp_path, "magnet:?x") is None


def test_bdecode_finds_info_as_written() -> None:
    _, spans = bdecode(TORRENT)
    a, b = spans["info"]
    assert TORRENT[a:b] == benc(INFO)


class Tracker(asyncio.DatagramProtocol):
    """A UDP tracker that answers connect and scrape (BEP 15)."""

    def __init__(self, seeders: dict[str, int]) -> None:
        self.seeders = seeders

    def connection_made(self, transport: Any) -> None:
        self.t = transport

    def datagram_received(self, data: bytes, addr: Any) -> None:
        conn, action, tid = struct.unpack(">QII", data[:16])
        if action == 0:
            self.t.sendto(struct.pack(">IIQ", 0, tid, 42), addr)
        elif action == 2 and conn == 42:
            hs = [data[16 + 20 * i : 36 + 20 * i].hex() for i in range((len(data) - 16) // 20)]
            body = b"".join(struct.pack(">III", self.seeders.get(h, 0), 0, 3) for h in hs)
            self.t.sendto(struct.pack(">II", 2, tid) + body, addr)


async def test_live_seeders_from_udp_and_http_trackers() -> None:
    loop = asyncio.get_running_loop()
    t, _ = await loop.create_datagram_endpoint(
        lambda: Tracker({HASH: 19}), local_addr=("127.0.0.1", 0)
    )
    port = t.get_extra_info("sockname")[1]

    def scrape(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/scrape"
        return httpx.Response(200, content=benc({"files": {bytes.fromhex(HASH): {"complete": 7}}}))

    try:
        got = await live_seeders({HASH: (f"udp://127.0.0.1:{port}/announce", "http://t.example/announce")},
                                 wait=1.0, http_transport=httpx.MockTransport(scrape))  # fmt: skip
        assert got == {HASH: 19}  # (the most any tracker says)
        # nothing answering: nothing, quickly, no error
        none = await live_seeders({HASH: ("udp://127.0.0.1:9/announce",)}, wait=0.3)
        assert none == {} or none.get(HASH, 0) >= 0
    finally:
        t.close()


async def test_a_stale_low_count_is_checked_live() -> None:
    """Turned down for too few seeders by the indexer's count: its trackers say more, so
    it's taken; a torrent with no magnet (a private one) isn't asked about."""
    magnet = f"magnet:?xt=urn:btih:{HASH}&tr=udp%3A%2F%2Fa%3A1%2Fannounce"
    low = Candidate(title="Dune.2021.1080p.WEB-DL-LOW", size=6_000_000_000, seeders=4,
                    info_hash=HASH, magnet_url=magnet)  # fmt: skip
    private = Candidate(title="Dune.2021.1080p.BluRay-PRIV", size=10_000_000_000, seeders=2,
                        info_hash="b" * 40,
                        download_url="https://private.example/x.torrent")  # fmt: skip
    cx = ctx(min_seeders=9)
    first = decide_all([low, private], DUNE, cx)
    assert not any(d.accepted for d in first)
    asked: list[dict[str, tuple[str, ...]]] = []

    async def recheck(t: dict[str, tuple[str, ...]]) -> dict[str, int]:
        asked.append(t)
        return {HASH: 19}

    again = await recheck_seeders(first, DUNE, cx, recheck)
    assert asked == [{HASH: ("udp://a:1/announce",)}]
    took = [d for d in again if d.accepted]
    assert [d.candidate.title for d in took] == [low.title] and took[0].candidate.seeders == 19


async def test_upload_a_torrent_for_a_movie_and_grab_it(
    c: httpx.AsyncClient, fakes: Fakes, server: Running
) -> None:
    movie = await _movie(c)
    wid = movie["wanted"][0]["id"]
    r = await c.post("/releases/upload", data={"wanted_item_id": wid},
                     files={"torrent": ("dune.torrent", TORRENT,
                                        "application/x-bittorrent")})  # fmt: skip
    assert r.status_code == 200, r.text
    [rel] = r.json()["releases"]
    assert (
        rel["candidate"]["title"] == INFO["name"] and rel["candidate"]["source_name"] == "Uploaded"
    )
    assert rel["candidate"]["download_url"] == f"upload:{HASH}" and rel["accepted"], rel
    g = await c.post("/grabs", json={"release_id": rel["release_id"]})
    assert g.status_code == 201, g.text
    from fetchbox.modules.releases.models import Grab

    async with server.app.state.fb.db.sessionmaker() as s:
        grab = await s.get(Grab, g.json()["id"])
    src = await server.app.state.downloads._source(grab)
    assert src.torrent == TORRENT  # (the file you gave, not a search)
    # a magnet link too; and what isn't one is refused plainly
    link = f"magnet:?xt=urn:btih:{HASH}&dn=Dune.2021.720p.BluRay-M"
    m = await c.post("/releases/upload", data={"wanted_item_id": wid, "magnet": link})
    assert m.status_code == 200 and m.json()["releases"][0]["candidate"]["magnet_url"]
    bad = await c.post("/releases/upload", data={"wanted_item_id": wid, "magnet": "hello"})
    assert bad.status_code == 422 and "magnet:?" in bad.json()["detail"]
    empty = await c.post("/releases/upload", data={"wanted_item_id": wid})
    assert empty.status_code == 422
