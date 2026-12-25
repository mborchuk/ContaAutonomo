#!/bin/sh
# In a bare Ubuntu container: install the .deb and list the libraries that
# neither it nor the packages it depends on provide.
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -yqq --no-install-recommends /src/dist/desktop/ContaAutonomo-linux-x64.deb > /dev/null
QT=/opt/contaautonomo/_internal/PySide6/Qt
export LD_LIBRARY_PATH=/opt/contaautonomo/_internal:$QT/lib
missing=$(for f in "$QT/libexec/QtWebEngineProcess" "$QT/plugins/platforms/libqxcb.so" \
        "$QT"/plugins/platforms/libqwayland*.so "$QT/plugins/printsupport/libcupsprintersupport.so" \
        "$QT/lib/libQt6WebEngineWidgets.so.6"; do
    [ -e "$f" ] || { echo "$f is not in the package"; continue; }
    ldd "$f" | grep 'not found' || true
done | sort -u)
[ -z "$missing" ] || { echo "$missing"; exit 1; }
echo 'Every library is there.'
