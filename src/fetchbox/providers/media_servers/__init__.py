"""Media servers (Plex, Jellyfin, Emby): told to rescan folders Fetchbox changed."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import ClassVar, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

from fetchbox.core.providers import Provider, ProviderCategory

LibraryKind = Literal["movie", "series", "music", "other"]


class MediaServerError(Exception):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind  # auth, unavailable, config, invalid_response
        self.message = message


class Library(BaseModel):
    id: str
    name: str
    kind: LibraryKind
    paths: list[str]  # as the server sees them


def _plain(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode() or text
    t = re.sub(r"[\(\[][^)\]]*[\)\]]", " ", t.casefold())  # ("(Deluxe Edition)", "[Remastered]")
    t = re.sub(r"\s*&\s*", " and ", t)
    t = re.sub(r"^the\s+", "", re.sub(r"[^\w\s]", "", t).strip())
    return re.sub(r"\s+", " ", t).strip()


def album_key(artist: str, album: str) -> str:
    """An album by its artist and name, written the same whoever wrote them: "The Beatles",
    "Abbey Road (Remastered)" and "beatles", "Abbey Road" are one."""
    return f"name://{_plain(artist)}|{_plain(album)}"


class CatalogTitle(BaseModel):
    """One title a media server has, as it names it."""

    name: str
    year: int | None = None
    ids: list[str] = []  # "tmdb://603", "imdb://tt0133093"; an album: "mbid://<MusicBrainz>"
    library: str = ""  # the library it's in, by its name
    artist: str = ""  # an album's artist ("album": the albums in its music libraries)


def check_url(v: str) -> str:
    v = v.strip().rstrip("/")
    parts = urlsplit(v)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("must be an http(s) URL, e.g. http://192.168.1.10:8096")
    return v


def parent_of(path: str) -> str:
    """The folder holding ``path``, in the path's own style (``/`` or ``\\``)."""
    sep = "\\" if "\\" in path and "/" not in path else "/"
    head = path.rstrip(sep).rsplit(sep, 1)[0]
    return head or sep


MAC_DISK = ["volumes", "macintosh hd"]  # on a Mac, /Volumes/Macintosh HD/X is /X


def _names(path: str) -> list[str]:
    """The folder names in ``path``, without a Mac's /Volumes/Macintosh HD in front."""
    parts = [x for x in path.replace("\\", "/").split("/") if x]
    return parts[2:] if [x.casefold() for x in parts[:2]] == MAC_DISK else parts


def _key(names: list[str]) -> list[str]:
    return [x.casefold() for x in names]


def folder_key(path: str) -> str:
    """A title's folder by its own name ("superman"): the same whichever way a media server
    and Fetchbox each reach the library (a Mac's disk, a container's /movies)."""
    names = _names(path)
    return names[-1].casefold() if names else ""


def same_path(a: str, b: str) -> bool:
    """The same place, written either way: ``/`` or ``\\``, a trailing separator, other
    capitals (a Mac's and Windows' disks don't mind), /Volumes/Macintosh HD in front."""
    return _key(_names(a)) == _key(_names(b))


def place(libraries: list[Library], path: str) -> tuple[Library, str] | None:
    """The library whose folder holds ``path`` (the longest folder wins), and ``path``
    written the way that library writes its folder, which is the spelling to ask the
    server about. A folder written exactly the same wins over one with other capitals
    or /Volumes/Macintosh HD in front."""
    norm = path.replace("\\", "/").rstrip("/")
    exact: tuple[int, Library] | None = None
    for lib in libraries:
        for p in lib.paths:
            root = p.replace("\\", "/").rstrip("/")
            if (norm == root or norm.startswith(root + "/")) and (
                exact is None or len(root) > exact[0]
            ):
                exact = (len(root), lib)
    if exact:
        return exact[1], path
    mine = _names(path)
    near: tuple[int, Library, str] | None = None
    for lib in libraries:
        for root in lib.paths:
            theirs = _key(_names(root))
            n = len(theirs)
            if n and _key(mine[:n]) == theirs and (near is None or n > near[0]):
                near = (n, lib, root)
    if near is None:
        return None
    n, lib, root = near
    sep = "\\" if "\\" in root and "/" not in root else "/"
    return lib, root.rstrip("/\\") + "".join(sep + x for x in mine[n:])


def covering(libraries: list[Library], path: str) -> Library | None:
    """The library whose folder holds ``path`` (see ``place``)."""
    found = place(libraries, path)
    return found[0] if found else None


class MediaLink(BaseModel):
    """Where a title is on a media server, in its web app."""

    url: str
    app: str = ""  # the server's app (Plex, Jellyfin, Emby): "Open in …"
    seasons: dict[int, str] = {}  # a show's: season number -> its page
    episodes: dict[str, str] = {}  # "season:episode" -> its page (episodes it has)
    # a show's files: file name -> (season, episode, size), which episode Plex says it is
    files: dict[str, tuple[int, int, int | None]] = {}


class Watched(BaseModel):
    """A title watched lately: its ids ("tmdb://603", "imdb://tt0133093"), its name on the
    server, and when it was last watched (a show: its latest episode)."""

    guids: list[str]
    name: str
    when: datetime


class ServerUser(BaseModel):
    """Someone on a media server: their id there, their name, and email when it says."""

    id: str
    name: str
    email: str | None = None


class MediaServerProvider(Provider):
    category: ClassVar[ProviderCategory] = "media_server"

    async def libraries(self) -> list[Library]:
        raise NotImplementedError

    async def refresh(self, folders: list[str]) -> list[str]:
        """Rescan these folders (paths as the server sees them). Returns problems worth
        telling the user (e.g. a folder no library holds); raises MediaServerError when
        the server can't be reached or refuses."""
        raise NotImplementedError

    async def files(self, library: Library, limit: int) -> list[str]:
        """Up to ``limit`` media file paths in this library, as the server sees them (to
        line up with the files Fetchbox knows). Empty: the server can't say."""
        return []

    async def exists(self, path: str) -> bool | None:
        """Does the server see this file or folder? None: it can't tell (never raises)."""
        return None

    async def link(
        self, kind: str, guids: list[str], name: str, year: int | None
    ) -> MediaLink | None:
        """Where this title is on the server (``guids`` like ``tmdb://603``,
        ``imdb://tt0133093``), or None: not there, or it can't say (never raises)."""
        return None

    async def catalog(self, kind: str) -> set[str]:
        """Every title of a kind (movie, series) the server has, as ids ("tmdb://603",
        "imdb://tt0133093", "tvdb://..."): what Add marks "In Plex". One pass, no search."""
        raise NotImplementedError

    async def catalog_items(self, kind: str) -> list[set[str]]:
        """As ``catalog``, each title's ids on their own (one an older agent matched may
        have an IMDb or TVDB id only: Fetchbox finds its TMDB id)."""
        return [{i} for i in await self.catalog(kind)]

    async def catalog_by_library(self, kind: str) -> dict[str, list[set[str]]]:
        """As ``catalog_items``, by library (its id, dashes dropped): what one person who
        sees only some libraries can watch. "": a library it can't say."""
        return {"": await self.catalog_items(kind)}

    async def catalog_folders(self, kind: str) -> list[tuple[str, set[str]]]:
        """Where each movie or show is on disk, as the server sees it, with the ids it
        matched there: (a movie's files' folder or a show's folder, {"tmdb://603", …}).
        Which film a folder named only "Superman" holds: the server already knows."""
        raise NotImplementedError

    async def catalog_titles(self, kind: str) -> list[CatalogTitle]:
        """Every title of a kind the server has, with its name, year and library (what's in
        Plex, listed). One pass, no search."""
        raise NotImplementedError

    async def watched(self, link: MediaLink, user_id: str, user_name: str) -> datetime | None:
        """When this user finished the title ``link`` points at (a movie: watched; a show:
        every episode the server has), or None: not yet, or the server can't say. Never
        raises."""
        return None

    async def last_watched(self, link: MediaLink) -> datetime | None:
        """When anyone last watched any of it, or None (never raises)."""
        return None

    async def watched_episodes(
        self, link: MediaLink, user_id: str | None = None, user_name: str | None = None
    ) -> dict[str, datetime]:
        """A show's episodes watched ("season:episode" -> when), by this user, or by anyone
        when none is given. Empty: none, or the server can't say (never raises)."""
        return {}

    async def recently_watched(
        self, kind: str, user_id: str | None = None, user_name: str | None = None, limit: int = 10
    ) -> list[Watched]:
        """Titles of a kind (movie, series) watched lately, the latest first, each once (a
        show: by its episodes): by this user, or by anyone when none is given. Empty: none,
        or the server can't say (never raises)."""
        return []

    async def continue_watching(
        self, kind: str, user_id: str | None = None, user_name: str | None = None, limit: int = 10
    ) -> list[Watched]:
        """Titles of a kind this user is partway through (Continue Watching), the latest
        first, each once: by this user, or by anyone when none is given. Empty: none, or the
        server can't say (never raises)."""
        return []

    async def machine_id(self) -> str | None:
        """Plex: the server's own id. Others: None."""
        return None

    async def users(self) -> list[ServerUser]:
        """The people who use this server (its owner too): who a requester can be linked
        to. Empty: it can't say (never raises)."""
        return []

    async def user_libraries(self, user_id: str, token: str | None = None) -> set[str] | None:
        """The ids of the libraries this user can see (Jellyfin, Emby: their access; Plex:
        what ``token``, theirs, is shown). None: every library, or it can't say."""
        return None

    async def sign_in(self, username: str, password: str) -> tuple[str, str] | None:
        """A person's own account on the server: (their id, their name), or None when it
        refuses (Jellyfin, Emby; Plex signs in on plex.tv instead)."""
        return None

    async def create_user(
        self, name: str, password: str, libraries: list[str] | None
    ) -> ServerUser:
        """A new account on the server (Jellyfin, Emby) with this password, seeing only
        these libraries (their ids; None: every one). Raises MediaServerError (a name
        that's taken: kind "conflict")."""
        raise MediaServerError("unsupported", f"{self.kind} can't make accounts")

    async def aclose(self) -> None:
        return None
