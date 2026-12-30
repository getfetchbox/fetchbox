from __future__ import annotations

import asyncio
import os
import platform
import socket
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text

import fetchbox
from fetchbox import migrations
from fetchbox.core import secrets
from fetchbox.core.health import HealthReport
from fetchbox.core.providers import HealthStatus
from fetchbox.core.state import AppState
from fetchbox.modules.system.schemas import HostInfo, StatusInfo, VersionInfo


def libtorrent_version() -> str | None:
    try:
        import libtorrent
    except ImportError:
        return None
    return str(libtorrent.__version__)


def version_info() -> VersionInfo:
    return VersionInfo(
        version=fetchbox.__version__,
        python=sys.version.split()[0],
        platform=f"{platform.system()} {platform.machine()}",
        libtorrent=libtorrent_version(),
    )


def host_info(data_dir: Path, downloads_root: Path) -> HostInfo:
    system = platform.system()
    distro = os.environ.get("WSL_DISTRO_NAME") if system == "Linux" else None
    if system == "Linux" and distro is None and "microsoft" in platform.release().lower():
        distro = "WSL"
    from fetchbox.modules.system.osinfo import cpus, memory, os_info

    info = os_info()
    total, available = memory()
    return HostInfo(
        name=socket.gethostname(),
        os={"Darwin": "macOS"}.get(system, system),
        wsl_distro=distro,
        data_dir=str(data_dir.resolve()),
        downloads_root=str(downloads_root.expanduser().resolve()),
        os_label=info.label,
        arch=info.arch,
        kernel=info.kernel,
        install=info.install,
        cpus=cpus(),
        memory_total=total,
        memory_available=available,
    )


async def status_info(state: AppState, downloads_root: Path | None = None) -> StatusInfo:
    now = datetime.now(UTC)
    return StatusInfo(
        version=fetchbox.__version__,
        started_at=state.started_at,
        uptime_seconds=(now - state.started_at).total_seconds(),
        database=state.db.engine.dialect.name,
        schema_revision=await migrations.current_revision(state.db.engine),
        schema_head=migrations.head_revision(),
        event_subscribers=state.bus.subscriber_count,
        host=host_info(state.data_dir, downloads_root) if downloads_root else None,
    )


async def health_report(state: AppState) -> HealthReport:
    report, changed = await state.health.run()
    if changed:
        await state.bus.emit("system.health_changed", status=report.status)
    return report


def register_core_checks(state: AppState) -> None:
    async def database() -> HealthStatus:
        async with state.db.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        current = await migrations.current_revision(state.db.engine)
        head = migrations.head_revision()
        if current != head:
            return HealthStatus(status="error", message=f"schema at {current}, expected {head}")
        return HealthStatus(status="ok", message=state.db.engine.dialect.name)

    async def torrent_engine() -> HealthStatus:
        v = libtorrent_version()
        if v is None:
            return HealthStatus(status="error", message="libtorrent bindings not importable")
        return HealthStatus(status="ok", message=f"libtorrent {v}")

    async def secrets_key() -> HealthStatus:
        # a file in the data folder, or the system keyring (the Windows desktop app; there
        # the file is moved in): either is the key, present
        path = state.data_dir / "secrets.key"
        if path.exists():
            return HealthStatus(status="ok", message="present (keep it in your backups)")
        if (
            secrets.keyring_wanted()
            and (await asyncio.to_thread(secrets.key_file_bytes, state.data_dir)) is not None
        ):
            where = secrets.keyring_place()
            return HealthStatus(status="ok", message=f"kept in {where} (keep it in your backups)")
        return HealthStatus(status="error", message="secrets.key missing; secrets unreadable")

    state.health.register("database", database, fix_url="/settings/system#health")
    state.health.register("secrets_key", secrets_key, fix_url="/settings/backup#backups")
    state.health.register("torrent_engine", torrent_engine, fix_url="/settings/downloads")
