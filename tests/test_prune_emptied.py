"""After a delete, the folders it leaves empty go (a movie's, a season's, then the show's),
up to the library folder and never past it; a computer's own leftovers (.DS_Store, macOS
"._" files whose file is gone) don't keep one; anything else does."""

from __future__ import annotations

from pathlib import Path

from fetchbox.modules.library.service import _prune_emptied


def _touch(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def test_a_movies_emptied_folder_goes_with_its_leftovers(tmp_path: Path) -> None:
    root = tmp_path / "Movies"
    movie = root / "Dune (2021)"
    _touch(movie / ".DS_Store")
    _touch(movie / "._Dune (2021).mkv")  # (its file is gone)
    _touch(root / "Other (2020)" / "Other.mkv")
    _prune_emptied(movie, root)
    assert not movie.exists() and root.is_dir() and (root / "Other (2020)").is_dir()


def test_a_folder_with_anything_else_stays(tmp_path: Path) -> None:
    root = tmp_path / "Movies"
    movie = root / "Dune (2021)"
    _touch(movie / "poster.jpg")
    _touch(movie / ".DS_Store")
    _touch(movie / "._poster.jpg")  # (its file is there: kept)
    _touch(movie / "extras" / "x.txt")
    _prune_emptied(movie, root)
    assert (movie / "poster.jpg").exists() and (movie / ".DS_Store").exists()
    assert (movie / "._poster.jpg").exists()


def test_a_season_then_the_show_never_the_library(tmp_path: Path) -> None:
    root = tmp_path / "TV"
    show = root / "Severance"
    s1, s2 = show / "Season 01", show / "Season 02"
    s1.mkdir(parents=True)
    _touch(s2 / "Severance S02E01.mkv")
    _prune_emptied(s1, root)
    assert not s1.exists() and show.is_dir()  # (season 2 still there)
    (s2 / "Severance S02E01.mkv").unlink()
    _prune_emptied(s2, root)
    assert not show.exists() and root.is_dir()
    _prune_emptied(root, root)  # (the library folder itself: never)
    assert root.is_dir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    _prune_emptied(outside, root)  # (not inside it: left alone)
    assert outside.is_dir()
