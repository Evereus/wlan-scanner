#!/bin/bash
# Legt den Starter im Programmmenü und auf dem Schreibtisch an (ohne sudo).
set -e
HIER="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
chmod +x "$HIER/wlanscanner.py" "$HIER/start.sh"
SCHREIBTISCH="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Schreibtisch")"
mkdir -p "$HOME/.local/share/applications"
for ziel in "$HOME/.local/share/applications" "$SCHREIBTISCH"; do
  sed -e "s|^Exec=.*|Exec=$HIER/start.sh|" -e "s|^Icon=.*|Icon=$HIER/symbol.png|" \
      "$HIER/wlanscanner.desktop" > "$ziel/wlanscanner.desktop"
  chmod +x "$ziel/wlanscanner.desktop"
done
gio set "$SCHREIBTISCH/wlanscanner.desktop" metadata::trusted true 2>/dev/null || true
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "Starter angelegt: Menü und $SCHREIBTISCH"
