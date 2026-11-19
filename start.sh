#!/bin/sh
# Startet den WLAN-Scanner mit einem Python, das PyQt6 hat:
# erst die eigene Umgebung (~/.local/share/wlanscanner/venv, z. B. RHEL), dann das System-Python.
HIER="$(dirname "$(readlink -f "$0")")"
for PY in "$HOME/.local/share/wlanscanner/venv/bin/python" python3; do
  if "$PY" -c "import PyQt6.QtWidgets" 2>/dev/null; then
    exec "$PY" "$HIER/wlanscanner.py" "$@"
  fi
done
TEXT="WLAN-Scanner: PyQt6 fehlt – bitte im Ordner $HIER  ./installieren.sh  ausführen."
command -v notify-send >/dev/null && notify-send "WLAN-Scanner" "$TEXT"
echo "$TEXT" >&2
exit 1
