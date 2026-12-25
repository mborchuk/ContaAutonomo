#!/usr/bin/env bash
# Start an installed Linux program ($1) on a new data folder and check that its
# window shows the app, that a second launch finds it, and that it stops
# cleanly. Needs a screen (xvfb-run) and, for the picture, ImageMagick.
set -euo pipefail

DATA=$(mktemp -d)
export CONTAAUTONOMO_DATA_DIR=$DATA
LOG=$DATA/logs/desktop.log
mkdir -p build
"$1" &
trap 'cat "$LOG"' EXIT
for _ in $(seq 1 120); do
    grep -qs "The window shows the app" "$LOG" && break
    sleep 0.5
done
URL=$(cat "$DATA/instance/desktop.url")
curl -fsS "$URL/health"
sleep 2
import -window root build/window.png
grep -q "The window shows the app" "$LOG"
"$1"                                    # shows the first one's window and ends
test ! -e "$DATA/instance/desktop.show"
kill -TERM %1
wait %1
grep -q "ContaAutónomo stopped" "$LOG"
if grep -E " ERROR|Traceback|No window on" "$LOG"; then exit 1; fi
