#!/bin/bash
# =====================================================================
#  installieren.sh – WLAN-Scanner unter Linux einrichten (Laptop, uConsole)
#
#    ./installieren.sh            prüfen, PyQt6 bei Bedarf in eigener Umgebung
#                                 (ohne sudo), Starter anlegen
#    ./installieren.sh --pakete   zusätzlich fehlende Systempakete per apt/dnf (sudo)
#
#  Benötigt: python3, PyQt6, NetworkManager (nmcli).
#  Empfohlen: iw (echte dBm des verbundenen Zugangspunkts).
#  X11-Sitzungen brauchen für Qt außerdem libxcb-cursor.
#  Windows: fertige WLAN-Scanner.exe von GitHub (Actions → Windows-Build).
# =====================================================================
set -u
HIER="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
VENV="$HOME/.local/share/wlanscanner/venv"
PAKETE=0; [ "${1:-}" = "--pakete" ] && PAKETE=1

if command -v apt-get >/dev/null; then SYSTEM=apt; else SYSTEM=dnf; fi
declare -A APT=([qt]="python3-pyqt6" [nmcli]="network-manager" [iw]="iw" [xcb]="libxcb-cursor0")
declare -A DNF=([qt]="" [nmcli]="NetworkManager" [iw]="iw" [xcb]="xcb-util-cursor")

qt_da() {
  "$VENV/bin/python" -c "import PyQt6.QtWidgets" 2>/dev/null || python3 -c "import PyQt6.QtWidgets" 2>/dev/null
}

fehlt=()
command -v python3 >/dev/null || { echo "python3 fehlt."; exit 1; }
command -v nmcli >/dev/null || fehlt+=(nmcli)
{ command -v iw || [ -x /usr/sbin/iw ] || [ -x /sbin/iw ]; } >/dev/null 2>&1 || fehlt+=(iw)
ldconfig -p 2>/dev/null | grep -q 'libxcb-cursor\.so\.0' || fehlt+=(xcb)
qt_da || { [ $SYSTEM = apt ] && fehlt+=(qt); }

if [ ${#fehlt[@]} -gt 0 ]; then
  LISTE=""
  for f in "${fehlt[@]}"; do
    if [ $SYSTEM = apt ]; then LISTE+=" ${APT[$f]}"; else LISTE+=" ${DNF[$f]}"; fi
  done
  LISTE="$(echo $LISTE)"
  if [ $SYSTEM = apt ]; then CMD="sudo apt-get install -y $LISTE"; else CMD="sudo dnf install -y $LISTE"; fi
  echo "Fehlt: ${fehlt[*]}"
  if [ $PAKETE = 1 ] && [ -n "$LISTE" ]; then
    echo "→ $CMD"; $CMD || exit 1
  elif [ -n "$LISTE" ]; then
    echo "Nachinstallieren mit:  ./installieren.sh --pakete   (führt aus: $CMD)"
    case " ${fehlt[*]} " in *" nmcli "*) echo "Ohne NetworkManager läuft der Scanner nicht."; exit 1;; esac
    case " ${fehlt[*]} " in *" xcb "*) [ "${XDG_SESSION_TYPE:-}" = x11 ] && \
      echo "Achtung: In dieser X11-Sitzung startet Qt ohne libxcb-cursor nicht.";; esac
  fi
fi

# PyQt6: Systempaket (Debian/uConsole) oder eigene Umgebung ohne sudo (RHEL)
if ! qt_da; then
  echo "→ PyQt6 in eigener Python-Umgebung: $VENV"
  python3 -m venv "$VENV" && "$VENV/bin/pip" install -q --upgrade pip && "$VENV/bin/pip" install -q PyQt6 \
    || { echo "PyQt6 konnte nicht installiert werden."; exit 1; }
fi
qt_da && echo "✓ PyQt6 vorhanden."

"$HIER/verknuepfung-anlegen.sh"
