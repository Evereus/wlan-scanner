# WLAN-Scanner (Laptop)

Grafisches Programm (Python 3 + GTK 3), läuft ohne sudo. Start: Schreibtisch / Menü „WLAN-Scanner“
oder `~/Projekte/uConsole/WlanScanner/wlanscanner.py` (Laptop). Starter neu anlegen: `./verknuepfung-anlegen.sh`.
Benötigt: python3-gobject, gtk3, NetworkManager (nmcli), iw, hwdata (alles im RHEL-Standard).

- **Aktuelle Verbindung:** echte dBm (aus `iw dev wlp3s0 link`, jede Sekunde), Zugangspunkt + Hersteller,
  Band/Kanal/Kanalbreite, Datenraten, Verlauf der letzten 2 min.
- **Netze & Zugangspunkte:** jedes Netz mit seinen einzelnen Zugangspunkten (BSSID), Hersteller
  (aus `/usr/share/hwdata/oui.txt`), Band, Kanal, Signal %, dBm, Rate, Sicherheit. Spalten sortierbar.
- **Kanäle:** Belegung 2,4 GHz (Signalglocken über ±2 Kanäle) und 5 GHz, Empfehlung des am
  wenigsten belegten Kanals (2,4 GHz: 1/6/11).
- **Gerät wählen** (Auswahlfeld oben links, Taste G): alle WLAN-Geräte laut NetworkManager, z. B. eingebaute
  Karte und USB-WLAN-Stick; neu eingesteckte Geräte erscheinen nach ein paar Sekunden.
- **Verbinden** (Knopf oben rechts, Doppelklick, Enter oder V): mit dem gewählten Zugangspunkt bzw. Netz
  (Netz-Zeile = stärkster Zugangspunkt) über das gewählte Gerät.
  - Gespeichertes Profil vorhanden → wird benutzt (`nmcli con up … ap <BSSID>`); die BSSID gilt nur für diese
    Verbindung, das Profil bleibt frei für Roaming.
  - Neues Netz → Passwortabfrage, neues Profil (Name = SSID), Passwort wird im Systemprofil gespeichert.
    Übergabe über eine nur für den Benutzer lesbare Datei in `$XDG_RUNTIME_DIR`, nie auf der Befehlszeile.
    Schlägt die Verbindung fehl, wird das neu angelegte Profil wieder entfernt.
  - Gespeichertes Passwort falsch → erneute Abfrage. WPA-Enterprise und versteckte Netze: über die Systemeinstellungen.
  - Achtung: Verbinden wechselt das WLAN des gewählten Geräts (bestehende Verbindung darauf wird getrennt).
  - Test ohne echte Änderung: `WLANSCANNER_TROCKEN=1 ./wlanscanner.py` (zeigt nmcli-Befehle nur an).
- **Verlauf:** Signal der letzten 5 min; Netz in der Liste anklicken = alle seine Zugangspunkte,
  Zugangspunkt anklicken = nur dieser.

Daten: `nmcli dev wifi list` alle 2 s, neuer Suchlauf (`nmcli dev wifi rescan`) alle 15 s oder per Knopf.
Fremde Zugangspunkte liefert NetworkManager nur in Prozent; dBm daraus geschätzt („ca.“, -40 dBm = 100 %,
-100 dBm = 0 %). Nicht mehr gesehene Zugangspunkte verschwinden nach 2 min.

## Raspberry Pi (Raspberry Pi OS, 720×720 HyperPixel)

Läuft ebenso: Dateien nach `~/Projekte/WlanScanner` kopieren, `./verknuepfung-anlegen.sh` (Starter auf `~/Desktop`).
- `iw` liegt dort in `/usr/sbin` (wird gefunden); ohne `iw` kommen die dBm aus `/proc/net/wireless`.
- Herstellerliste fehlt im System → `oui.txt` (aus `/usr/share/hwdata/`) neben das Programm legen
  (nicht im Repo, 6 MB) oder `sudo apt install ieee-data`.
- Auf Bildschirmen < 1100 px: Fenster maximiert, Hersteller/Band/Rate ausgeblendet, kleinere Grafiken.
- Suchlauf (`nmcli dev wifi rescan`) ist nur aus der Desktop-Sitzung erlaubt, nicht per SSH (polkit).

## ClockworkPi uConsole (1280×720, Tastatur + Trackball)

```bash
git clone https://github.com/Evereus/wlan-scanner.git ~/Projekte/WlanScanner   # gh auth login vorher, Repo ist privat
cd ~/Projekte/WlanScanner
./installieren.sh            # prüft, legt Starter an
./installieren.sh --pakete   # falls etwas fehlt: apt install (sudo)
```

Bei Bildschirmen unter 800 px Höhe startet das Fenster maximiert mit niedrigeren Bereichen.

## Tastatur

| Taste | Wirkung |
|---|---|
| F5 oder R | sofort neu suchen |
| Leertaste | anhalten / weiter |
| 1 / 2 / 3 | Reiter Netze / Kanäle / Verlauf (Strg+Tab: nächster) |
| ↑ ↓ | in der Liste wählen → Verlauf zeigt diese Auswahl |
| Enter oder V | mit Auswahl verbinden |
| G | WLAN-Gerät wählen |
| Esc oder Strg+Q | beenden |

Testen einer anderen Bildschirmgröße: `WLANSCANNER_GROESSE=1280x720 ./wlanscanner.py`
