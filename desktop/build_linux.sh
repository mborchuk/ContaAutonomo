#!/usr/bin/env bash
# Build the Linux program: a .deb (Ubuntu, Debian, Mint) and a .tar.gz for
# other distributions (desktop/README.md). Run on x86-64 Linux, in a virtualenv
# with requirements.txt and desktop/requirements-linux.txt installed. It then
# runs on systems with the same or a newer glibc, so build on an old one.
# Output: dist/desktop/.
set -euo pipefail

cd "$(dirname "$0")/.."
OUT=dist/desktop
WORK=build/desktop
VERSION=${CONTAAUTONOMO_VERSION:-2.0.0}

pyinstaller --noconfirm --clean --distpath "$OUT" --workpath "$WORK" desktop/ContaAutonomo.spec
tar -C "$OUT" -czf "$OUT/ContaAutonomo-linux-x64.tar.gz" ContaAutonomo

# The .deb: the program in /opt, a menu entry, an icon, a command.
DEB="$WORK/deb"
rm -rf "$DEB"
mkdir -p "$DEB/DEBIAN" "$DEB/opt" "$DEB/usr/bin" "$DEB/usr/share/applications" \
    "$DEB/usr/share/icons/hicolor/512x512/apps"
cp -a "$OUT/ContaAutonomo" "$DEB/opt/contaautonomo"
ln -s /opt/contaautonomo/ContaAutonomo "$DEB/usr/bin/contaautonomo"
cp contaautonomo/static/icons/icon-512.png \
    "$DEB/usr/share/icons/hicolor/512x512/apps/contaautonomo.png"
cp desktop/linux/contaautonomo.desktop "$DEB/usr/share/applications/"
cp desktop/linux/apparmor-profile "$DEB/opt/contaautonomo/"
install -m 755 desktop/linux/postinst desktop/linux/prerm "$DEB/DEBIAN/"
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$(du -sk "$DEB/opt" | cut -f1)/" \
    desktop/linux/control > "$DEB/DEBIAN/control"
chmod -R u=rwX,go=rX "$DEB"
dpkg-deb --root-owner-group -Zxz --build "$DEB" "$OUT/ContaAutonomo-linux-x64.deb"
du -a "$OUT/ContaAutonomo" | sort -rn | sed -n 1,60p
du -sh "$OUT"/*
