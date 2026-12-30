"""The computer in words: Windows 11 told from 10 by its build (both say "10"), a Linux by
its os-release, the kind of processor; Docker and the rest as installed; the host's
details for the admin (Settings > System, the footer)."""

from __future__ import annotations

import httpx

from fetchbox.modules.system.osinfo import arch_label, linux_label, windows_label


def test_windows_11_told_from_10_by_its_build() -> None:
    assert windows_label("10.0.22631", "23H2") == "Windows 11 23H2"
    assert windows_label("10.0.26100", "24H2") == "Windows 11 24H2"
    assert windows_label("10.0.19045", "22H2") == "Windows 10 22H2"
    assert windows_label("10.0.17763", None) == "Windows 10"
    assert windows_label("", None) == "Windows"


def test_a_linux_by_its_os_release() -> None:
    ubuntu = 'NAME="Ubuntu"\nVERSION_ID="24.04"\nPRETTY_NAME="Ubuntu 24.04.1 LTS"\n'
    assert linux_label(ubuntu) == "Ubuntu 24.04.1 LTS"
    assert linux_label('NAME="Alpine Linux"\nVERSION_ID=3.20.3\n') == "Alpine Linux 3.20.3"
    assert linux_label("") == "Linux"


def test_the_kind_of_processor() -> None:
    assert arch_label("x86_64", "Linux") == "x86-64"
    assert arch_label("AMD64", "Windows") == "x86-64"
    assert arch_label("aarch64", "Linux") == "ARM64"
    assert arch_label("arm64", "Darwin") == "Apple silicon"


async def test_the_host_in_the_status(c: httpx.AsyncClient) -> None:
    host = (await c.get("/system/status")).json()["host"]
    assert host["os_label"] and host["arch"]
    assert host["install"] in ("desktop", "docker", "package", "source")
    assert host["cpus"] and host["cpus"] > 0
    assert host["memory_total"] > 0 and 0 < host["memory_available"] <= host["memory_total"]
