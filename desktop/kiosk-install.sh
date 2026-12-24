#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
uuid=auto-move-windows@gnome-shell-extensions.gcampax.github.com
ext=$HOME/.local/share/gnome-shell/extensions/$uuid
share=.runtime/extracted/usr/share
if [[ ! -d "$ext" && ! -d "/usr/share/gnome-shell/extensions/$uuid" ]]; then
 mkdir -p "$ext/schemas"
 cp -r "$share/gnome-shell/extensions/$uuid/." "$ext/"
 cp "$share/glib-2.0/schemas/org.gnome.shell.extensions.auto-move-windows.gschema.xml" "$ext/schemas/"
 glib-compile-schemas "$ext/schemas"
fi
mkdir -p ~/.config/autostart ~/.local/share/applications
cat > ~/.local/share/applications/codeatlas.desktop <<UNIT
[Desktop Entry]
Type=Application
Name=CodeAtlas
Exec=/bin/bash "$PWD/desktop/kiosk.sh"
StartupWMClass=CodeAtlas
Icon=$PWD/assets/icon.svg
X-GNOME-Autostart-enabled=true
UNIT
cp ~/.local/share/applications/codeatlas.desktop ~/.config/autostart/codeatlas.desktop
if [[ -d "$ext/schemas" ]]; then export GSETTINGS_SCHEMA_DIR="$ext/schemas"; fi
/usr/bin/python3 - <<'PY'
from gi.repository import Gio
for schema,key,entry in [('org.gnome.shell.extensions.auto-move-windows','application-list','codeatlas.desktop:2'),('org.gnome.shell','enabled-extensions','auto-move-windows@gnome-shell-extensions.gcampax.github.com')]:
 s=Gio.Settings.new(schema)
 items=[v for v in s.get_strv(key) if not v.startswith('codeatlas.desktop:')]
 if entry not in items: items.append(entry)
 if not s.set_strv(key,items):raise RuntimeError(key)
 Gio.Settings.sync()
 assert entry in s.get_strv(key)
 print(key,entry)
PY
