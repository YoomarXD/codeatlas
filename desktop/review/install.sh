#!/bin/bash
# Set up the Grafana MCP server for the review agent only. Coding agents never load this config.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
mkdir -p .runtime/review
cd .runtime/review
version=2.10.0
curl -fsSL --retry 2 "https://github.com/grafana/mcp-grafana/releases/download/v$version/mcp-grafana_Linux_x86_64.tar.gz" -o mcp.tar.gz
echo 'c9ff0e50fa5244639975259cb50ce4d68a5d716dba527f93306b3469aef88a9b  mcp.tar.gz' | sha256sum -c -
tar -xzf mcp.tar.gz mcp-grafana
rm mcp.tar.gz
python3 - <<'PY'
import base64, json, os, pathlib, urllib.error, urllib.request

here = pathlib.Path.cwd()
password = (here.parent / "admin").read_text().strip()
auth = "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()

def call(method, path, body=None, ok=()):
    request = urllib.request.Request(
        "http://127.0.0.1:3000/api" + path,
        json.dumps(body).encode() if body is not None else None,
        {"Content-Type": "application/json", "Authorization": auth},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code in ok:
            return None
        raise SystemExit(f"{method} {path}: {error.code} {error.read().decode()[:300]}")

# The account can read everything but only write inside the drafts folder.
call("POST", "/folders", {"uid": "codeatlas-drafts", "title": "CodeAtlas drafts"}, ok=(409, 412))
found = call("GET", "/serviceaccounts/search?query=codeatlas-review")["serviceAccounts"]
account = found[0] if found else call(
    "POST", "/serviceaccounts", {"name": "codeatlas-review", "role": "Viewer"}
)
call("POST", f"/access-control/folders/codeatlas-drafts/users/{account['id']}", {"permission": "Edit"})
for old in call("GET", f"/serviceaccounts/{account['id']}/tokens"):
    call("DELETE", f"/serviceaccounts/{account['id']}/tokens/{old['id']}")
token = call("POST", f"/serviceaccounts/{account['id']}/tokens", {"name": "review"})["key"]
config = {"mcpServers": {"grafana": {
    "command": str(here / "mcp-grafana"),
    "args": ["--transport", "stdio"],
    "env": {"GRAFANA_URL": "http://127.0.0.1:3000", "GRAFANA_SERVICE_ACCOUNT_TOKEN": token},
}}}
(here / "mcp.json").write_text(json.dumps(config, indent=2))
os.chmod(here / "mcp.json", 0o600)
print("Review agent ready. Only", here / "mcp.json", "knows about the Grafana server.")
PY
