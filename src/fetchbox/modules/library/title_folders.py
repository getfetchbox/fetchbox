"""A title's own folder: which folders already on disk belong to a title being added.

The add dialog lists them ("Use existing: The Bear, 3 seasons, 24 episodes") next to the
folder the naming would create, so new files join a show, movie or artist already there
instead of going to a second folder with the naming's name.
"""

from __future__ import annotations

import contextlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fetchbox.core import kinds
from fetchbox.modules.library.existing import folder_hints
from fetchbox.modules.library.naming import season_of_folder
from fetchbox.modules.library.probe import probe
from fetchbox.modules.releases.decision import title_key
from fetchbox.modules.storage.service import RECYCLE_DIR
from fetchbox.providers.media_servers import folder_key

MAX_FILES = 5000  # counting stops here: a huge folder isn't walked to the end


def _counts(folder: Path, kind: str) -> tuple[int, int]:
    """(media files, season folders) in a folder."""
    media = kinds.get(kind)
    files = 0
    for _dir, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in filenames:
            if media.is_media_file(f) and "sample" not in f.lower():
                files += 1
        if files >= MAX_FILES:
            break
    seasons = 0
    if kind == "series":
        with contextlib.suppress(OSError):
            seasons = sum(
                1 for e in folder.iterdir() if e.is_dir() and season_of_folder(e.name) is not None
            )
    return files, seasons


_IMDB = re.compile(r"\b(tt\d{7,9})\b", re.I)
_NFO_TMDB = (
    re.compile(r"<uniqueid[^>]*type=[\"']tmdb[\"'][^>]*>\s*(\d+)\s*<", re.I),
    re.compile(r"<tmdbid>\s*(\d+)\s*<", re.I),
    re.compile(r"themoviedb\.org/(?:movie|tv)/(\d+)", re.I),
)
_NFO_TVDB = (
    re.compile(r"<uniqueid[^>]*type=[\"']tvdb[\"'][^>]*>\s*(\d+)\s*<", re.I),
    re.compile(r"<tvdbid>\s*(\d+)\s*<", re.I),
    re.compile(r"thetvdb\.com/.*?[?&]id=(\d+)", re.I),
)
LOOKED_AT = 50  # video files looked at in one folder: enough to tell, a big one isn't walked
RUNTIME_SLACK = 15  # minutes (or 15 %): a cut, credits, another frame rate; more: another film


@dataclass
class Wanted:
    """The title being added, and all that's known of it to tell its folder from another's."""

    kind: str
    name: str
    year: int | None = None
    tmdb_id: int | None = None
    tvdb_id: int | None = None
    imdb_id: str | None = None
    runtime: int | None = None  # minutes (a movie's)
    # what the media servers have, by folder (``folder_key``): their ids ("tmdb://603")
    server: dict[str, set[str]] = field(default_factory=dict)

    def ids(self) -> set[str]:
        out = set()
        if self.tmdb_id:
            out.add(f"tmdb://{self.tmdb_id}")
        if self.tvdb_id:
            out.add(f"tvdb://{self.tvdb_id}")
        if self.imdb_id:
            out.add(f"imdb://{self.imdb_id.lower()}")
        return out


def _judge(ids: set[str], want: set[str]) -> bool | None:
    """Ids found for a folder against the title's: one of them (it), others only (not
    it), none to compare (can't tell)."""
    kinds_ = {i.split("://")[0] for i in want}
    theirs = {i for i in ids if i.split("://")[0] in kinds_}
    if ids & want:
        return True
    return False if theirs else None


def _nfo_ids(folder: Path) -> set[str]:
    """The ids in a folder's .nfo files (Kodi, Jellyfin, Emby and tinyMediaManager write
    them: movie.nfo, tvshow.nfo, <film>.nfo)."""
    out: set[str] = set()
    with contextlib.suppress(OSError):
        for e in folder.iterdir():
            if e.suffix.lower() != ".nfo" or not e.is_file() or e.stat().st_size > 1 << 20:
                continue
            with contextlib.suppress(OSError):
                text = e.read_text("utf-8", errors="replace")
                out |= {f"tmdb://{m}" for r in _NFO_TMDB for m in r.findall(text)}
                out |= {f"tvdb://{m}" for r in _NFO_TVDB for m in r.findall(text)}
                out |= {f"imdb://{m.lower()}" for m in _IMDB.findall(text)}
    return out


def _videos(folder: Path, kind: str) -> list[Path]:
    """The video files in a folder and under it (no samples, hidden or recycled ones)."""
    media = kinds.get(kind)
    out: list[Path] = []
    for d, dirnames, filenames in os.walk(folder):
        dirnames[:] = [x for x in dirnames if not x.startswith(".") and x != RECYCLE_DIR
                       and "sample" not in x.lower()]  # fmt: skip
        for f in filenames:
            if media.is_media_file(f) and "sample" not in f.lower() and not f.startswith("._"):
                out.append(Path(d) / f)
                if len(out) >= LOOKED_AT:
                    return out
    return out


def _name_ids(name: str) -> set[str]:
    h = folder_hints(name)
    out = {f"{k[:4]}://{h[k]}" for k in ("tmdb_id", "tvdb_id") if h.get(k)}
    return out | {f"imdb://{m.lower()}" for m in _IMDB.findall(name)}


def _by_years(years: set[int], year: int | None) -> bool | None:
    if not years or year is None:
        return None
    return year in years


def verdict(folder: Path, w: Wanted, *, named_year: bool) -> bool | None:
    """Whether a folder named by the title is this title's: True (it), False (another
    title's), None (nothing tells: it may be). What tells, surest first: the media server
    (which film it matched there), the folder's .nfo, ids then years in the video files'
    names, the title written inside them, their running time. A folder whose own name has
    the year is settled by the first two alone."""
    want = w.ids()
    # 1. the media server: it matched the files there to a title
    if (ids := w.server.get(folder_key(str(folder)))) and (j := _judge(ids, want)) is not None:
        return j
    # 2. a .nfo file's ids
    if (j := _judge(_nfo_ids(folder), want)) is not None:
        return j
    if named_year:
        return None
    videos = _videos(folder, w.kind)
    # 3. the folder's own name and its video files' names: ids, then years
    ids = _name_ids(folder.name).union(*(_name_ids(v.stem) for v in videos))
    if (j := _judge(ids, want)) is not None:
        return j
    years = {y for v in videos if isinstance(y := folder_hints(v.stem).get("year"), int)}
    if (j := _by_years(years, w.year)) is not None:
        return j
    if w.kind != "movie" or not videos:
        return None  # (an episode's own title and length say nothing of its show's)
    infos = [i for v in videos[:2] if (i := probe(v)) is not None]
    # 4. the title written inside the file ("Superman (2025)")
    tagged = {
        y for i in infos if i.title and isinstance(y := folder_hints(i.title).get("year"), int)
    }
    if (j := _by_years(tagged, w.year)) is not None:
        return j
    # 5. running time: far from the film's, another film
    if w.runtime:
        lengths = [i.duration_seconds / 60 for i in infos if i.duration_seconds]
        if lengths:
            slack = max(RUNTIME_SLACK, w.runtime * RUNTIME_SLACK / 100)
            if all(abs(m - w.runtime) > slack for m in lengths):
                return False
    return None


def folder_choices(
    root: Path,
    kind: str,
    *,
    name: str,
    year: int | None = None,
    tmdb_id: int | None = None,
    tvdb_id: int | None = None,
    imdb_id: str | None = None,
    runtime: int | None = None,
    server: dict[str, set[str]] | None = None,
) -> list[dict[str, Any]]:
    """Folders in ``root`` that belong to this title: one with its TMDB, TVDB or IMDb id in
    the name, or its title (and year, when both say one) unless something says the folder
    is another title's (``verdict``). Best match first."""
    try:
        entries = [
            e
            for e in root.iterdir()
            if e.is_dir() and not e.name.startswith(".") and e.name != RECYCLE_DIR
        ]
    except OSError:
        return []
    want = title_key(name)
    w = Wanted(kind, name, year, tmdb_id, tvdb_id, imdb_id, runtime, server or {})
    out: list[dict[str, Any]] = []
    for e in entries:
        if kind == "music":
            match = "title" if title_key(e.name) == want else None
        else:
            h = folder_hints(e.name)
            imdb = {m.lower() for m in _IMDB.findall(e.name)}
            if (
                (tmdb_id and h.get("tmdb_id") == tmdb_id)
                or (tvdb_id and h.get("tvdb_id") == tvdb_id)
                or (imdb_id and imdb_id.lower() in imdb)
            ):
                match = "id"
            elif (
                title_key(str(h.get("title") or "")) == want
                and not (h.get("tmdb_id") or h.get("tvdb_id") or imdb)  # another title's id
                and (year is None or h.get("year") in (None, year))
                and verdict(e, w, named_year=h.get("year") is not None) is not False
            ):
                match = "title"
            else:
                match = None
        if match is None:
            continue
        files, seasons = _counts(e, kind)
        out.append({"name": e.name, "match": match, "files": files, "seasons": seasons})
    out.sort(key=lambda c: (c["match"] != "id", -c["files"], c["name"].lower()))
    return out
