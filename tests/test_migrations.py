"""Every ORM change must ship with a matching Alembic migration."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import IntegrityError

from fetchbox import migrations
from fetchbox.core.db import Base
from fetchbox.models import load_all_models


def test_no_drift_between_models_and_migrations(tmp_path: Path) -> None:
    db = (tmp_path / "drift.db").as_posix()
    migrations.upgrade(f"sqlite+aiosqlite:///{db}")
    load_all_models()
    engine = create_engine(f"sqlite:///{db}")
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": True})
            assert compare_metadata(ctx, Base.metadata) == []
    finally:
        engine.dispose()


def test_downgrade_to_base_and_back(tmp_path: Path) -> None:
    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'rt.db').as_posix()}"
    migrations.upgrade(url)
    command.downgrade(migrations.alembic_config(url), "base")
    migrations.upgrade(url)


def _insert(conn: Any, table: str, **values: Any) -> str:
    """A row with every required column filled in (placeholders; the check is on the kind)."""
    for _cid, name, typ, notnull, default, pk in conn.exec_driver_sql(
        f"PRAGMA table_info({table})"
    ):
        if (notnull or pk) and default is None and name not in values:
            values[name] = 1 if "INT" in typ.upper() else f"{name}-{uuid4().hex[:8]}"
    cols, params = ", ".join(values), ", ".join(f":{c}" for c in values)
    conn.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({params})"), values)
    return str(values.get("id", ""))  # (link tables have none)


def test_kind_columns_open_for_plugin_kinds_and_back(tmp_path: Path) -> None:
    """0022: titles and library folders take a plugin's kind; core rows are kept; going back
    refuses (and changes nothing) while a plugin's rows exist, then restores the old rule."""
    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'kinds.db').as_posix()}"
    migrations.upgrade(url, "0021_media_file_sidecar")
    engine = create_engine(url.replace("+aiosqlite", ""))
    try:
        with engine.begin() as conn:
            profile = _insert(conn, "quality_profile", name="Any")
            node = _insert(conn, "storage_node", kind="local", name="This computer")
            title = {"profile_id": profile}
            folder = {"node_id": node, "link_mode": "copy"}
            for kind in ("movie", "series", "music"):
                _insert(conn, "title", kind=kind, name=kind, **title)
                _insert(conn, "destination", media_kind=kind, name=kind, **folder)
            with pytest.raises(IntegrityError):
                _insert(conn, "title", kind="comic", name="before", **title)

        migrations.upgrade(url)
        with engine.begin() as conn:
            _insert(conn, "title", kind="comic", name="Saga", **title)
            _insert(conn, "destination", media_kind="comic", name="Comics", **folder)
            for bad in ("", "c", "Comic", "graphicnovel"):
                with pytest.raises(IntegrityError), conn.begin_nested():
                    _insert(conn, "title", kind=bad, name=f"bad {bad}", **title)
        with engine.connect() as conn:
            rows = conn.exec_driver_sql("SELECT kind FROM title ORDER BY kind").scalars().all()
            assert rows == ["comic", "movie", "music", "series"]

        engine.dispose()
        with pytest.raises(RuntimeError, match="plugin's media kind"):
            command.downgrade(migrations.alembic_config(url), "0021_media_file_sidecar")
        with engine.connect() as conn:  # nothing changed
            assert conn.exec_driver_sql("SELECT count(*) FROM title").scalar() == 4
            version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
            assert version == "0022_open_media_kinds"

        with engine.begin() as conn:
            conn.exec_driver_sql("DELETE FROM title WHERE kind = 'comic'")
            conn.exec_driver_sql("DELETE FROM destination WHERE media_kind = 'comic'")
        engine.dispose()
        command.downgrade(migrations.alembic_config(url), "0021_media_file_sidecar")
        with engine.begin() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM title").scalar() == 3
            assert conn.exec_driver_sql("SELECT count(*) FROM destination").scalar() == 3
            with pytest.raises(IntegrityError):
                _insert(conn, "title", kind="comic", name="after", **title)
    finally:
        engine.dispose()


def _rebuild_points() -> list[str]:
    """The revision just before each migration that rebuilds a table (SQLite batch mode:
    copy, drop, rename), where a dropped table could take its linked rows with it."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory(str(migrations.HERE))
    out = []
    for rev in script.walk_revisions():
        source = Path(rev.path).read_text(encoding="utf-8")
        if "batch_alter_table" in source and rev.down_revision:
            out.append(str(rev.down_revision))
    return sorted(set(out))


# Columns with a CHECK on their values: a value each allows
_VALID = {
    "kind": "movie", "media_kind": "movie", "state": "missing", "status": "queued",
    "link_mode": "copy", "lock": None, "monitor_mode": "all", "media": "video",
    "outcome": "ok", "role": "admin", "reason": "manual", "queue": "default",
    "info_hash": "0" * 40, "scope": "title",
}  # fmt: skip


def _fill_every_table(conn: Any) -> dict[str, str]:
    """One row in every table, each linked to a row of every table it refers to (so a
    cascade anywhere would show). Parents first. Returns {table: row id}."""
    tables = [r[0] for r in conn.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "AND name != 'alembic_version'")]  # fmt: skip
    fks = {t: list(conn.exec_driver_sql(f"PRAGMA foreign_key_list({t})")) for t in tables}
    ids: dict[str, str] = {}
    pending = list(tables)
    while pending:
        ready = [t for t in pending if all(f[2] in ids or f[2] == t for f in fks[t])]
        assert ready, f"circular references among {pending}"
        for t in ready:
            values: dict[str, Any] = {}
            cols = {c[1]: c for c in conn.exec_driver_sql(f"PRAGMA table_info({t})")}
            for f in fks[t]:
                if f[2] != t and f[3] in cols:
                    values[f[3]] = ids[f[2]]
            for name in cols:
                if name in _VALID and name not in values:
                    values[name] = _VALID[name]
            if t == "album":
                values["kind"] = "album"
            if "id" in cols:
                # (a number id, as compat_id's: the next one; others are text)
                numeric = "INT" in str(cols["id"][2]).upper()
                values.setdefault("id", 1 if numeric else f"{t[:18]}-{uuid4().hex[:6]}")
            try:
                with conn.begin_nested():
                    _insert(conn, t, **values)
            except IntegrityError as exc:
                raise AssertionError(f"couldn't fill {t}: {exc.orig}") from None
            ids[t] = str(values.get("id", ""))
            pending.remove(t)
    return ids


def _count(conn: Any, table: str) -> int:
    return int(conn.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar() or 0)


@pytest.mark.parametrize("start", _rebuild_points())
def test_upgrading_keeps_every_row(tmp_path: Path, start: str) -> None:
    """Upgrading never deletes data. SQLite rebuilds a table to change it, and dropping the
    old one with foreign keys on cascades: 0.10.1's 0022 rebuilt `title` and so deleted
    every season, episode, album, track, wanted item, file link and blocklist entry of the
    titles already there. Every row in every table must survive, links intact."""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'keep.db').as_posix()}"
    migrations.upgrade(url, start)
    engine = create_engine(url.replace("+aiosqlite", ""))
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            filled = _fill_every_table(conn)
            before = {t: _count(conn, t) for t in filled}
        engine.dispose()

        migrations.upgrade(url)
        with engine.connect() as conn:
            version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
            assert version == migrations.head_revision(), f"stayed at {version}: not upgraded"
            after = {t: _count(conn, t) for t in filled}
            lost = {t: f"{before[t]} → {after[t]}" for t in filled if after[t] < before[t]}
            assert not lost, f"upgrading from {start} deleted rows: {lost}"
            broken = list(conn.exec_driver_sql("PRAGMA foreign_key_check"))
            assert not broken, f"links broken after upgrading from {start}: {broken}"
    finally:
        engine.dispose()


def test_sizes_left_at_the_old_defaults_follow_the_new_ones(tmp_path: Path) -> None:
    """0029: saving a profile stored every size; one that's just the old default is cleared
    (the new default applies), one someone set is kept."""
    import json

    url = f"sqlite+aiosqlite:///{(tmp_path / 'sizes.db').as_posix()}"
    migrations.upgrade(url, "0028_watchlist_count")
    engine = create_engine(url.replace("+aiosqlite", ""))
    sizes = {
        "WEBDL-1080p": {"min": 4.0, "preferred": None, "max": 137.0},  # the old default
        "Bluray-1080p": {"min": 4, "preferred": None, "max": 155},  # the old default
        "WEBRip-1080p": {"min": 4.0, "preferred": 30.0, "max": 137.0},  # an ideal set
        "HDTV-1080p": {"min": 2.0, "preferred": None, "max": 60.0},  # set
    }
    try:
        with engine.begin() as conn:
            pid = _insert(conn, "quality_profile", name="1080p", sizes=json.dumps(sizes))
            other = _insert(conn, "quality_profile", name="Any", sizes="{}")
        engine.dispose()
        migrations.upgrade(url)
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, sizes FROM quality_profile").all())
        assert json.loads(got[pid]) == {k: sizes[k] for k in ("WEBRip-1080p", "HDTV-1080p")}
        assert json.loads(got[other]) == {}
    finally:
        engine.dispose()


def test_targets_on_the_defaults_get_found_but_not_taken(tmp_path: Path) -> None:
    """0030: a notification target still on the default events gets the new one (on by
    default); one someone trimmed doesn't; going back takes it off again."""
    import json

    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'notify.db').as_posix()}"
    migrations.upgrade(url, "0029_sizes_follow_defaults")
    engine = create_engine(url.replace("+aiosqlite", ""))
    defaults = ["import.completed", "file.upgraded", "download.failed", "import.failed",
                "storage.offline", "storage.low_space"]  # fmt: skip
    try:
        with engine.begin() as conn:
            on = _insert(conn, "notification_target", kind="webhook", name="All",
                         events=json.dumps(defaults), settings="{}")  # fmt: skip
            trimmed = _insert(conn, "notification_target", kind="webhook", name="Few",
                              events=json.dumps(["import.completed"]), settings="{}")  # fmt: skip
        engine.dispose()
        migrations.upgrade(url, "0030_title_sizes_and_refusals")
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, events FROM notification_target").all())
        assert json.loads(got[on]) == [*defaults, "search.refused"]
        assert json.loads(got[trimmed]) == ["import.completed"]
        engine.dispose()
        command.downgrade(migrations.alembic_config(url), "0029_sizes_follow_defaults")
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, events FROM notification_target").all())
        assert json.loads(got[on]) == defaults
    finally:
        engine.dispose()


def test_targets_told_of_failed_imports_are_told_of_refused_copies(tmp_path: Path) -> None:
    """0049: a notification target told when a download couldn't be imported is told too
    when one wasn't the copy asked for (import.refused); one that isn't, isn't; going back
    takes it off again."""
    import json

    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'refused.db').as_posix()}"
    migrations.upgrade(url, "0048_cutoff_on_top")
    engine = create_engine(url.replace("+aiosqlite", ""))
    try:
        with engine.begin() as conn:
            told = _insert(conn, "notification_target", kind="webhook", name="All",
                           events=json.dumps(["import.completed", "import.failed"]),
                           settings="{}")  # fmt: skip
            not_told = _insert(conn, "notification_target", kind="webhook", name="Few",
                               events=json.dumps(["import.completed"]), settings="{}")  # fmt: skip
        engine.dispose()
        migrations.upgrade(url)
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, events FROM notification_target").all())
        assert json.loads(got[told]) == ["import.completed", "import.failed", "import.refused"]
        assert json.loads(got[not_told]) == ["import.completed"]
        engine.dispose()
        command.downgrade(migrations.alembic_config(url), "0048_cutoff_on_top")
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, events FROM notification_target").all())
        assert json.loads(got[told]) == ["import.completed", "import.failed"]
    finally:
        engine.dispose()


def test_each_type_gets_its_own_profiles(tmp_path: Path) -> None:
    """0031: Movies and TV shared one list. TV gets a copy of each (same name) and its shows
    and defaults move to them; a per-type size multiplier is built into the sizes (what
    anyone gets doesn't change); going back joins them again."""
    import json

    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'perkind.db').as_posix()}"
    migrations.upgrade(url, "0030_title_sizes_and_refusals")
    engine = create_engine(url.replace("+aiosqlite", ""))
    ladder = [{"name": "WEB 1080p", "qualities": ["WEBDL-1080p", "WEBRip-1080p"]}]
    sizes = {"WEBDL-1080p": {"min": 10.0, "preferred": 30.0, "max": 60.0}}
    try:
        with engine.begin() as conn:
            hd = _insert(conn, "quality_profile", name="1080p", media="video",
                         ladder=json.dumps(ladder), sizes=json.dumps(sizes),
                         format_scores="{}", languages="[]")  # fmt: skip
            lossless = _insert(conn, "quality_profile", name="Lossless", media="music",
                               ladder=json.dumps([{"name": "FLAC", "qualities": ["FLAC"]}]),
                               sizes="{}", format_scores="{}", languages="[]")  # fmt: skip
            show = _insert(conn, "title", kind="series", name="Severance", profile_id=hd)
            film = _insert(conn, "title", kind="movie", name="Dune", profile_id=hd)
            rules = {"movie": {"size_allowance": 0.8}, "series": {"default_profile_id": hd}}
            watch = {"series_profile_id": hd, "movie_profile_id": hd}
            insert = text("INSERT INTO app_config (id, data, updated_at, version) "
                          "VALUES ('system', :d, '2026-01-01', 1)")  # fmt: skip
            conn.execute(insert, {"d": json.dumps({"rules": rules, "watchlist": watch})})
        engine.dispose()
        migrations.upgrade(url)
        with engine.connect() as conn:
            rows = {r.id: r for r in conn.exec_driver_sql(
                "SELECT id, name, kind, sizes FROM quality_profile").all()}  # fmt: skip
            tv = next(r for r in rows.values() if r.kind == "series")
            assert tv.name == "1080p" and rows[hd].kind == "movie"
            assert rows[lossless].kind == "music"
            titles = dict(conn.exec_driver_sql("SELECT id, profile_id FROM title").all())
            assert titles[show] == tv.id and titles[film] == hd
            # Movies were x 0.8: built in (stored ones and the defaults written out)
            movie_sizes = json.loads(rows[hd].sizes)
            assert movie_sizes["WEBDL-1080p"] == {"min": 8.0, "preferred": 24.0, "max": 48.0}
            assert "WEBRip-1080p" in movie_sizes
            # TV was x 1.5 (its default): its stored one takes it, the rest are TV's defaults
            assert json.loads(tv.sizes) == {
                "WEBDL-1080p": {"min": 15.0, "preferred": 45.0, "max": 90.0}
            }
            data = json.loads(conn.exec_driver_sql("SELECT data FROM app_config").scalar())
        assert data["rules"]["series"]["default_profile_id"] == tv.id
        assert data["watchlist"]["series_profile_id"] == tv.id
        assert data["watchlist"]["movie_profile_id"] == hd
        assert data["rules"]["movie"]["size_allowance"] is None

        engine.dispose()
        command.downgrade(migrations.alembic_config(url), "0030_title_sizes_and_refusals")
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM quality_profile").scalar() == 2
            titles = dict(conn.exec_driver_sql("SELECT id, profile_id FROM title").all())
            assert titles[show] == hd
    finally:
        engine.dispose()


@pytest.mark.parametrize("config_row", [None, {"music": {"folder": "artist/album"}}])
def test_the_subtitles_plugins_languages_move_to_fetchbox(
    tmp_path: Path, config_row: dict[str, Any] | None
) -> None:
    """0038: the languages chosen in the Subtitles plugin become Fetchbox's (Settings >
    Library), and leave the plugin's settings; downgrading puts them back."""
    import json

    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'subs.db').as_posix()}"
    migrations.upgrade(url, "0037_album_songs")
    engine = create_engine(url.replace("+aiosqlite", ""))
    plugin = {"subtitles": {"api_key": "sealed", "languages": ["fr", "en", "xx"]}}
    try:
        with engine.begin() as conn:
            _insert(conn, "plugin", id="subtitles", settings=json.dumps(plugin), approved=1,
                    enabled=1)  # fmt: skip
            _insert(conn, "plugin", id="comics", settings=json.dumps({"comics": {"k": 1}}),
                    approved=1, enabled=1)  # fmt: skip
            if config_row is not None:
                _insert(conn, "app_config", id="system", data=json.dumps(config_row), version=3)
        engine.dispose()
        migrations.upgrade(url)
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, settings FROM plugin").all())
            cfg = conn.exec_driver_sql("SELECT data, version FROM app_config").one()
        assert json.loads(got["subtitles"]) == {"subtitles": {"api_key": "sealed"}}
        assert json.loads(got["comics"]) == {"comics": {"k": 1}}  # others untouched
        data = json.loads(cfg[0])
        assert data["subtitles"] == {"keep": True, "languages": ["fr", "en"]}  # unknown dropped
        assert data.get("music") == (config_row or {}).get("music")
        assert cfg[1] == (4 if config_row else 1)
        engine.dispose()
        command.downgrade(migrations.alembic_config(url), "0037_album_songs")
        with engine.connect() as conn:
            back = conn.exec_driver_sql("SELECT settings FROM plugin WHERE id='subtitles'").one()
        assert json.loads(back[0])["subtitles"]["languages"] == ["fr", "en"]
    finally:
        engine.dispose()


def test_fetchboxs_own_languages_are_kept(tmp_path: Path) -> None:
    """0038: languages Fetchbox has already aren't overwritten by the plugin's."""
    import json

    url = f"sqlite+aiosqlite:///{(tmp_path / 'own.db').as_posix()}"
    migrations.upgrade(url, "0037_album_songs")
    engine = create_engine(url.replace("+aiosqlite", ""))
    try:
        with engine.begin() as conn:
            _insert(conn, "plugin", id="subtitles",
                    settings=json.dumps({"subtitles": {"languages": ["fr"]}}))  # fmt: skip
            own = {"subtitles": {"keep": False, "languages": ["de"]}}
            _insert(conn, "app_config", id="system", version=1, data=json.dumps(own))
        engine.dispose()
        migrations.upgrade(url)
        with engine.connect() as conn:
            cfg = conn.exec_driver_sql("SELECT data FROM app_config").one()
            plug = conn.exec_driver_sql("SELECT settings FROM plugin").one()
        assert json.loads(cfg[0])["subtitles"] == {"keep": False, "languages": ["de"]}
        assert json.loads(plug[0]) == {"subtitles": {}}
    finally:
        engine.dispose()


def test_any_names_480p_and_takes_2160p(tmp_path: Path) -> None:
    """0047: the built-in Any (video) calls its SD row 480p and takes 2160p above 1080p,
    still stopping at what it stopped at; music's and other lists are left alone; and back."""
    import json

    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'any.db').as_posix()}"
    migrations.upgrade(url, "0046_user_version_profiles")
    engine = create_engine(url.replace("+aiosqlite", ""))
    old = [{"name": "Unknown", "qualities": ["Unknown"]},
           {"name": "SD", "qualities": ["SDTV", "DVD"]},
           {"name": "1080p", "qualities": ["WEBDL-1080p"]}]  # fmt: skip
    rows = (("a", "Any", "video"), ("b", "Any", "music"), ("c", "1080p", "video"))
    with engine.begin() as c:
        for pid, name, media in rows:
            _insert(c, "quality_profile", id=pid, name=name, media=media,
                    kind="music" if media == "music" else "movie", ladder=json.dumps(old),
                    cutoff="SD", format_scores="{}", languages="[]", sizes="{}")  # fmt: skip
    migrations.upgrade(url, "0047_any_480p_2160p")
    with engine.begin() as c:
        got = {i: (json.loads(ld), cut) for i, ld, cut in
               c.execute(text("SELECT id, ladder, cutoff FROM quality_profile"))}  # fmt: skip
    ladder, cutoff = got["a"]
    assert [t["name"] for t in ladder] == ["Unknown", "480p", "1080p", "2160p"]
    assert "Bluray-2160p" in ladder[-1]["qualities"] and cutoff == "480p"
    assert got["b"][0] == old and got["c"][0] == old  # (not the built-in video Any)
    command.downgrade(migrations.alembic_config(url), "0046_user_version_profiles")
    with engine.begin() as c:
        q = text("SELECT ladder, cutoff FROM quality_profile WHERE id = 'a'")
        ld, cut = c.execute(q).one()
    assert json.loads(ld) == old and cut == "SD"


def test_each_lists_cutoff_moves_to_the_top(tmp_path: Path) -> None:
    """0048: a list stops at its top kind, so its cutoff moves to the top, the others in
    their order; one already on top, one with no such tier and one that isn't a list are
    left alone; files already done upgrading stay so. Going back restores each list,
    except one changed since."""
    import json

    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'top.db').as_posix()}"
    migrations.upgrade(url, "0047_any_480p_2160p")
    engine = create_engine(url.replace("+aiosqlite", ""))
    t = lambda n: {"name": n, "qualities": [n]}  # noqa: E731
    p1080 = [t("HDTV-1080p"), {"name": "WEB 1080p", "qualities": ["WEBRip-1080p", "WEBDL-1080p"]},
             t("Bluray-1080p")]  # fmt: skip
    rows = {
        "a": (p1080, "WEB 1080p"),  # the built-in 1080p as it was
        "b": ([t("HDTV-720p"), t("Bluray-720p")], "Bluray-720p"),  # already on top
        "c": ([t("SDTV"), t("DVD")], "Gone"),  # no such tier
        "d": ([t("FLAC-24bit"), t("FLAC")], "FLAC"),  # a music one: the same
        "e": (p1080, "HDTV-1080p"),  # changed after: kept as it is then
    }
    with engine.begin() as c:
        for pid, (ladder, cutoff) in rows.items():
            _insert(c, "quality_profile", id=pid, name=pid, media="video", kind="movie",
                    ladder=json.dumps(ladder), cutoff=cutoff, format_scores="{}",
                    languages="[]", sizes="{}")  # fmt: skip
        _insert(
            c,
            "quality_profile",
            id="f",
            name="f",
            media="video",
            kind="movie",
            ladder="not json",
            cutoff="x",
            format_scores="{}",
            languages="[]",
            sizes="{}",
        )
        title = _insert(c, "title", kind="movie", name="Dune", profile_id="a")
        _insert(
            c,
            "wanted_item",
            id="w",
            title_id=title,
            state="acquired",
            monitored=1,
            cutoff_met=1,
            lock="acquired",
        )
    migrations.upgrade(url)
    names = lambda ld: [x["name"] for x in json.loads(ld)]  # noqa: E731
    with engine.begin() as c:
        got = dict(c.execute(text("SELECT id, ladder FROM quality_profile")).all())
        assert names(got["a"]) == ["HDTV-1080p", "Bluray-1080p", "WEB 1080p"]
        assert names(got["b"]) == ["HDTV-720p", "Bluray-720p"]
        assert names(got["c"]) == ["SDTV", "DVD"]
        assert names(got["d"]) == ["FLAC-24bit", "FLAC"]
        assert names(got["e"]) == ["WEB 1080p", "Bluray-1080p", "HDTV-1080p"]
        assert got["f"] == "not json"
        assert c.execute(text("SELECT cutoff_met FROM wanted_item WHERE id = 'w'")).scalar() == 1
        c.execute(text("UPDATE quality_profile SET ladder = :l WHERE id = 'e'"),
                  {"l": json.dumps(p1080[::-1])})  # fmt: skip
    command.downgrade(migrations.alembic_config(url), "0047_any_480p_2160p")
    with engine.begin() as c:
        got = dict(c.execute(text("SELECT id, ladder FROM quality_profile")).all())
        assert json.loads(got["a"]) == p1080
        assert json.loads(got["e"]) == p1080[::-1]  # (changed since: as it is)
        left = c.execute(text("SELECT count(*) FROM app_config WHERE id = 'order_0048'"))
        assert left.scalar() == 0


def test_episodes_get_a_running_time(tmp_path: Path) -> None:
    """0050: episodes get a running time column (empty until shows are refreshed); going
    back drops it."""
    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'runtime.db').as_posix()}"
    migrations.upgrade(url)
    engine = create_engine(url.replace("+aiosqlite", ""))
    try:
        cols = {c["name"] for c in sa_inspect(engine).get_columns("episode")}
        assert "runtime" in cols
        engine.dispose()
        command.downgrade(migrations.alembic_config(url), "0049_refused_copy_notice")
        cols = {c["name"] for c in sa_inspect(engine).get_columns("episode")}
        assert "runtime" not in cols
    finally:
        engine.dispose()


def test_reused_downloads_that_finished_seeding_before_they_began_are_stopped_again(
    tmp_path: Path,
) -> None:
    """0051: a download reused for the same torrent grabbed again kept its old "finished
    seeding" time (so it was never stopped): cleared. One that really finished seeding, or
    is gone, is left as it is. Each download gets a place for what it is on disk; going
    back drops it."""
    from alembic import command

    url = f"sqlite+aiosqlite:///{(tmp_path / 'reseed.db').as_posix()}"
    migrations.upgrade(url, "0050_episode_runtime")
    engine = create_engine(url.replace("+aiosqlite", ""))
    try:
        with engine.begin() as conn:
            client = _insert(conn, "download_client", id="c1", kind="builtin", name="Built-in")
            grab = _insert(conn, "grab", id="g1", release="{}", release_title="X",
                           reason="manual", actor="t")  # fmt: skip

            def download(i: str, status: str, created: str, seeded: str | None) -> str:
                return _insert(conn, "download", id=i, grab_id=grab, client_id=client,
                               client_ref=i * 40, name=i, media_kind="series", status=status,
                               created_at=created, seeded_at=seeded)  # fmt: skip

            stale = download("a", "completed", "2026-12-25 09:49:10", "2026-12-25 09:14:22")
            done = download("b", "completed", "2026-12-25 09:48:03", "2026-12-25 10:39:41")
            gone = download("c", "removed", "2026-12-25 09:41:25", "2026-12-25 09:07:15")
        engine.dispose()
        migrations.upgrade(url)
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, seeded_at FROM download").all())
        assert got[stale] is None
        assert got[done] is not None and got[gone] is not None
        assert "content" in {c["name"] for c in sa_inspect(engine).get_columns("download")}
        engine.dispose()
        command.downgrade(migrations.alembic_config(url), "0050_episode_runtime")
        assert "content" not in {c["name"] for c in sa_inspect(engine).get_columns("download")}
    finally:
        engine.dispose()


def test_dubs_at_the_top_of_their_list_are_looked_for_again(tmp_path: Path) -> None:
    """0056: a file marked at the top of its list that's a dub isn't any more (the original
    audio of the same quality replaces it when upgrades are looked for); others stay."""
    import json

    url = f"sqlite+aiosqlite:///{(tmp_path / 'dubs.db').as_posix()}"
    migrations.upgrade(url, "0055_key_used_by")
    engine = create_engine(url.replace("+aiosqlite", ""))
    try:
        with engine.begin() as conn:
            profile = _insert(conn, "quality_profile", name="Any", kind="movie")
            node = _insert(conn, "storage_node", kind="local", name="This computer")
            meta = json.dumps({"original_language": "ja"})
            broly = _insert(conn, "title", id="t-broly", kind="movie", name="Broly",
                            profile_id=profile, metadata=meta)  # fmt: skip
            ids = {}
            for key, name in (("dub", "Dragon.Ball.Super.Broly.2018.DUBBED.1080p.BluRay-A"),
                              ("orig", "Dragon.Ball.Super.Broly.2018.1080p.BluRay-C")):  # fmt: skip
                w = _insert(conn, "wanted_item", id=f"w-{key}", title_id=broly, cutoff_met=True,
                            state="acquired")  # fmt: skip
                f = _insert(conn, "media_file", id=f"f-{key}", storage_node_id=node,
                            relative_path=f"{key}.mkv", original_name=name)  # fmt: skip
                _insert(conn, "media_file_item", media_file_id=f, wanted_item_id=w)
                ids[key] = w
        engine.dispose()
        migrations.upgrade(url, "0056_dubs_looked_for")
        with engine.connect() as conn:
            got = dict(conn.exec_driver_sql("SELECT id, cutoff_met FROM wanted_item").all())
        assert got == {ids["dub"]: 0, ids["orig"]: 1}
    finally:
        engine.dispose()
