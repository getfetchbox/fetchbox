"""Local filesystem (including OS-mounted NAS shares).

Every placement is two-phase: the new file is written (or linked) as
``<dst>.fetchbox-partial``, its size checked (and, for copies, a quick hash of the first
and last 4 MiB), then atomically renamed over ``dst``. A crash leaves only a partial file,
which ``cleanup_partials`` removes at startup. Blocking calls run in a worker thread.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import os
import shutil
import time
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from pydantic import BaseModel

from fetchbox.core.providers import TestResult, registry
from fetchbox.providers.storage import (
    PARTIAL_SUFFIX,
    AccessReport,
    DiskUsage,
    FileStat,
    StorageBackend,
    StorageError,
)

QUICK_HASH_SPAN = 4 * 1024 * 1024
COPY_CHUNK = 1024 * 1024
T = TypeVar("T")


class LocalSettings(BaseModel):
    pass


def quick_hash(path: str | Path) -> str:
    """sha256 of size + first and last 4 MiB: cheap identity for large media files."""
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with p.open("rb") as f:
        h.update(f.read(QUICK_HASH_SPAN))
        if size > QUICK_HASH_SPAN:
            f.seek(max(size - QUICK_HASH_SPAN, QUICK_HASH_SPAN))
            h.update(f.read(QUICK_HASH_SPAN))
    return h.hexdigest()


def _err(exc: OSError, what: str) -> StorageError:
    kind = {
        errno.ENOENT: "not_found",
        errno.EEXIST: "exists",
        errno.EACCES: "permission",
        errno.EPERM: "permission",
        errno.ENOSPC: "no_space",
        errno.EXDEV: "cross_device",
    }.get(exc.errno or 0, "io")
    return StorageError(kind, f"{what}: {exc.strerror or exc}")


def _partial(dst: Path) -> Path:
    return dst.with_name(dst.name + PARTIAL_SUFFIX)


def _stat(p: Path) -> FileStat:
    st = p.stat()
    return FileStat(
        path=str(p),
        is_dir=p.is_dir(),
        size=st.st_size,
        mtime=datetime.fromtimestamp(st.st_mtime, UTC),
        device=st.st_dev,
    )


def _finish(tmp: Path, dst: Path, expected_size: int) -> None:
    got = tmp.stat().st_size
    if got != expected_size:
        tmp.unlink(missing_ok=True)
        raise StorageError("verify", f"size check failed for {dst.name}: {got} != {expected_size}")
    os.replace(tmp, dst)


def _hardlink(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = _partial(dst)
    tmp.unlink(missing_ok=True)
    try:
        os.link(src, tmp)
    except OSError as exc:
        raise _err(exc, f"hardlink {src.name}") from None
    _finish(tmp, dst, src.stat().st_size)


def _copy(
    src: Path, dst: Path, verify: bool, progress: Callable[[float], None] | None = None
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = _partial(dst)
    try:
        with src.open("rb") as fi, tmp.open("wb") as fo:
            if progress is None:
                shutil.copyfileobj(fi, fo, COPY_CHUNK)
            else:  # how far it is, told as it goes (a big file to another drive)
                total, done = max(os.fstat(fi.fileno()).st_size, 1), 0
                while chunk := fi.read(COPY_CHUNK):
                    fo.write(chunk)
                    done += len(chunk)
                    progress(min(done / total, 1.0))
            fo.flush()
            os.fsync(fo.fileno())
        shutil.copystat(src, tmp)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise _err(exc, f"copy {src.name}") from None
    if verify and quick_hash(src) != quick_hash(tmp):
        tmp.unlink(missing_ok=True)
        raise StorageError("verify", f"copy of {src.name} does not match the original")
    _finish(tmp, dst, src.stat().st_size)


def _move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if src.stat().st_dev == (dst.parent.stat().st_dev):
            os.replace(src, dst)  # same filesystem: an atomic rename
            return
    except OSError as exc:
        raise _err(exc, f"move {src.name}") from None
    _copy(src, dst, verify=True)
    src.unlink()


def _symlink(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = _partial(dst)
    tmp.unlink(missing_ok=True)
    try:
        os.symlink(src, tmp)
    except OSError as exc:
        raise _err(exc, f"symlink {src.name}") from None
    os.replace(tmp, dst)


def _delete(p: Path, recycle_dir: str | None) -> str | None:
    if not p.exists() and not p.is_symlink():
        return None
    if recycle_dir is None:
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
        return None
    bin_ = Path(recycle_dir) / datetime.now(UTC).strftime("%Y-%m-%d")
    bin_.mkdir(parents=True, exist_ok=True)
    target = bin_ / p.name
    if target.exists():
        target = bin_ / f"{p.stem}.{uuid.uuid4().hex[:8]}{p.suffix}"
    if p.is_file():
        _move(p, target)
    else:
        shutil.move(str(p), str(target))
    return str(target)


# The files a folder check writes and deletes again, always by these names: one a delete
# couldn't remove (a busy network share) is the same file next time, not one more
PROBE = ".fetchbox-probe"
PROBE_LINK = ".fetchbox-probe.link"
PROBE_SOURCE = ".fetchbox-probe-source"
WRITE_TEST = ".fetchbox-write-test"
# What earlier versions left: probes with a random part in their names, macOS's "._" copies
_OLD_PROBES = (".fetchbox-probe-", "._.fetchbox-probe", "._.fetchbox-write-test")
UNLINK_TRIES = (0.0, 0.1, 0.3, 0.6)  # seconds before each try: a share busy for a moment


def remove(p: Path) -> None:
    """Delete a file, again for a moment while the share says it's busy; gone already: fine.
    Raises the last OSError when it never goes."""
    last: OSError | None = None
    for wait in UNLINK_TRIES:
        if wait:
            time.sleep(wait)
        try:
            p.unlink(missing_ok=True)
            return
        except OSError as exc:
            last = exc
    assert last is not None
    raise last


def sweep_probes(folder: Path) -> list[str]:
    """Remove the check files left in ``folder`` (its top only: they're written nowhere
    else), this version's names and earlier ones'. Paths removed."""
    removed: list[str] = []
    try:
        names = [
            e.name for e in os.scandir(folder) if e.name.startswith((".fetchbox-", "._.fetchbox-"))
        ]
    except OSError:
        return removed
    ours = {PROBE, PROBE_LINK, PROBE_SOURCE, WRITE_TEST}
    for n in names:
        if n in ours or n.startswith(_OLD_PROBES) or n.removeprefix("._") in ours:
            with contextlib.suppress(OSError):
                remove(folder / n)
                removed.append(str(folder / n))
    return removed


def write_test(folder: Path) -> None:
    """Write a file in ``folder`` and delete it (raises OSError when either fails); and
    sweep away any a check left before."""
    probe = folder / WRITE_TEST
    probe.write_bytes(b"")
    remove(probe)
    sweep_probes(folder)


def _look(path: Path) -> AccessReport:
    """A folder checked without writing anything in it: there, a folder, its listing read (a
    share whose connection dropped fails here), and allowed to be written to. Nothing is
    created, so nothing is left for a busy share (or anyone watching the folder) to keep."""
    try:
        if not path.is_dir():
            return AccessReport(
                exists=path.exists(), error="not a directory" if path.exists() else None
            )
        with os.scandir(path) as it:
            next(it, None)
        ok = os.access(path, os.W_OK)
    except OSError as exc:
        return AccessReport(
            exists=True, is_dir=True, error=exc.strerror or str(exc), errno=exc.errno
        )
    return AccessReport(exists=True, is_dir=True, readable=True, writable=ok, deletable=ok,
                        error=None if ok else "folder is not writable")  # fmt: skip


def _check(path: Path, link_source: Path | None, write: bool = True) -> AccessReport:
    if not write:
        return _look(path)
    if not path.exists():
        return AccessReport(exists=False)
    if not path.is_dir():
        return AccessReport(exists=True, error="not a directory")
    r = AccessReport(exists=True, is_dir=True, readable=os.access(path, os.R_OK))
    probe = path / PROBE
    try:
        probe.write_bytes(b"fetchbox")
        r.writable = True
        if link_source is not None and link_source.exists():
            r.same_fs_as = link_source.stat().st_dev == path.stat().st_dev
            source_dir = link_source if link_source.is_dir() else link_source.parent
            src_probe = source_dir / PROBE_SOURCE
            linked = path / PROBE_LINK
            try:
                remove(linked)  # (one a busy share kept: os.link won't write over it)
                src_probe.write_bytes(b"fetchbox")
                os.link(src_probe, linked)
                r.hardlink_with = True
            except OSError:
                r.hardlink_with = False
            finally:
                with contextlib.suppress(OSError):
                    remove(linked)
                with contextlib.suppress(OSError):
                    remove(src_probe)
                sweep_probes(source_dir)
        remove(probe)
        r.deletable = True
    except OSError as exc:
        r.error, r.errno = exc.strerror or str(exc), exc.errno
        with contextlib.suppress(OSError):
            remove(probe)
    sweep_probes(path)
    return r


def cleanup_partials(root: str | Path) -> list[str]:
    """Remove ``*.fetchbox-partial`` left by an interrupted operation (roll back)."""
    removed: list[str] = []
    base = Path(root)
    if not base.is_dir():
        return removed
    for p in base.rglob(f"*{PARTIAL_SUFFIX}"):
        try:
            p.unlink()
            removed.append(str(p))
        except OSError:
            pass
    return removed


class LocalStorage(StorageBackend):
    kind: ClassVar[str] = "local"
    Settings: ClassVar[type[BaseModel]] = LocalSettings
    capabilities: ClassVar[frozenset[str]] = frozenset({"hardlink", "symlink", "recycle"})

    async def _run(self, fn: Callable[..., T], *args: Any) -> T:
        try:
            return await asyncio.to_thread(fn, *args)
        except StorageError:
            raise
        except OSError as exc:
            raise _err(exc, getattr(fn, "__name__", "file operation").lstrip("_")) from None

    async def test(self) -> TestResult:
        return TestResult(ok=True, message="local filesystem")

    async def stat(self, path: str) -> FileStat | None:
        p = Path(path)
        return await self._run(lambda: _stat(p) if p.exists() else None)

    async def list(self, path: str, recursive: bool = False) -> AsyncIterator[FileStat]:
        p = Path(path)
        entries = await self._run(lambda: list(p.rglob("*") if recursive else p.iterdir()))
        for e in entries:
            yield await self._run(_stat, e)

    async def usage(self, path: str) -> DiskUsage:
        u = await self._run(shutil.disk_usage, path)
        return DiskUsage(total=u.total, used=u.used, free=u.free)

    async def check_access(
        self, path: str, *, link_source: str | None = None, write: bool = True
    ) -> AccessReport:
        """``write``: a file written and deleted (else the folder only looked at: ``_look``)."""
        return await self._run(
            _check, Path(path), Path(link_source) if link_source else None, write
        )

    async def move(self, src: str, dst: str) -> None:
        await self._run(_move, Path(src), Path(dst))

    async def copy(
        self,
        src: str,
        dst: str,
        verify: bool = True,
        *,
        progress: Callable[[float], None] | None = None,
    ) -> None:
        await self._run(_copy, Path(src), Path(dst), verify, progress)

    async def hardlink(self, src: str, dst: str) -> None:
        await self._run(_hardlink, Path(src), Path(dst))

    async def symlink(self, src: str, dst: str) -> None:
        await self._run(_symlink, Path(src), Path(dst))

    async def delete(self, path: str, *, recycle_dir: str | None = None) -> str | None:
        return await self._run(_delete, Path(path), recycle_dir)


registry.register(LocalStorage)


def inside(root: str | Path, path: str | Path) -> Path:
    """``path`` resolved (``..`` and symlinks followed); raises StorageError("outside")
    unless it lies within ``root`` (spec: "Filesystem boundary"). Call before writing."""
    r = Path(root).resolve()
    p = Path(path)
    resolved = (p if p.is_absolute() else r / p).resolve()
    if resolved != r and r not in resolved.parents:
        raise StorageError("outside", f"{path} is outside {root}")
    return resolved
