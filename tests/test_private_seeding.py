"""Private trackers: their torrents are shared back to the tracker's usual minimum (ratio 1,
or 3 days) before they're stopped, even with seeding off, so an account there isn't put at
risk ("hit and run"). Each client reports the torrent's private flag."""

from __future__ import annotations

from typing import Any

from fetchbox.modules.downloads.service import Policy
from fetchbox.providers.download_clients.builtin import BuiltinClient
from tests.fake_clients import Store
from tests.test_external_clients import _client

DAY = 24 * 3600


def test_off_a_public_torrent_stops_at_once_a_private_one_after_its_minimum() -> None:
    off = Policy()
    assert off.seeding_done(0.0, 0)  # public, seeding off: done once filed
    assert not off.seeding_done(0.3, DAY, private=True)
    assert off.seeding_done(1.0, 60, private=True)  # shared as much as it took
    assert off.seeding_done(0.1, 3 * DAY, private=True)  # or 3 days


def test_seeding_on_your_goal_counts_after_the_private_minimum() -> None:
    quick = Policy(seed=True, seed_ratio=0.5)
    assert quick.seeding_done(0.6, 60)
    assert not quick.seeding_done(0.6, 60, private=True)  # not before ratio 1 / 3 days
    assert quick.seeding_done(1.2, 60, private=True)
    forever = Policy(seed=True)  # no goal: never stopped
    assert not forever.seeding_done(5.0, 30 * DAY, private=True)


def test_each_client_says_whether_a_torrent_is_private() -> None:
    q, _ = _client("qbittorrent", Store())
    t: Any = q
    assert t._torrent({"hash": "a" * 40, "state": "uploading", "private": True}).private
    assert t._torrent({"hash": "a" * 40, "state": "uploading", "is_private": True}).private
    assert not t._torrent({"hash": "a" * 40, "state": "uploading"}).private
    tr: Any = _client("transmission", Store())[0]
    base = {"hashString": "B" * 40, "status": 6, "percentDone": 1.0}
    assert tr._torrent({**base, "isPrivate": True}).private
    assert not tr._torrent(base).private
    de: Any = _client("deluge", Store())[0]
    assert de._torrent("c" * 40, {"state": "Seeding", "progress": 100, "private": True}).private
    assert not de._torrent("c" * 40, {"state": "Seeding", "progress": 100}).private


def test_the_built_in_engine_reads_the_flag_once_metadata_is_in() -> None:
    class Info:
        def priv(self) -> bool:
            return True

    class Handle:
        info: Info | None = None

        def torrent_file(self) -> Info | None:
            return self.info

    engine = BuiltinClient.__new__(BuiltinClient)
    engine._private = {}
    h = Handle()
    assert not engine._is_private("r", h)  # (a magnet, no metadata yet)
    h.info = Info()
    assert engine._is_private("r", h)
