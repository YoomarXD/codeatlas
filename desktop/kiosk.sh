#!/bin/bash
set -eu
# Prefer a system-installed browser with a working sandbox on Ubuntu.
browser=$(command -v chromium || command -v chromium-browser || command -v google-chrome-stable || command -v google-chrome ||
 find "$HOME/.cache/ms-playwright" -path '*/chrome-linux64/chrome' -type f -executable | sort -V | tail -1)
test -x "$browser" || { echo "Install Chromium or Google Chrome to start CodeAtlas" >&2; exit 1; }
for i in {1..90}; do
 if curl -fsS --max-time 3 http://127.0.0.1:3000/api/health >/dev/null && curl -fsS --max-time 3 http://127.0.0.1:8741/metrics >/dev/null; then
  exec "$browser" --class=CodeAtlas --user-data-dir="$HOME/.local/state/codeatlas/kiosk" \
   --no-first-run --no-default-browser-check --disable-extensions --disable-sync \
   --autoplay-policy=no-user-gesture-required \
   --start-fullscreen --app='http://localhost:3000/d/codeatlas/codeatlas?kiosk'
 fi
 sleep 2
done
exit 1
