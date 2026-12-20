"""`fetchbox uninstall`: every folder asked about on its own, default keep; the library
never deleted; Docker and the .deb only told how; the Windows uninstaller's --where."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from fetchbox import cli, uninstall
from fetchbox.config import load_settings
from fetchbox.modules.storage.service import RECYCLE_DIR


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    data = tmp_path / "data"
    downloads = tmp_path / "Downloads" / "Fetchbox"
    library = tmp_path / "media" / "Movies"
    (downloads / "Torrents" / "Movies").mkdir(parents=True)
    (downloads / "Torrents" / "Movies" / "a.mkv").write_bytes(b"x" * 1000)
    (library / RECYCLE_DIR).mkdir(parents=True)
    (library / RECYCLE_DIR / "old.mkv").write_bytes(b"y" * 10)
    (library / "Kept (2001).mkv").write_bytes(b"z")
    data.mkdir()
    (data / "logs").mkdir()
    con = sqlite3.connect(data / "fetchbox.db")
    con.execute("CREATE TABLE destination (id TEXT, path TEXT)")
    con.execute("INSERT INTO destination VALUES ('d1', ?)", (str(library),))
    con.commit()
    con.close()
    monkeypatch.setenv("FETCHBOX_DOWNLOADS_ROOT", str(downloads))
    monkeypatch.setattr(uninstall, "how_installed", lambda _s: "plain")
    monkeypatch.setattr(uninstall, "stop_server", lambda _s: True)
    monkeypatch.setattr(uninstall, "remove_autostart", lambda: None)
    return {"data": data, "downloads": downloads, "library": library}


def run(home: dict[str, Path], answers: dict[str, bool]) -> tuple[int, list[str], str]:
    asked: list[str] = []
    said: list[str] = []

    def ask(q: str) -> bool:
        asked.append(q)
        return next((v for k, v in answers.items() if q.startswith(k)), False)

    code = uninstall.run(load_settings(home["data"]), ask, said.append)
    return code, asked, "\n".join(said)


def test_every_answer_no_keeps_everything(home: dict[str, Path]) -> None:
    code, asked, said = run(home, {})
    assert code == 0
    assert [q.split("?")[0] for q in asked] == [
        "Delete the downloads folder",
        "Delete Fetchbox's data (settings, library database, logs, backups, plugins)",
        "Delete Fetchbox's recycle folders (files it deleted, kept for a while) in your "
        "library folders",
    ]
    assert "1 file, 1.0 KB" in asked[0]
    assert home["data"].is_dir() and home["downloads"].is_dir()
    assert (home["library"] / RECYCLE_DIR).is_dir()
    assert "Kept     data:" in said and "never deleted" in said


def test_each_yes_deletes_only_that_folder_and_never_the_library(home: dict[str, Path]) -> None:
    code, _asked, said = run(
        home, {"Delete Fetchbox's data": True, "Delete Fetchbox's recycle": True}
    )
    assert code == 0
    assert not home["data"].exists() and not (home["library"] / RECYCLE_DIR).exists()
    assert home["downloads"].is_dir()  # (not asked to)
    assert (home["library"] / "Kept (2001).mkv").is_file()
    assert f"Deleted  data: {home['data']}" in said


def test_a_library_inside_the_downloads_folder_is_said_before_deleting(
    home: dict[str, Path], tmp_path: Path
) -> None:
    inner = home["downloads"] / "Movies"
    inner.mkdir()
    con = sqlite3.connect(home["data"] / "fetchbox.db")
    con.execute("UPDATE destination SET path = ?", (str(inner),))
    con.commit()
    con.close()
    _code, asked, _said = run(home, {})
    assert "Your library is in there" in asked[0] and str(inner) in asked[0]


def test_in_docker_and_the_deb_nothing_is_asked_or_deleted(
    home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    for how, words in (
        ("docker", "docker volume rm fetchbox-config"),
        ("deb", "sudo apt purge fetchbox"),
    ):
        monkeypatch.setattr(uninstall, "how_installed", lambda _s, h=how: h)
        code, asked, said = run(home, {"Delete": True})
        assert code == 0 and asked == [] and words in said
        assert home["data"].is_dir() and home["downloads"].is_dir()


def test_a_running_fetchbox_it_cant_stop_stops_the_uninstall(
    home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uninstall, "stop_server", lambda _s: False)
    code, asked, said = run(home, {"Delete": True})
    assert code == 1 and asked == [] and "still running" in said
    assert home["data"].is_dir()


def test_where_for_the_windows_uninstaller(home: dict[str, Path], tmp_path: Path) -> None:
    out = tmp_path / "where.txt"
    assert cli.main(["--data", str(home["data"]), "uninstall", "--where", str(out)]) == 0
    lines = dict(ln.split("=", 1) for ln in out.read_text(encoding="utf-8-sig").splitlines())
    assert lines["downloads"] == str(home["downloads"]) and lines["downloads_files"] == "1"
    assert lines["downloads_exists"] == "1" and lines["library_inside"] == ""
    assert lines["recycle"] == str(home["library"] / RECYCLE_DIR)
    assert home["data"].is_dir()  # (only says)


def test_without_a_terminal_the_command_keeps_everything(
    home: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", None)
    assert cli.main(["--data", str(home["data"]), "uninstall"]) == 0
    assert "(no terminal to answer on: kept)" in capsys.readouterr().out
    assert home["data"].is_dir() and home["downloads"].is_dir()


def test_a_download_folder_moved_elsewhere_is_asked_about_too(
    home: dict[str, Path], tmp_path: Path
) -> None:
    moved = tmp_path / "fast-disk" / "Torrents"
    moved.mkdir(parents=True)
    (moved / "b.mkv").write_bytes(b"b")
    con = sqlite3.connect(home["data"] / "fetchbox.db")
    con.execute("CREATE TABLE download_client (kind TEXT, policy TEXT)")
    con.execute(
        "INSERT INTO download_client VALUES ('builtin', ?)",
        (f'{{"save_path": "{moved.as_posix()}"}}',),
    )
    con.commit()
    con.close()
    _code, asked, _said = run(home, {"Delete the download folder (moved": True})
    assert any(
        q.startswith("Delete the download folder (moved in Settings > Downloads)?") for q in asked
    )
    assert not moved.exists() and home["downloads"].is_dir()
    out = tmp_path / "where.txt"
    assert cli.main(["--data", str(home["data"]), "uninstall", "--where", str(out)]) == 0
    assert "torrents=\n" in out.read_text(encoding="utf-8-sig")  # (gone now)
