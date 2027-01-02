"""Music already on disk, matched to MusicBrainz: classical albums, whose tags name an
orchestra, a conductor and a composer, and whose names MusicBrainz writes its own way; a
compilation (Various Artists), which is nobody's. The albums as MusicBrainz lists them."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from fetchbox.modules.library.existing_music import ALBUM_PAGES, ExistingMusic, _credited, _fits
from fetchbox.providers.metadata.musicbrainz import AlbumResult, ArtistResult

# (id, their own name, the name albums credit them by, their sort name): MusicBrainz's
# own name for Shostakovich is in Russian; his albums credit him in English
Who = tuple[str, str, str, str]
SHOSTAKOVICH: Who = (
    "519dd32e-0000-4000-8000-000000000001",
    "Дмитрий Дмитриевич Шостакович",
    "Dmitri Shostakovich",
    "Shostakovich, Dmitri",
)
# (the same man, credited by his surname alone on some of his albums)
SHOSTAKOVICH_SHORT: Who = (SHOSTAKOVICH[0], SHOSTAKOVICH[1], "Shostakovich", SHOSTAKOVICH[3])
NELSONS: Who = (
    "14ced464-0000-4000-8000-000000000002",
    "Andris Nelsons",
    "Andris Nelsons",
    "Nelsons, Andris",
)
BSO: Who = (
    "6ed6a493-0000-4000-8000-000000000003",
    "Boston Symphony Orchestra",
    "Boston Symphony Orchestra",
    "Boston Symphony Orchestra",
)
VARIOUS: Who = (
    "89ad4ac3-39f7-470e-963a-56509c546377",
    "Various Artists",
    "Various Artists",
    "Various Artists",
)


def credit(w: Who) -> tuple[str, str]:
    """What a match says: their id, the name the album credits them by."""
    return w[0], w[2]


def _rg(
    id_: str,
    title: str,
    credits: list[Who],
    year: int | None = None,
    secondary: list[str] | None = None,
) -> AlbumResult:
    return AlbumResult(
        id=id_,
        title=title,
        primary_type="Album",
        secondary_types=secondary or [],
        release_date=date(year, 1, 1) if year else None,
        credits=[(w[0], w[1]) for w in credits],
        credit_names=[(w[0], n) for w in credits for n in dict.fromkeys((w[2], w[1], w[3]))],
    )


SYMPHONY_10 = _rg(
    "78e972a8-bdf4-47da-ba9b-bbc6226bcddb",
    "Under Stalin’s Shadow: Symphony no. 10",
    [SHOSTAKOVICH_SHORT, NELSONS, BSO],
    2015,
)
SYMPHONIES_5_8_9 = _rg(
    "b0adf68d-0f8c-4124-92b1-f52abf9da7d7",
    "Under Stalin’s Shadow: Symphonies nos. 5 / 8 / 9",
    [SHOSTAKOVICH_SHORT, NELSONS, BSO],
    2016,
)
SYMPHONIES_6_7 = _rg(
    "f2ac40e2-c631-4981-a566-7e84ba012432",
    "Under Stalin’s Shadow: Symphonies nos. 6 & 7 / Incidental Music to “King Lear”",
    [SHOSTAKOVICH, BSO, NELSONS],
    2019,
)
CLASSICAL_EXPERIENCE_II = _rg(
    "c1715072-d578-4012-84c2-3b720cd60fdf", "The Classical Experience II", [VARIOUS]
)
TRACKS = {SYMPHONY_10.id: 5, SYMPHONIES_5_8_9.id: 21, SYMPHONIES_6_7.id: 19}


class FakeMB:
    """MusicBrainz as it answers: artists by name, an artist's albums (a page of 100 each),
    album searches (by words; one artist's with artist_id), editions' track counts."""

    def __init__(
        self,
        artists: dict[str, tuple[str, ...]],
        albums: dict[str, list[AlbumResult]],
        catalogue: dict[str, int] | None = None,
    ) -> None:
        self.artists, self.by_artist, self.catalogue = artists, albums, catalogue or {}
        self.asked: list[tuple[str, Any]] = []

    async def search_artists(self, name: str, limit: int = 5) -> list[ArtistResult]:
        self.asked.append(("artists", name))
        hit = self.artists.get(name.casefold())
        return (
            [
                ArtistResult(
                    id=hit[0],
                    name=hit[1],
                    sort_name=hit[1],
                    type=None,
                    country=None,
                    disambiguation="",
                    begin_year=None,
                )
            ]
            if hit
            else []
        )

    async def albums(
        self, artist_id: str, *, pages: int | None = None, **_: Any
    ) -> list[AlbumResult]:
        self.asked.append(("albums", (artist_id, pages)))
        many = self.catalogue.get(artist_id, 0)  # (a composer's: thousands, not these)
        if many:
            assert pages is not None, "a composer's every album read, a request a second"
            return [_rg(f"other-{i}", f"Other {i}", [SHOSTAKOVICH]) for i in range(pages * 100)]
        return self.by_artist.get(artist_id, [])

    async def search_albums(
        self, album: str, *, artist_id: str | None = None, limit: int = 25
    ) -> list[AlbumResult]:
        self.asked.append(("search", (album, artist_id)))
        words = {w for w in album.casefold().replace("'", "’").split() if len(w) > 2}
        every = [a for albums in self.by_artist.values() for a in albums]
        out = [
            a for a in {a.id: a for a in every}.values() if words & set(a.title.casefold().split())
        ]
        return [a for a in out if artist_id is None or artist_id in {c[0] for c in a.credits}]

    async def editions(self, album_id: str) -> list[Any]:
        self.asked.append(("editions", album_id))

        class Edition:
            track_count = TRACKS.get(album_id, 0)

        return [Edition()]


MB = {
    SHOSTAKOVICH[0]: [SYMPHONY_10, SYMPHONIES_5_8_9, SYMPHONIES_6_7],
    VARIOUS[0]: [CLASSICAL_EXPERIENCE_II],
}
NAMES = {
    "dmitri shostakovich": SHOSTAKOVICH,
    "shostakovich": SHOSTAKOVICH,
    "boston symphony orchestra": BSO,
    "andris nelsons": NELSONS,
    "various artists": VARIOUS,
}


def _item(
    album: str, artist: str, names: list[str], files: int, year: str | None = None
) -> dict[str, Any]:
    return {
        "folder": f"{artist}/{album}",
        "artist": artist,
        "album": album,
        "names": names,
        "artist_mbid": None,
        "album_mbid": None,
        "year": year,
        "files": [{"path": f"{artist}/{album}/{i:02d}.flac", "size": 1} for i in range(files)],
    }


async def _match(mb: FakeMB, item: dict[str, Any]) -> dict[str, Any]:
    await ExistingMusic._match(ExistingMusic.__new__(ExistingMusic), mb, item, {})
    return item


def test_how_an_albums_name_fits() -> None:
    assert (
        _fits("Under Stalin's Shadow - Symphony No. 10", "Under Stalin’s Shadow: Symphony no. 10")
        == "same"
    )
    assert _fits("Under Stalin's Shadow", "Under Stalin’s Shadow: Symphony no. 10") == "part"
    assert (
        _fits(
            "Shostakovich: Under Stalin's Shadow - Symphony No. 10",
            "Under Stalin’s Shadow: Symphony no. 10",
        )
        == "part"
    )
    assert _fits("The Classical Experience 2", "The Classical Experience II") == "same"
    assert (
        _fits("Symphony", "Under Stalin’s Shadow: Symphony no. 10") is None
    )  # (one word: anything's)
    assert _fits("Leningrad", "Under Stalin’s Shadow: Symphony no. 10") is None


def test_whom_its_tags_name() -> None:
    """By any name MusicBrainz gives them; the first credited of those the tags name."""
    album = SYMPHONY_10
    assert _credited(["Boston Symphony Orchestra; Andris Nelsons"], album) == credit(NELSONS)
    assert _credited(["Boston Symphony Orchestra"], album) == credit(BSO)
    # (credited as "Shostakovich"; his own name in Russian; tagged either way)
    assert _credited(["Dmitri Shostakovich"], album) == credit(SHOSTAKOVICH_SHORT)
    assert _credited(["Shostakovich"], album) == credit(SHOSTAKOVICH_SHORT)
    assert _credited(["Shostakovich"], SYMPHONIES_6_7) == credit(SHOSTAKOVICH)
    assert _credited(["Nelsons"], album) == credit(NELSONS)  # (by their sort name)
    assert _credited(["Karajan / Berliner Philharmoniker"], album) is None
    assert _credited(["Various Artists"], CLASSICAL_EXPERIENCE_II) is None  # (nobody's)


@pytest.mark.parametrize(
    "artist,names",
    [
        (
            "Boston Symphony Orchestra & Andris Nelsons",
            ["Boston Symphony Orchestra & Andris Nelsons", "Dmitri Shostakovich"],
        ),
        (
            "Andris Nelsons; Boston Symphony Orchestra",
            ["Andris Nelsons; Boston Symphony Orchestra"],
        ),
        ("Dmitri Shostakovich", ["Dmitri Shostakovich"]),
        ("Shostakovich", ["Shostakovich"]),
    ],
)
async def test_under_stalins_shadow_found_however_its_tags_name_it(
    artist: str, names: list[str]
) -> None:
    """Symphony no. 10 (5 files): the album whose name it has, whoever its tags name."""
    item = await _match(
        FakeMB(NAMES, MB),
        _item("Under Stalin's Shadow - Symphony No. 10", artist, names, 5, "2015"),
    )
    assert item["match"] and item["match"]["album_mbid"] == SYMPHONY_10.id, item
    assert item["confidence"] == "high"  # (sure: Not in Fetchbox lists it)
    # the artist it's added as: the first credited whom its tags name, as the album credits them
    composer = any("shostakovich" in n.casefold() for n in names)
    assert (item["match"]["artist_mbid"], item["match"]["artist"]) == credit(
        SHOSTAKOVICH_SHORT if composer else NELSONS
    )


async def test_several_of_that_name_told_apart_by_their_tracks() -> None:
    """ "Under Stalin's Shadow" alone is three albums: the one with 21 tracks, for 21 files."""
    item = await _match(
        FakeMB(NAMES, MB), _item("Under Stalin's Shadow", "Andris Nelsons", ["Andris Nelsons"], 21)
    )
    assert item["match"]["album_mbid"] == SYMPHONIES_5_8_9.id and item["confidence"] == "high"
    # no edition with as many tracks as files: a guess, not listed as sure
    item = await _match(
        FakeMB(NAMES, MB), _item("Under Stalin's Shadow", "Andris Nelsons", ["Andris Nelsons"], 12)
    )
    assert item["confidence"] == "low"


async def test_a_composers_thousands_of_albums_never_all_read() -> None:
    """Shostakovich (his MusicBrainz id in the tags, as Picard writes): thousands of albums
    on MusicBrainz (an hour's reading); a few pages at most, then the album searched for
    among his."""
    mb = FakeMB(NAMES, MB, catalogue={SHOSTAKOVICH[0]: 4000})
    tagged = _item(
        "Under Stalin's Shadow - Symphony No. 10", "Dmitri Shostakovich", ["Dmitri Shostakovich"], 5
    )
    item = await _match(mb, {**tagged, "artist_mbid": SHOSTAKOVICH[0]})
    assert item["match"]["album_mbid"] == SYMPHONY_10.id
    assert ("albums", (SHOSTAKOVICH[0], ALBUM_PAGES)) in mb.asked
    assert ("search", ("Under Stalin's Shadow - Symphony No. 10", SHOSTAKOVICH[0])) in mb.asked


async def test_a_compilation_is_nobodys_and_never_reads_various_artists_albums() -> None:
    """The Classical Experience 2: Various Artists, whose albums (hundreds of thousands) are
    never read; not taken for anyone's album either."""
    mb = FakeMB(NAMES, MB, catalogue={VARIOUS[0]: 800_000})
    item = await _match(
        mb, _item("The Classical Experience 2", "Various Artists", ["Various Artists"], 18)
    )
    assert item["match"] is None
    assert not [a for a in mb.asked if a[0] == "albums"]


async def test_a_plain_album_as_before() -> None:
    """An artist's album by its very name: from their albums, no search (as it always was)."""
    portishead: Who = ("p", "Portishead", "Portishead", "Portishead")
    dummy = _rg("48140466-cff6-3222-bd55-63c27e43190d", "Dummy", [portishead], 1994)
    mb = FakeMB({"portishead": ("p", "Portishead")}, {"p": [dummy]})
    item = await _match(mb, _item("Dummy", "Portishead", ["Portishead"], 11, "1994"))
    assert item["match"]["album_mbid"] == dummy.id and item["confidence"] == "high"
    assert not [a for a in mb.asked if a[0] == "search"]
