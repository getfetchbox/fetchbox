"""Automatic updates (Settings > System; Settings > Plugins): every hour, the plugins set
to update by themselves take the newer version in Fetchbox's latest release (as Update
does: their settings kept, on or off as they were), and Fetchbox itself is installed when
"Install updates automatically" is on, it's the desktop app (its tray installs it), and
nothing is being imported then (downloads carry on after the restart; an import isn't
cut off). Off by default, both. Uses the update check's answer (GitHub at most every 6
hours), so turning "Check for updates" off turns this off too. A new version is also
announced, once (system.update_available: notifications, "This computer" by default)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import func, select

from fetchbox.core.jobs import JobContext, JobRunner
from fetchbox.core.schedules import ScheduleDef, Scheduler

log = structlog.get_logger(__name__)
JOB = "system.auto_update"
ANNOUNCED = "announced-version"  # (in the data folder: the newest version told of)
EVERY = timedelta(hours=1)


async def importing(db: Any) -> bool:
    """Something's being imported now (not a moment to restart)."""
    from fetchbox.modules.downloads.models import Download

    async with db.sessionmaker() as s:
        n = await s.scalar(
            select(func.count()).select_from(Download).where(Download.import_status == "importing")
        )
    return bool(n)


async def announce(app: Any, info: Any) -> bool:
    """Tell of a newer version, once each (kept across restarts)."""
    from fetchbox.modules.system.router import _installable

    fb = getattr(app.state, "fb", None)
    if fb is None or not info.update_available or not info.latest:
        return False
    marker = fb.data_dir / ANNOUNCED
    try:
        if marker.read_text(encoding="utf-8").strip() == info.latest:
            return False
    except OSError:
        pass
    try:
        marker.write_text(f"{info.latest}\n", encoding="utf-8")
    except OSError as exc:  # (told each hour rather than never)
        log.warning("autoupdate.announce_unsaved", error=str(exc))
    version = str(info.latest).removeprefix("v")
    await fb.bus.emit("system.update_available", version=version, url=info.url,
                      tray=_installable(info))  # fmt: skip
    return True


async def run(app: Any, db: Any) -> dict[str, Any]:
    from fetchbox.modules.system.router import _installable
    from fetchbox.plugin.router import _update

    cfg = app.state.config.current.updates
    out: dict[str, Any] = {"plugins": [], "fetchbox": None}
    if not cfg.check:
        return {**out, "skipped": "checking for updates is off"}
    info = await app.state.updates.check(enabled=True)
    if await announce(app, info):
        out["announced"] = info.latest
    files = list(info.downloads or [])
    # plugins first (Fetchbox may restart below)
    m = getattr(app.state, "plugins", None)
    for pid, auto in sorted(cfg.plugins.items()):
        if not auto or m is None:
            continue
        found = _update(m, pid, files)
        if found is None:
            continue
        try:
            await m.install_url(found["url"])
            out["plugins"].append(f"{pid} {found['version']}")
            log.info("autoupdate.plugin", plugin=pid, version=found["version"])
        except Exception as exc:  # (said in the job's result; tried again next hour)
            out["plugins"].append(f"{pid}: {exc}")
            log.warning("autoupdate.plugin_failed", plugin=pid, error=str(exc))
    if cfg.auto_install and _installable(info):
        if getattr(app.state, "install_requested", None):
            out["fetchbox"] = f"installing {info.latest}"
        elif await importing(db):
            out["fetchbox"] = f"{info.latest} waits: an import is under way"
        else:
            app.state.install_requested = info.latest  # (the tray installs it, then restarts)
            out["fetchbox"] = f"installing {info.latest}"
            log.info("autoupdate.fetchbox", version=info.latest)
    return out


def register(jobs: JobRunner, scheduler: Scheduler, app: Any, db: Any) -> None:
    @jobs.handler(JOB, queue="maintenance", max_attempts=1)
    async def job(ctx: JobContext) -> dict[str, Any]:
        return await run(app, db)

    scheduler.define(ScheduleDef(
        "auto_update", JOB, EVERY,
        "Install updates set to install automatically (Fetchbox, plugins)",
    ))  # fmt: skip
