#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
runtime=$root/.runtime
units=$HOME/.config/systemd/user
mkdir -p "$units" "$runtime/data" "$runtime/logs"
test -x "$runtime/grafana/bin/grafana"
test -x "$runtime/extracted/usr/bin/prometheus"
if ! test -s "$runtime/admin"; then
 (umask 077; openssl rand -hex 32 > "$runtime/admin")
fi
cp desktop/grafana.ini "$runtime/atlas.ini"
printf 'admin_password = $__file{%s/admin}\n' "$runtime" >> "$runtime/atlas.ini"
unit() {
 cat > "$units/$1.service" <<UNIT
[Unit]
Description=$1
[Service]
WorkingDirectory=$root
ExecStart=$2
Restart=on-failure
RestartSec=8
UMask=0077
Nice=8
$3
[Install]
WantedBy=default.target
UNIT
}
unit codeatlas "$root/.venv/bin/python -m codeatlas.web" "EnvironmentFile=-$HOME/.config/codeatlas.env"
unit codeatlas-prometheus "$runtime/extracted/usr/bin/prometheus --config.file=$root/desktop/prometheus.yml --storage.tsdb.path=$runtime/prometheus-db --storage.tsdb.retention.time=8d --web.listen-address=127.0.0.1:9096" ""
unit codeatlas-grafana "$runtime/grafana/bin/grafana server --homepath=$runtime/grafana --config=$runtime/atlas.ini" "Environment=GF_PATHS_DATA=$runtime/data
Environment=GF_PATHS_LOGS=$runtime/logs
Environment=GF_PATHS_PLUGINS=$root/desktop/plugins
Environment=GF_PATHS_PROVISIONING=$root/desktop/provisioning
Environment=ATLAS_DASHBOARDS=$root/desktop/dashboards
"
systemctl --user daemon-reload
systemctl --user enable --now codeatlas codeatlas-prometheus codeatlas-grafana
