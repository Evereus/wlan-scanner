#!/bin/bash
# =====================================================================
#  installieren.sh – WLAN-Scanner einrichten (Laptop, Raspberry Pi, uConsole)
#
#    ./installieren.sh            prüfen + Starter anlegen (ohne sudo)
#    ./installieren.sh --pakete   fehlende Pakete per apt/dnf nachinstallieren (sudo)
#
#  Benötigt: python3 + GObject + GTK 3, NetworkManager (nmcli).
#  Empfohlen: iw (echte dBm), Herstellerliste (ieee-data bzw. hwdata).
# =====================================================================
set -u
HIER="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PAKETE=0; [ "${1:-}" = "--pakete" ] && PAKETE=1

fehlt=()
python3 -c 'import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk' 2>/dev/null \
  || fehlt+=(gtk)
command -v nmcli >/dev/null || fehlt+=(nmcli)
{ command -v iw || [ -x /usr/sbin/iw ] || [ -x /sbin/iw ]; } >/dev/null 2>&1 || fehlt+=(iw)
oui=0
for f in /usr/share/hwdata/oui.txt /usr/share/ieee-data/oui.txt /usr/share/misc/oui.txt "$HIER/oui.txt"; do
  [ -r "$f" ] && oui=1
done
[ $oui = 1 ] || fehlt+=(oui)

if [ ${#fehlt[@]} -eq 0 ]; then
  echo "✓ Alles vorhanden."
else
  echo "Fehlt: ${fehlt[*]}"
  if command -v apt-get >/dev/null; then
    declare -A P=([gtk]="python3-gi gir1.2-gtk-3.0" [nmcli]="network-manager" [iw]="iw" [oui]="ieee-data")
    CMD="sudo apt-get install -y"
  else
    declare -A P=([gtk]="python3-gobject gtk3" [nmcli]="NetworkManager" [iw]="iw" [oui]="hwdata")
    CMD="sudo dnf install -y"
  fi
  LISTE=""; for f in "${fehlt[@]}"; do LISTE+=" ${P[$f]}"; done
  if [ $PAKETE = 1 ]; then
    echo "→ $CMD$LISTE"; $CMD $LISTE || exit 1
  else
    echo "Nachinstallieren mit:  ./installieren.sh --pakete   (führt aus: $CMD$LISTE)"
    case " ${fehlt[*]} " in *" gtk "*|*" nmcli "*) echo "Ohne GTK/nmcli läuft der Scanner nicht."; exit 1;; esac
    echo "(iw und Herstellerliste sind optional – der Scanner läuft auch ohne.)"
  fi
fi
"$HIER/verknuepfung-anlegen.sh"
