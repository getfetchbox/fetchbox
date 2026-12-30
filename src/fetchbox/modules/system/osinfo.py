"""The computer Fetchbox runs on, in words people know: "Ubuntu 24.04.1 LTS", "macOS 15.2",
"Windows 11 24H2", its kind of processor, how Fetchbox was installed, its processor count
and memory. Read once (the memory figures each time: they change)."""

from __future__ import annotations

import functools
import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path

WIN11_BUILD = 22000  # Windows 11 still says "10" as its release: told apart by its build


@dataclass(frozen=True)
class OsInfo:
    label: str  # "Ubuntu 24.04.1 LTS", "macOS 15.2", "Windows 11 24H2"
    arch: str  # "x86-64", "ARM64", "Apple silicon"
    kernel: str | None  # Linux's (and in Docker the host's: a container shares it)
    install: str  # "desktop" | "docker" | "package" | "source"


def in_container() -> bool:
    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def _os_release(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def linux_label(text: str) -> str:
    """/etc/os-release's name for it, else Linux."""
    r = _os_release(text)
    named = " ".join(x for x in (r.get("NAME"), r.get("VERSION_ID")) if x)
    return r.get("PRETTY_NAME") or named or "Linux"


def windows_label(version: str, display: str | None) -> str:
    """ "10.0.22631" (+ "23H2") -> "Windows 11 23H2"."""
    try:
        build = int(version.split(".")[2])
    except (IndexError, ValueError):
        build = 0
    name = "Windows 11" if build >= WIN11_BUILD else "Windows 10" if build else "Windows"
    return f"{name} {display}" if display else name


def _windows_display_version() -> str | None:
    try:
        import winreg  # type: ignore[import-not-found,unused-ignore]

        where = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, where)  # type: ignore[attr-defined,unused-ignore]
        value, _ = winreg.QueryValueEx(key, "DisplayVersion")  # type: ignore[attr-defined,unused-ignore]
        return str(value) or None
    except Exception:  # (older Windows: no DisplayVersion)
        return None


def arch_label(machine: str, system: str) -> str:
    m = machine.lower()
    if m in ("arm64", "aarch64"):
        return "Apple silicon" if system == "Darwin" else "ARM64"
    if m in ("x86_64", "amd64"):
        return "x86-64"
    return machine or "unknown"


def install_kind() -> str:
    if getattr(sys, "frozen", False):
        return "desktop"
    if in_container():
        return "docker"
    import fetchbox

    checkout = Path(fetchbox.__file__).resolve().parents[2] / ".git"
    return "source" if checkout.exists() else "package"


@functools.cache
def os_info() -> OsInfo:
    system = platform.system()
    kernel: str | None = None
    if system == "Darwin":
        label = f"macOS {platform.mac_ver()[0]}".strip()
        kernel = platform.release() or None
    elif system == "Windows":
        label = windows_label(platform.version(), _windows_display_version())
    elif system == "Linux":
        try:
            label = linux_label(Path("/etc/os-release").read_text(encoding="utf-8"))
        except OSError:
            label = "Linux"
        kernel = platform.release() or None
    else:
        label = f"{system} {platform.release()}".strip() or "unknown"
    return OsInfo(label=label, arch=arch_label(platform.machine(), system), kernel=kernel,
                  install=install_kind())  # fmt: skip


def memory() -> tuple[int | None, int | None]:
    """Total and available memory, bytes."""
    try:
        import psutil

        m = psutil.virtual_memory()
        return int(m.total), int(m.available)
    except Exception:
        return None, None


def cpus() -> int | None:
    return os.cpu_count()
