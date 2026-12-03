# WLAN-Scanner

Zeigt alle WLAN-Netze in der Umgebung, aufgeschlüsselt nach ihren **einzelnen Zugangspunkten (BSSID)**,
mit Signalstärke, Kanalbelegung und Signalverlauf. Auf Wunsch verbindet er gezielt mit einem
bestimmten Zugangspunkt, etwa um den stärksten Router im Haus zu wählen.

Läuft unter **Linux** (getestet auf einem Laptop mit RHEL 9 und auf dem Raspberry Pi 5) und unter
**Windows**. Er ist auch für kleine Bildschirme wie die ClockworkPi uConsole (1280×720) ausgelegt und
lässt sich komplett mit der Tastatur bedienen. Oberfläche: Python 3 + PyQt6.

## Funktionen

- **Aktuelle Verbindung:** gemessene Signalstärke in dBm, Zugangspunkt mit Hersteller, Band und Kanal,
  Datenraten und eine Kurve der letzten 2 Minuten.
- **Netze & Zugangspunkte:** jedes Netz lässt sich in seine Zugangspunkte aufklappen. Spalten: Hersteller,
  Band, Kanal, Signal in % und dBm, Datenrate, Verschlüsselung. Alle Spalten sind sortierbar.
- **Kanäle:** Belegung im 2,4-GHz-Band (als Signalglocken) und im 5-GHz-Band, dazu der am wenigsten
  belegte Kanal als Empfehlung.
- **Verlauf:** Signal der letzten 5 Minuten, wahlweise für alle Zugangspunkte eines Netzes oder nur einen.
- **Gerät wählen:** bei mehreren WLAN-Karten (z. B. eingebaut + USB-Stick); neu eingesteckte erscheinen
  nach ein paar Sekunden.
- **Verbinden** mit dem gewählten Zugangspunkt:
  - ein gespeichertes Profil wird benutzt; der Zugangspunkt gilt nur für diese Verbindung, Roaming bleibt möglich,
  - bei einem neuen Netz wird das Passwort abgefragt und ein Profil angelegt; klappt die Verbindung
    nicht, wird das Profil wieder entfernt,
  - nicht möglich: versteckte Netze und WPA-Enterprise (dafür die Systemeinstellungen nutzen).

**Zu den dBm-Werten:** Unter Windows werden sie für alle Zugangspunkte gemessen. Unter Linux liefert
NetworkManager für fremde Zugangspunkte nur Prozentwerte; daraus wird geschätzt (angezeigt mit „ca.“,
−40 dBm = 100 %, −100 dBm = 0 %). Der verbundene Zugangspunkt wird immer echt gemessen.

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

## Installation unter Linux

Voraussetzungen: NetworkManager (`nmcli`) und `iw`. Root-Rechte braucht das Programm nicht.

```bash
git clone https://github.com/Evereus/wlan-scanner.git
cd wlan-scanner
./installieren.sh            # prüft alles, installiert PyQt6 bei Bedarf ohne sudo, legt einen Starter an
./installieren.sh --pakete   # installiert fehlende Systempakete (mit sudo, über apt oder dnf)
```

- **Fedora / RHEL:** PyQt6 kommt in eine eigene Umgebung unter `~/.local/share/wlanscanner/venv`.
  In X11-Sitzungen braucht Qt zusätzlich `xcb-util-cursor` (`sudo dnf install xcb-util-cursor`).
- **Debian / Raspberry Pi OS / uConsole:** `python3-pyqt6`, `network-manager`, `iw`, `libxcb-cursor0`.
- Gestartet wird über `start.sh`; das Skript sucht ein Python, in dem PyQt6 vorhanden ist.
- Suchen und Verbinden sind aus der grafischen Sitzung erlaubt, nicht über SSH (polkit-Regel des Systems).

## Windows

Die fertige `WLAN-Scanner.exe` baut GitHub bei jeder Programmänderung automatisch:
Repo → **Actions** → letzter Lauf **„Windows-Build“** → unten **Artifacts → WLAN-Scanner-Windows**
(ZIP mit der .exe). Keine Installation und kein Python nötig.

- **Windows 11 ab 24H2:** Die WLAN-Suche funktioniert nur mit Standortfreigabe:
  Einstellungen → Datenschutz und Sicherheit → Standort → „Standortdienste“ und
  „Desktop-Apps Zugriff auf Ihren Standort erlauben“ einschalten. Fehlt sie, zeigt der Scanner einen Hinweis.
- Die .exe ist nicht signiert. SmartScreen warnt deshalb beim ersten Start:
  „Weitere Informationen“ → „Trotzdem ausführen“.

Aus dem Quelltext: `pip install PyQt6`, danach `python wlanscanner.py`.

> Hinweis: Der Windows-Teil ist auf dem GitHub-Build-Server getestet, auf einem echten Windows-PC mit
> WLAN-Karte aber noch nicht. Rückmeldungen sind willkommen.

## Aufbau

| Datei | Inhalt |
|---|---|
| `wlanscanner.py` | Programm und Oberfläche (für alle Systeme) |
| `wlan_linux.py` | Datenquelle Linux: NetworkManager (`nmcli`) und `iw` |
| `wlan_windows.py` | Datenquelle Windows: WLAN-API von Windows (`wlanapi.dll` über ctypes) |
| `oui.gz` | Herstellerliste (MAC-Adresse → Hersteller), erzeugt mit `werkzeuge/oui_erzeugen.py` aus der IEEE-Liste |
| `symbol.png`, `symbol.ico` | Programmsymbol (`werkzeuge/symbol_erzeugen.py`) |
| `start.sh`, `installieren.sh`, `verknuepfung-anlegen.sh` | Linux: Start, Einrichtung, Starter im Menü |
| `.github/workflows/windows.yml` | baut die Windows-.exe mit PyInstaller |

## Testen und Entwickeln

- `--selbsttest [--nach=SEK] [--ausgabe=DATEI]`: startet, sammelt Daten und gibt einen Bericht aus.
- `--foto=DATEI [--reiter=0|1|2] [--auswahl=SSID|BSSID]`: Bildschirmfoto erzeugen
  (mit `QT_QPA_PLATFORM=offscreen` auch ohne Bildschirm).
- `WLANSCANNER_GROESSE=1280x720`: eine andere Bildschirmgröße vortäuschen.
- `WLANSCANNER_TROCKEN=1`: beim Verbinden nur anzeigen, was ausgeführt würde.

Die ältere GTK-Version (nur Linux) ist als Tag `gtk-version` gesichert.

## Lizenz

MIT-Lizenz, siehe [`LICENSE`](LICENSE).
