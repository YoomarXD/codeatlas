#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .runtime/grafana
cd .runtime
curl -fsSL --retry 2 https://grafana.com/api/grafana/versions/stable -o release.json
python3 - <<'PY'
import json,subprocess,hashlib
package=next(r for r in json.load(open("release.json"))["packages"] if r["os"]=="linux" and r["arch"]=="amd64" and r["url"].endswith(".tar.gz"))
assert package["url"].startswith("https://dl.grafana.com/")
subprocess.run(["curl","-fsSL","--retry","2",package["url"],"-o","grafana.tar.gz"],check=True)
with open("grafana.tar.gz","rb") as f:
 if hashlib.file_digest(f,"sha256").hexdigest()!=package["sha256"]: raise ValueError("Grafana checksum mismatch")
subprocess.run(["tar","-xzf","grafana.tar.gz","-C","grafana","--strip-components=1"],check=True)
PY
grafana/bin/grafana --version
