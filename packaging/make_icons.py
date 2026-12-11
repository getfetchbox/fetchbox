"""Write the app icons from the drawn mark (fetchbox.brand): build/icons/fetchbox.ico
(Windows), fetchbox.iconset/ (turned into .icns by iconutil on macOS) and fetchbox.png.
Icons shown under 32 px get the simple mark (the box with just the play button)."""

import sys
from pathlib import Path

from fetchbox.brand import mark

out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/icons")
out.mkdir(parents=True, exist_ok=True)
big = mark(1024)
big.save(out / "fetchbox.png")
ico = [mark(s) for s in (16, 24, 32, 48, 64, 128, 256)]
ico[-1].save(out / "fetchbox.ico", sizes=[i.size for i in ico], append_images=ico[:-1])
iconset = out / "fetchbox.iconset"
iconset.mkdir(exist_ok=True)
for s in (16, 32, 128, 256, 512):
    simple = s < 32  # by the size it's shown at, so 16x16@2x is simple too
    mark(s, simple=simple).save(iconset / f"icon_{s}x{s}.png")
    mark(s * 2, simple=simple).save(iconset / f"icon_{s}x{s}@2x.png")
print(f"icons in {out}")
