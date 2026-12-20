"""Uninstalling: what Fetchbox leaves on this computer, and taking it away.

``fetchbox uninstall`` (the AppImage, the plain Linux build, a pip install) and the macOS
menu bar's "Uninstall…" share this. Nothing is deleted without its own yes, and every
question's default is keep:

- the data folder (settings, library database, logs, backups, plugins);
- the downloads folder (Torrents/, and the library too when it's in there: said so);
- Fetchbox's recycle folders in your library folders (files it deleted, kept a while).

Your library folders themselves are never deleted. The program is left for you to
remove (the AppImage file, the app in the Bin), except the macOS app, which the menu
moves to the Bin. In Docker nothing here applies (the container can't remove itself,
and /data is your media): it only says the docker commands. The .deb has apt for this
(``apt purge`` deletes settings and database, keeps downloads), and Windows its
uninstaller, which asks with ``uninstall --where`` (it has no console).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from fetchbox.config import Settings
from fetchbox.modules.storage.service import RECYCLE_DIR

DEB_DATA = Path("/var/lib/fetchbox")


@dataclass
class Folder:
    path: Path
    files: int = 0
    size: int = 0

    @property
    def exists(self) -> bool:
        return self.path.is_dir()


@dataclass
class Plan:
    how: str  # docker | deb | desktop | plain
    data: Folder
    downloads: Folder
    library: list[Path] = field(default_factory=list)  # library folders (from the database)
    recycle: list[Folder] = field(default_factory=list)  # their .fetchbox-recycle, if any
    # the download folder moved elsewhere (Settings > Downloads), outside ``downloads``
    torrents: Folder | None = None
    app: Path | None = None  # the program itself (frozen builds), removed by hand

    @property
    def library_in_downloads(self) -> list[Path]:
        return [p for p in self.library if _inside(p, self.downloads.path)]

    @property
    def data_in_downloads(self) -> bool:
        return _inside(self.data.path, self.downloads.path)


def _inside(p: Path, folder: Path) -> bool:
    try:
        p.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def measure(path: Path) -> Folder:
    """A folder with its file count and size (symlinks not followed; unreadable skipped)."""
    f = Folder(path)
    if not f.exists:
        return f
    for root, _dirs, files in os.walk(path, onerror=lambda _e: None):
        for name in files:
            with contextlib.suppress(OSError):
                f.size += (Path(root) / name).lstat().st_size
                f.files += 1
    return f


def how_installed(settings: Settings) -> str:
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return "docker"
    if sys.platform.startswith("linux") and _inside(settings.data_dir, DEB_DATA):
        return "deb"
    if getattr(sys, "frozen", False) and sys.platform in ("win32", "darwin"):
        return "desktop"
    return "plain"


def library_folders(settings: Settings) -> list[Path]:
    """The library folders, read from the database (SQLite only; none if it can't be)."""
    db = settings.data_dir / "fetchbox.db"
    if not settings.database_url.startswith("sqlite") or not db.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT path FROM destination").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []
    return [Path(r[0]) for r in rows if r[0]]


def custom_torrents(settings: Settings) -> Path | None:
    """The built-in client's download folder when it was moved (Settings > Downloads)."""
    db = settings.data_dir / "fetchbox.db"
    if not settings.database_url.startswith("sqlite") or not db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT policy FROM download_client WHERE kind = 'builtin'"
            ).fetchone()
        finally:
            con.close()
        policy = json.loads(row[0]) if row and row[0] else {}
    except (sqlite3.Error, ValueError):
        return None
    path = policy.get("save_path") if isinstance(policy, dict) else None
    return Path(path) if isinstance(path, str) and path.strip() else None


def app_path() -> Path | None:
    """The program to remove by hand: the .app, the AppImage, the folder, the binary."""
    if os.environ.get("APPIMAGE"):
        return Path(os.environ["APPIMAGE"])
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    for parent in exe.parents:
        if parent.suffix == ".app":
            return parent
    return exe


def plan(settings: Settings) -> Plan:
    library = library_folders(settings)
    recycle = [r for r in (measure(p / RECYCLE_DIR) for p in library) if r.exists]
    moved = custom_torrents(settings)
    outside = moved is not None and not _inside(moved, settings.downloads_dir)
    return Plan(
        how=how_installed(settings),
        data=measure(settings.data_dir),
        downloads=measure(settings.downloads_dir),
        library=library,
        recycle=recycle,
        torrents=measure(moved) if outside and moved is not None else None,
        app=app_path(),
    )


def size_text(n: int) -> str:
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.1f} TB"  # pragma: no cover


def folder_text(f: Folder) -> str:
    return f"{f.path} ({f.files:,} file{'' if f.files == 1 else 's'}, {size_text(f.size)})"


def docker_text() -> str:
    return (
        "Fetchbox runs in Docker: remove it from the host, not from inside the container.\n"
        "  docker rm -f fetchbox                      # the container\n"
        "  docker rmi ghcr.io/getfetchbox/fetchbox    # the image\n"
        "  docker volume rm fetchbox-config           # /config: settings and database\n"
        "(with compose: docker compose down, and -v to remove the named volumes too).\n"
        "Your /data folder on the host (library and downloads) is yours: Docker never\n"
        "deletes a mapped folder; delete it yourself only if you want it gone."
    )


def deb_text() -> str:
    return (
        "Fetchbox was installed as a package (the service). Remove it with apt:\n"
        "  sudo apt remove fetchbox   # the program; settings, database and downloads kept\n"
        "  sudo apt purge fetchbox    # also settings, database and the fetchbox user\n"
        f"Downloads in {DEB_DATA / 'Downloads'} are kept either way: delete them yourself\n"
        "if you want them gone."
    )


def stop_server(settings: Settings) -> bool:
    """Stop a running Fetchbox (through its tray token, else its pid). True: none left."""
    from fetchbox import tray

    sup = tray.Supervisor(settings)
    if not sup.ping():
        return True
    info = tray.read_handover(settings.data_dir, settings.port)
    if info is None:
        return False  # not one a tray started: can't stop it safely from here
    sup._shut_down_other(str(info["token"]), info.get("pid"))
    return not sup.ping()


def remove_autostart() -> None:
    from fetchbox import tray

    with contextlib.suppress(OSError, ImportError):
        if tray.autostart_enabled():
            tray.set_autostart(False)


def delete(folder: Path) -> str | None:
    """Delete a folder; the error, if any part of it couldn't be."""
    errors: list[str] = []

    def failed(_fn: object, path: str, exc: object) -> None:
        errors.append(path)

    if not folder.exists():
        return None
    shutil.rmtree(folder, onexc=failed)
    return f"{len(errors)} item(s) couldn't be deleted, e.g. {errors[0]}" if errors else None


def where(settings: Settings, out: Path) -> None:
    """For the Windows uninstaller (no console): what it asks about, as key=value lines."""
    p = plan(settings)
    lines = [
        f"data={p.data.path}",
        f"downloads={p.downloads.path}",
        f"downloads_exists={int(p.downloads.exists)}",
        f"downloads_files={p.downloads.files}",
        f"downloads_size={size_text(p.downloads.size)}",
        f"library_inside={';'.join(str(x) for x in p.library_in_downloads)}",
        f"recycle={';'.join(str(r.path) for r in p.recycle)}",
        f"torrents={p.torrents.path if p.torrents and p.torrents.exists else ''}",
    ]
    # (with a BOM: the Windows uninstaller reads it as UTF-8 then, names with accents too)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


Ask = Callable[[str], bool]


def run(
    settings: Settings,
    ask: Ask,
    say: Callable[[str], None],
    remove_app: Callable[[Path], bool] | None = None,
) -> int:
    """The whole uninstall, asking with ``ask`` (yes/no, default no) and telling with
    ``say``; ``remove_app`` (the macOS menu: to the Bin) takes the program away too."""
    p = plan(settings)
    if p.how == "docker":
        say(docker_text())
        return 0
    if p.how == "deb":
        say(deb_text())
        return 0

    if not stop_server(settings):
        say(
            f"Fetchbox is still running at port {settings.port}. Quit it first (the tray's "
            "Quit Fetchbox, or stop the command running it), then uninstall again."
        )
        return 1
    remove_autostart()
    say("Uninstalling Fetchbox: nothing is deleted unless you say so (each question: keep).")

    deleted: list[str] = []
    kept: list[str] = []
    problems: list[str] = []

    def go(folder: Folder, label: str) -> None:
        err = delete(folder.path)
        if err:
            problems.append(f"{label}: {err}")
        else:
            deleted.append(f"{label}: {folder.path}")

    # the downloads folder first: when the data folder is inside it, one answer covers both
    if p.downloads.exists:
        warn = ""
        if p.library_in_downloads:
            names = ", ".join(str(x) for x in p.library_in_downloads)
            warn = f"\nYour library is in there ({names}): deleting it deletes your media."
        if p.data_in_downloads:
            warn += "\nFetchbox's data folder is in there too."
        if ask(f"Delete the downloads folder?\n  {folder_text(p.downloads)}{warn}"):
            go(p.downloads, "downloads")
        else:
            kept.append(f"downloads: {p.downloads.path}")
    if p.torrents is not None and p.torrents.exists:
        inside = [x for x in p.library if _inside(x, p.torrents.path)]
        warn = f"\nYour library is in there ({', '.join(map(str, inside))})." if inside else ""
        if ask(
            "Delete the download folder (moved in Settings > Downloads)?\n"
            f"  {folder_text(p.torrents)}{warn}"
        ):
            go(p.torrents, "download folder")
        else:
            kept.append(f"download folder: {p.torrents.path}")
    data_gone = p.data_in_downloads and any(d.startswith("downloads:") for d in deleted)
    if p.data.exists and not data_gone:
        if ask(
            "Delete Fetchbox's data (settings, library database, logs, backups, plugins)?\n"
            f"  {folder_text(p.data)}\nKeep it if you might install Fetchbox again."
        ):
            go(p.data, "data")
        else:
            kept.append(f"data: {p.data.path}")
    recycle = [r for r in p.recycle if r.path.is_dir()]
    if recycle:
        listing = "\n".join(f"  {folder_text(r)}" for r in recycle)
        if ask(
            "Delete Fetchbox's recycle folders (files it deleted, kept for a while) in your "
            f"library folders?\n{listing}"
        ):
            for r in recycle:
                go(r, "recycle")
        else:
            kept.extend(f"recycle: {r.path}" for r in recycle)

    say("")
    for line in deleted:
        say(f"Deleted  {line}")
    for line in kept:
        say(f"Kept     {line}")
    for line in problems:
        say(f"Problem  {line}")
    if p.library:
        say("Your library folders are never deleted: " + ", ".join(str(x) for x in p.library))
    if p.app is not None and remove_app is not None and remove_app(p.app):
        say(f"Moved to the Bin  {p.app}")
    elif p.app is not None:
        say(f"Last, delete the program itself: {p.app}")
    else:
        say("Last, remove the program itself (e.g. pip uninstall fetchbox).")
    return 1 if problems else 0
