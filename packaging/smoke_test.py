"""Start a built Fetchbox with a scratch data folder, check it answers and reports the
expected version, then stop it. With a plugin installed at start (a tiny one made here,
served from this machine), check it runs in its own process (the program's plugin-runner
mode) and answers through it.
Usage: python smoke_test.py <executable> <vX.Y.Z | X.Y.Z | any>"""

import http.server
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from smoke_plugin import plugin_wheel  # (beside this file)

exe, want = sys.argv[1], sys.argv[2].lstrip("v")
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
data = tempfile.mkdtemp(prefix="fetchbox-smoke-")

WHEEL = plugin_wheel()


class Serve(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(WHEEL)))
        self.end_headers()
        self.wfile.write(WHEEL)

    def log_message(self, *a: object) -> None:
        pass


wheels = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Serve)
threading.Thread(target=wheels.serve_forever, daemon=True).start()
wheel_url = f"http://127.0.0.1:{wheels.server_address[1]}/fetchbox_smoke-1.0.0-py3-none-any.whl"

env = {**os.environ, "FETCHBOX_DOWNLOADS_ROOT": os.path.join(data, "Downloads"),
       "FETCHBOX_SEED_INDEXERS": "0", "FETCHBOX_PLUGINS": wheel_url}  # fmt: skip
proc = subprocess.Popen([exe, "--data", data, "serve", "--port", str(port)], env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip
base = f"http://127.0.0.1:{port}"
said: list[str] = []  # what it printed (the first key among it)


def read_output() -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        text = line.decode("utf-8", "replace")
        said.append(text)
        sys.stdout.write(text)


threading.Thread(target=read_output, daemon=True).start()


def first_key() -> str:
    """The key a first run shows once: on stdout, or (a windowed build) in console.log."""
    texts = ["".join(said)]
    texts += [f.read_text("utf-8", "replace") for f in Path(data, "logs").glob("console*.log")]
    for text in texts:
        m = re.search(r"shown only once:\s+(fb_[A-Za-z0-9_-]+)", text)
        if m:
            return m.group(1)
    raise SystemExit("no first-run API key shown (stdout or logs/console.log)")


def api(path: str, body: object = None) -> object:
    req = urllib.request.Request(f"{base}/api/v1{path}", headers={
        "Authorization": f"Bearer {first_key()}", "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None)  # fmt: skip
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def show_logs() -> None:
    """What the server wrote (a windowed build has no console to show it)."""
    for f in sorted(Path(data, "logs").glob("*.log")):
        print(f"---- {f.name} (last 60 lines) ----")
        print("\n".join(f.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]))


try:
    deadline = time.monotonic() + 120
    while True:
        if proc.poll() is not None:
            show_logs()
            sys.exit(f"the server exited with code {proc.returncode}")
        try:
            with urllib.request.urlopen(f"{base}/api/v1/system/ping", timeout=2) as r:
                if r.status == 200:
                    break
        except OSError:
            pass
        if time.monotonic() > deadline:
            show_logs()
            sys.exit("the server didn't answer within 120 s")
        time.sleep(1)
    # (generous: the first openapi.json is built on request, and a slow runner (GitHub's
    # Intel Macs) took over 5 s for it; a server that isn't answering still fails here)
    with urllib.request.urlopen(f"{base}/api/v1/openapi.json", timeout=60) as r:
        got = json.load(r)["info"]["version"]
    with urllib.request.urlopen(f"{base}/", timeout=60) as r:
        page = r.read().decode("utf-8", "replace")
    assert want == "any" or got == want, f"version {got!r}, expected {want!r}"
    assert "<html" in page.lower(), "the web interface isn't served"
    if sys.platform == "win32":
        # the Windows app keeps the secrets key in Credential Manager, not in a file
        assert not Path(data, "secrets.key").exists(), "secrets.key written: keyring not used"
        print("ok: the secrets key is in Windows Credential Manager")
    print(f"ok: Fetchbox {got} answered at {base} and serves its web interface")
    # the plugin: installed at start, running in its own process, answering through it
    deadline = time.monotonic() + 90
    while True:
        info = api("/plugins/smoke")
        assert isinstance(info, dict)
        if info.get("running") or time.monotonic() > deadline:
            break
        time.sleep(1)
    if not info.get("running"):
        show_logs()
        sys.exit(f"the plugin isn't running: {info.get('error') or info.get('last_error')}")
    iso = info.get("isolation") or {}
    print(f"ok: the plugin runs in its own process ({iso.get('how') or iso.get('why_not')})")
    out = api("/plugins/smoke/assistant-tools/echo", {"inputs": {"text": "hello"}})
    assert isinstance(out, dict) and out["result"]["echo"] == "hello", out
    print(f"ok: the plugin answered through its process ({out['result']['platform']})")
finally:
    if sys.platform == "win32":
        # A one-file Windows build is two processes (launcher and the program); the
        # second would keep Fetchbox.exe locked for whatever runs next. Its tree is
        # found through the launcher: so it's ended first, while the launcher still runs
        # (terminating the launcher first left the program running on its own).
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    proc.terminate()
    try:
        proc.wait(30)
    except subprocess.TimeoutExpired:
        proc.kill()
