# WLAN-Scanner

Zeigt WLAN-Netze mit ihren **einzelnen Zugangspunkten**, Signalstärke, Kanalbelegung und
Signalverlauf – und verbindet auf Wunsch mit einem bestimmten Zugangspunkt.
Läuft unter **Linux** (Laptop, ClockworkPi uConsole) und **Windows**. Oberfläche: PyQt6.

| Datei | Inhalt |
|---|---|
| `wlanscanner.py` | Programm (Oberfläche, für alle Systeme) |
| `wlan_linux.py` | Datenquelle Linux: NetworkManager (`nmcli`) + `iw`, ohne Root |
| `wlan_windows.py` | Datenquelle Windows: WLAN-API von Windows (`wlanapi.dll`) |
| `oui.gz` | Herstellerliste (MAC → Hersteller), erzeugt mit `werkzeuge/oui_erzeugen.py` |
| `symbol.png` / `.ico` | Programmsymbol (`werkzeuge/symbol_erzeugen.py`) |
| `start.sh`, `installieren.sh`, `verknuepfung-anlegen.sh` | Linux: Start, Einrichtung, Starter |
| `.github/workflows/windows.yml` | baut bei jedem Hochladen die `WLAN-Scanner.exe` |

## Funktionen

- **Aktuelle Verbindung:** echte dBm, Zugangspunkt + Hersteller, Band/Kanal, Datenraten, Kurve der letzten 2 min.
- **Netze & Zugangspunkte:** jedes Netz aufgeklappt in seine Zugangspunkte (BSSID), Hersteller, Band,
  Kanal, Signal %, dBm, Rate, Sicherheit; Spalten sortierbar.
- **Kanäle:** Belegung 2,4 GHz (Signalglocken) und 5 GHz, am wenigsten belegter Kanal.
- **Verlauf:** Signal der letzten 5 min; Netz gewählt = alle seine Zugangspunkte, Zugangspunkt gewählt = nur dieser.
- **Gerät wählen:** alle WLAN-Geräte (z. B. eingebaute Karte + USB-Stick), neu eingesteckte erscheinen nach ein paar Sekunden.
- **Verbinden** mit dem gewählten Zugangspunkt (bzw. Netz → stärkster Zugangspunkt) über das gewählte Gerät:
  - gespeichertes Profil wird benutzt; der Zugangspunkt gilt nur für diese Verbindung, das Profil bleibt frei fürs Roaming
  - neues Netz → Passwortabfrage, Profil wird angelegt und gespeichert; schlägt es fehl, wird es wieder entfernt
  - gespeichertes Passwort falsch → neue Abfrage
  - nicht möglich: versteckte Netze, WPA-Enterprise (→ Systemeinstellungen)
  - Achtung: Verbinden wechselt das WLAN des gewählten Geräts.

**dBm:** Unter Windows für alle Zugangspunkte gemessen. Unter Linux liefert NetworkManager für fremde
Zugangspunkte nur Prozent → daraus geschätzt („ca.“, −40 dBm = 100 %, −100 dBm = 0 %); der verbundene wird gemessen.

## Tastatur

| Taste | Wirkung |
|---|---|
| F5 oder R | sofort neu suchen |
| Enter, V oder Doppelklick | mit Auswahl verbinden |
| G | WLAN-Gerät wählen |
| Leertaste | anhalten / weiter |
| 1 / 2 / 3 | Reiter Netze / Kanäle / Verlauf |
| ↑ ↓ | in der Liste wählen |
| Esc oder Strg+Q | beenden |

## Linux (Laptop RHEL 9, uConsole)

```bash
git clone https://github.com/Evereus/wlan-scanner.git     # privat: vorher gh auth login
cd wlan-scanner
./installieren.sh            # prüft, PyQt6 bei Bedarf ohne sudo, legt Starter an
./installieren.sh --pakete   # fehlende Systempakete (sudo apt/dnf)
```

- RHEL: PyQt6 kommt in eine eigene Umgebung `~/.local/share/wlanscanner/venv`; in X11-Sitzungen
  braucht Qt zusätzlich `xcb-util-cursor` (`sudo dnf install xcb-util-cursor`).
- Debian/Raspberry Pi OS/uConsole: `python3-pyqt6`, `network-manager`, `iw`, `libxcb-cursor0`.
- Gestartet wird über `start.sh` (sucht ein Python mit PyQt6).
- Bildschirme < 800 px Höhe (uConsole 1280×720) bzw. < 1100 px Breite: Fenster maximiert, Bereiche kleiner.
- Suchlauf/Verbinden sind aus der Desktop-Sitzung erlaubt, nicht per SSH (polkit).

## Windows

`WLAN-Scanner.exe` herunterladen: GitHub → Repo → **Actions** → letzter Lauf **„Windows-Build“** →
unten **Artifacts → WLAN-Scanner-Windows** (ZIP, darin die .exe). Keine Installation, kein Python nötig.

- Windows 11 (ab 24H2): WLAN-Suche nur mit **Standortfreigabe**: Einstellungen → Datenschutz und Sicherheit →
  Standort → „Standortdienste“ und „Desktop-Apps Zugriff auf Ihren Standort erlauben“ einschalten.
  Fehlt sie, zeigt der Scanner einen Hinweis.
- Beim ersten Start warnt SmartScreen evtl. („Unbekannter Herausgeber“, die .exe ist nicht signiert):
  „Weitere Informationen“ → „Trotzdem ausführen“.
- Neue Profile legt der Scanner wie Windows selbst an (WPA2-/WPA3-Personal, offen, WEP).

Aus dem Quelltext unter Windows: `pip install PyQt6`, dann `python wlanscanner.py`.

## Testen / Entwickeln

- `--selbsttest [--nach=SEK] [--ausgabe=DATEI]`: startet, sammelt Daten, gibt einen Bericht aus.
- `--foto=DATEI [--reiter=0|1|2] [--auswahl=SSID|BSSID]`: Bildschirmfoto (mit `QT_QPA_PLATFORM=offscreen` ohne Bildschirm).
- `WLANSCANNER_GROESSE=1280x720`: andere Bildschirmgröße vortäuschen.
- `WLANSCANNER_TROCKEN=1`: beim Verbinden nur anzeigen, was ausgeführt würde.

Die alte GTK-Version (läuft so auf dem Raspberry Pi) ist im Repo als Tag `gtk-version` gesichert.
