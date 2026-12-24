#!/bin/bash
# Ubuntu 24.04, x86-64. Run from a regular user account.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
mkdir -p .runtime
(
 cd .runtime
 apt-get download prometheus gnome-shell-extensions
 for package in prometheus_*.deb gnome-shell-extensions_*.deb; do
  dpkg-deb -x "$package" extracted
 done
)
if [[ ! -x .runtime/grafana/bin/grafana ]]; then bash desktop/grafana.sh; fi
bash desktop/services.sh
if [[ ${1:-} == --kiosk ]]; then bash desktop/kiosk-install.sh; fi
