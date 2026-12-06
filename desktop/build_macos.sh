#!/usr/bin/env bash
# Build ContaAutonomo.app and a zip of it (desktop/README.md).
# Run from anywhere on a Mac, in a virtualenv with requirements.txt and
# desktop/requirements-desktop.txt installed. Output: dist/desktop/.
set -euo pipefail

cd "$(dirname "$0")/.."
OUT=dist/desktop
WORK=build/desktop
ARCH=$(uname -m)
mkdir -p "$WORK"

# The Dock icon, from the app's 512 px icon.
ICONSET="$WORK/ContaAutonomo.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
SRC=contaautonomo/static/icons/icon-512.png
for size in 16 32 128 256 512; do
    sips -z $size $size "$SRC" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    if [ $double -le 512 ]; then
        sips -z $double $double "$SRC" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
    fi
done
iconutil -c icns "$ICONSET" -o "$WORK/ContaAutonomo.icns"

pyinstaller --noconfirm --clean --distpath "$OUT" --workpath "$WORK" desktop/ContaAutonomo.spec

# The .app is all that is shipped; the bare folder next to it is a build step.
rm -rf "$OUT/ContaAutonomo"
ZIP="$OUT/ContaAutonomo-macos-$ARCH.zip"
rm -f "$ZIP"
ditto -c -k --keepParent "$OUT/ContaAutonomo.app" "$ZIP"
du -sh "$OUT/ContaAutonomo.app" "$ZIP"
