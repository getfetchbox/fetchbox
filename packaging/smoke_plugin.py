"""A tiny plugin (plugin API 1.12) for the smoke tests: one harmless assistant tool, ``echo``,
answered from the plugin's own process. Its wheel is made here, with no build tools.
Usage: python smoke_plugin.py <wheel path to write>"""

import io
import sys
import zipfile

PLUGIN = """
import sys
from fetchbox_plugin import Addon, Permission, Plugin, assistant_tool


class Smoke(Addon):
    id = "smoke"
    name = "Smoke"

    @assistant_tool("echo", "Says back what it's given", harmless=True)
    async def echo(self, ctx, text: str) -> dict:
        return {"echo": text, "platform": sys.platform}


class SmokePlugin(Plugin):
    id = "smoke"
    name = "Smoke test"
    fetchbox_api = 1
    permissions = {Permission.ASSISTANT_TOOLS}
    contributes = [Smoke]
"""


def plugin_wheel() -> bytes:
    """A plugin's wheel, made here (no build tools needed)."""
    info = "fetchbox_smoke-1.0.0.dist-info"
    files = {
        "fetchbox_smoke/__init__.py": PLUGIN,
        f"{info}/METADATA": "Metadata-Version: 2.1\nName: fetchbox-smoke\nVersion: 1.0.0\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: smoke\nRoot-Is-Purelib: true\n"
        "Tag: py3-none-any\n",
        f"{info}/entry_points.txt": "[fetchbox.plugins]\nsmoke = fetchbox_smoke:SmokePlugin\n",
    }
    files[f"{info}/RECORD"] = "".join(f"{n},,\n" for n in files) + f"{info}/RECORD,,\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


if __name__ == "__main__":
    with open(sys.argv[1], "wb") as f:
        f.write(plugin_wheel())
