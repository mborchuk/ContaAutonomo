#!/usr/bin/env bash
# Build ContaAutonomo.app, a DMG to install it and a zip of it (desktop/README.md).
# Run from anywhere on a Mac, in a virtualenv with requirements.txt and
# desktop/requirements-macos.txt installed. Output: dist/desktop/.
#
# Optional, for a build users can open without warnings:
#   CODESIGN_IDENTITY   "Developer ID Application: Name (TEAMID)" in the keychain
#   NOTARY_KEY_PATH     App Store Connect API key (.p8) for notarization,
#   NOTARY_KEY_ID       with its key id
#   NOTARY_ISSUER_ID    and issuer id
# Without them the build is signed ad hoc and macOS asks to "Open Anyway".
set -euo pipefail

cd "$(dirname "$0")/.."
OUT=dist/desktop
WORK=build/desktop
ARCH=$(uname -m)
NAME="ContaAutonomo-macos-$ARCH"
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
APP="$OUT/ContaAutonomo.app"
codesign --verify --deep --strict "$APP"

# The DMG: open it, drag the app onto Applications.
DMG="$OUT/$NAME.dmg"
STAGE="$WORK/dmg"
rm -rf "$STAGE" "$DMG" && mkdir -p "$STAGE"
ditto "$APP" "$STAGE/ContaAutonomo.app"
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "ContaAutónomo" -srcfolder "$STAGE" -fs HFS+ \
    -format UDZO -ov "$DMG"

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
    codesign --force --timestamp --sign "$CODESIGN_IDENTITY" "$DMG"
    if [ -n "${NOTARY_KEY_PATH:-}" ]; then
        # Apple checks the DMG and the app in it; the ticket is then stapled
        # to both, so they open without a network check too.
        xcrun notarytool submit "$DMG" --key "$NOTARY_KEY_PATH" \
            --key-id "$NOTARY_KEY_ID" --issuer "$NOTARY_ISSUER_ID" --wait
        xcrun stapler staple "$DMG"
        xcrun stapler staple "$APP"
        spctl --assess --type execute --verbose "$APP"
    fi
fi

ZIP="$OUT/$NAME.zip"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"
du -sh "$APP" "$DMG" "$ZIP"
