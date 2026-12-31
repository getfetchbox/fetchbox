"""A plugin's process shutting itself in, on Linux (and so in Docker), before the plugin's
code is imported: from then on it can't be undone, by the plugin or anything it runs.

- Files (Landlock): it reads Python and the system's libraries, reads and writes its own
  folder, and with Library files reads the library folders (Fetchbox writes for it, through
  ``ctx.files``). Nothing else, and it can run no programs.
- Network (seccomp, and Landlock where the kernel has it): no internet sockets at all; its
  requests go through ``ctx.http``, which Fetchbox makes to the plugin's declared hosts.
- Programs (seccomp): no execve; there's no permission for running programs.

Files on a Windows drive under WSL (its 9p mounts, /mnt/c): Landlock can't be relied on
there (what it allows isn't always recognised), so the files part is left off, and said;
the network and programs parts still apply.

Elsewhere (macOS, Windows, an old kernel) the process runs unconfined and Fetchbox still
checks every ``ctx`` call; ``apply`` says what it managed, shown on the plugin's card.
"""

from __future__ import annotations

import ctypes
import errno
import os
import platform
import struct
import sys
from pathlib import Path
from typing import Any

# ---- Landlock -------------------------------------------------------------------------------

SYS_LANDLOCK = (444, 445, 446)  # create_ruleset, add_rule, restrict_self (x86_64, arm64)
CREATE_RULESET_VERSION = 1
RULE_PATH_BENEATH = 1
FS_EXECUTE, FS_WRITE_FILE, FS_READ_FILE, FS_READ_DIR = 1 << 0, 1 << 1, 1 << 2, 1 << 3
FS_WRITE_ALL = sum(1 << i for i in (1, 4, 5, 6, 7, 8, 9, 10, 11, 12))  # write, make, remove
FS_REFER, FS_TRUNCATE, FS_IOCTL_DEV = 1 << 13, 1 << 14, 1 << 15
FS_FILE_ONLY = (
    FS_EXECUTE | FS_WRITE_FILE | FS_READ_FILE | FS_TRUNCATE | FS_IOCTL_DEV
)  # (a file rule)
NET_BIND_TCP, NET_CONNECT_TCP = 1 << 0, 1 << 1
O_PATH = getattr(os, "O_PATH", 0o10000000)

# ---- seccomp --------------------------------------------------------------------------------

PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 38, 22, 2
RET_ALLOW, RET_ERRNO, RET_KILL = 0x7FFF0000, 0x00050000, 0x80000000
LD_ABS, JEQ, JGE, RET = 0x20, 0x15, 0x35, 0x06
AF_UNIX = 1
ARCHES = {
    # machine: (audit arch, socket, execve, execveat, io_uring_setup)
    "x86_64": (0xC000003E, 41, 59, 322, 425),
    "aarch64": (0xC00000B7, 198, 221, 281, 425),
    "arm64": (0xC00000B7, 198, 221, 281, 425),
}


def _libc() -> Any:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    libc.prctl.restype = ctypes.c_int
    return libc


def _read_paths(extra: list[str]) -> list[str]:
    found = {"/usr", "/lib", "/lib64", "/lib32", "/etc", "/proc", "/opt", "/bin", "/sbin",
             "/dev/urandom", "/dev/random", sys.prefix, sys.base_prefix, sys.exec_prefix,
             os.path.dirname(os.path.realpath(sys.executable))}  # fmt: skip
    found.update(p for p in sys.path if p)
    found.update(extra)
    out = set()
    for p in found:
        for q in (p, os.path.realpath(p)):
            if os.path.exists(q):
                out.add(q)
    return sorted(out)


UNSTEADY = frozenset({"9p", "v9fs", "drvfs"})  # (WSL's Windows drives)


def _mounts() -> list[tuple[str, str]]:
    """(mount point, filesystem type), longest point first."""
    out = []
    try:
        with open("/proc/self/mounts", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    point = parts[1].replace("\\040", " ").replace("\\011", "\t")
                    out.append((point, parts[2]))
    except OSError:
        return []
    return sorted(out, key=lambda m: len(m[0]), reverse=True)


def unsteady(paths: list[str], mounts: list[tuple[str, str]] | None = None) -> str | None:
    """The first of ``paths`` on a filesystem Landlock can't be relied on (a Windows drive
    under WSL), or None."""
    mounts = _mounts() if mounts is None else mounts
    for p in paths:
        real = os.path.realpath(p)
        for point, kind in mounts:
            if real == point or real.startswith(point.rstrip("/") + "/"):
                if kind in UNSTEADY:
                    return p
                break
    return None


def landlock(read: list[str], write: list[str]) -> tuple[bool, str]:
    """Allow reading `read` and reading and writing `write`; nothing else on disk."""
    libc = _libc()
    create, add, restrict = SYS_LANDLOCK
    abi = libc.syscall(create, None, 0, CREATE_RULESET_VERSION)
    if abi < 1:
        return False, "the kernel has no Landlock"
    handled = FS_EXECUTE | FS_WRITE_FILE | FS_READ_FILE | FS_READ_DIR | FS_WRITE_ALL
    if abi >= 2:
        handled |= FS_REFER
    if abi >= 3:
        handled |= FS_TRUNCATE
    if abi >= 5:
        handled |= FS_IOCTL_DEV
    if abi >= 4:
        attr = struct.pack("=QQ", handled, NET_BIND_TCP | NET_CONNECT_TCP)
    else:
        attr = struct.pack("=Q", handled)
    buf = ctypes.create_string_buffer(attr, len(attr))
    fd = libc.syscall(create, buf, len(attr), 0)
    if fd < 0:
        return False, f"Landlock: {os.strerror(ctypes.get_errno())}"
    try:
        reading = FS_READ_FILE | FS_READ_DIR
        writing = (
            reading
            | FS_WRITE_ALL
            | (FS_REFER if abi >= 2 else 0)
            | (FS_TRUNCATE if abi >= 3 else 0)
        )
        for paths, allowed in ((read, reading), (write, writing)):
            for p in paths:
                try:
                    pfd = os.open(p, O_PATH | os.O_CLOEXEC)
                except OSError:
                    continue
                try:
                    is_dir = os.path.isdir(p)
                    rule = allowed if is_dir else allowed & FS_FILE_ONLY
                    rule &= handled
                    beneath = ctypes.create_string_buffer(struct.pack("=Qi", rule, pfd), 12)
                    if libc.syscall(add, fd, RULE_PATH_BENEATH, beneath, 0) != 0:
                        return False, f"Landlock rule for {p}: {os.strerror(ctypes.get_errno())}"
                finally:
                    os.close(pfd)
        if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            return False, "no_new_privs refused"
        if libc.syscall(restrict, fd, 0) != 0:
            return False, f"Landlock: {os.strerror(ctypes.get_errno())}"
    finally:
        os.close(fd)
    return True, f"Landlock ABI {abi}" + (" (with network)" if abi >= 4 else "")


def _ins(code: int, k: int, jt: int = 0, jf: int = 0) -> bytes:
    return struct.pack("=HBBI", code, jt, jf, k)


def seccomp() -> tuple[bool, str]:
    """No internet sockets, no running programs, no io_uring (which could do either)."""
    arch = ARCHES.get(platform.machine().lower())
    if arch is None:
        return False, f"no seccomp filter for {platform.machine()}"
    audit, nr_socket, nr_execve, nr_execveat, nr_uring = arch
    deny = RET_ERRNO | errno.EACCES
    prog = b"".join([
        _ins(LD_ABS, 4),                     # 0: arch
        _ins(JEQ, audit, 1, 0),              # 1
        _ins(RET, RET_KILL),                 # 2: another arch's calls: stop
        _ins(LD_ABS, 0),                     # 3: nr
        _ins(JGE, 0x40000000, 0, 1),         # 4: x32 calls
        _ins(RET, deny),                     # 5
        _ins(JEQ, nr_execve, 5, 0),          # 6 -> 12
        _ins(JEQ, nr_execveat, 4, 0),        # 7 -> 12
        _ins(JEQ, nr_uring, 3, 0),           # 8 -> 12
        _ins(JEQ, nr_socket, 0, 3),          # 9 -> 10, else 13
        _ins(LD_ABS, 16),                    # 10: socket's family (low half)
        _ins(JEQ, AF_UNIX, 1, 0),            # 11 -> 13 allow, else 12
        _ins(RET, deny),                     # 12
        _ins(RET, RET_ALLOW),                # 13
    ])  # fmt: skip
    count = len(prog) // 8
    filt = ctypes.create_string_buffer(prog, len(prog))
    fprog = struct.pack("=HxxxxxxQ" if struct.calcsize("P") == 8 else "=HxxI", count,
                        ctypes.addressof(filt))  # fmt: skip
    fbuf = ctypes.create_string_buffer(fprog, len(fprog))
    libc = _libc()
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        return False, "no_new_privs refused"
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, fbuf, 0, 0) != 0:
        return False, f"seccomp: {os.strerror(ctypes.get_errno())}"
    return True, "seccomp"


def apply(p: dict[str, Any]) -> dict[str, Any]:
    """Confine this process for the plugin described by the hello `p`; what was managed."""
    if sys.platform != "linux":
        return {"confined": False, "why": f"no confinement on {sys.platform}"}
    data = Path(p["data_dir"])
    tmp = data / ".tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = str(tmp)
    import tempfile

    tempfile.tempdir = str(tmp)
    read = _read_paths([str(x) for x in p.get("path") or []])
    if "library_files" in (p.get("permissions") or []):
        read += [str(r) for r in p.get("library_roots") or [] if os.path.exists(r)]
    write = [str(data), "/dev/null"]
    done: list[str] = []
    on_windows = unsteady(read + write)
    if on_windows is not None:
        ok_fs, said_fs = (
            False,
            f"files: {on_windows} is on a Windows drive (WSL), where Landlock can't be relied on",
        )
    else:
        ok_fs, said_fs = landlock(read, write)
    ok_sc, said_sc = seccomp()
    for ok, said in ((ok_fs, said_fs), (ok_sc, said_sc)):
        if ok:
            done.append(said)
    why = "; ".join(s for ok, s in ((ok_fs, said_fs), (ok_sc, said_sc)) if not ok)
    return {"confined": ok_fs and ok_sc, "files": ok_fs, "network": ok_sc, "programs": ok_sc,
            "how": ", ".join(done), "why": why}  # fmt: skip
