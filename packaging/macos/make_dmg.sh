#!/usr/bin/env bash
# Package dist/Fetchbox.app (from build-macos.sh, plus the README, LICENSE and notices
# the release workflow adds to dist/) as a disk image: open it, drag Fetchbox to
# Applications. Run from the repo root.
#   packaging/macos/make_dmg.sh <output.dmg>
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT="$1"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
ditto dist/Fetchbox.app "$STAGE/Fetchbox.app"
ln -s /Applications "$STAGE/Applications"
for f in README.txt LICENSE.txt THIRD-PARTY-NOTICES.txt; do
    [ -f "dist/$f" ] && cp "dist/$f" "$STAGE/"
done
# hdiutil sometimes fails with "Resource busy" while macOS is still scanning the freshly
# built app (Spotlight, XProtect), as on GitHub's Intel Macs: a moment later it works.
for try in 1 2 3 4 5; do
    rm -f "$OUT"
    if hdiutil create -volname Fetchbox -srcfolder "$STAGE" -fs HFS+ -format UDZO -ov "$OUT" >/dev/null; then
        echo "built $OUT"
        exit 0
    fi
    [ "$try" -lt 5 ] || break
    echo "hdiutil failed (attempt $try); trying again in $((try * 10)) s"
    sleep $((try * 10))
done
echo "couldn't build $OUT" >&2
exit 1
