# WLAN-Scanner (Laptop)

Grafisches Programm (Python 3 + GTK 3), läuft ohne sudo. Start: Schreibtisch / Menü „WLAN-Scanner“
oder `~/Projekte/WlanScanner/wlanscanner.py`. Starter neu anlegen: `./verknuepfung-anlegen.sh`.
Benötigt: python3-gobject, gtk3, NetworkManager (nmcli), iw, hwdata (alles im RHEL-Standard).

- **Aktuelle Verbindung:** echte dBm (aus `iw dev wlp3s0 link`, jede Sekunde), Zugangspunkt + Hersteller,
  Band/Kanal/Kanalbreite, Datenraten, Verlauf der letzten 2 min.
- **Netze & Zugangspunkte:** jedes Netz mit seinen einzelnen Zugangspunkten (BSSID), Hersteller
  (aus `/usr/share/hwdata/oui.txt`), Band, Kanal, Signal %, dBm, Rate, Sicherheit. Spalten sortierbar.
- **Kanäle:** Belegung 2,4 GHz (Signalglocken über ±2 Kanäle) und 5 GHz, Empfehlung des am
  wenigsten belegten Kanals (2,4 GHz: 1/6/11).
- **Verlauf:** Signal der letzten 5 min; Netz in der Liste anklicken = alle seine Zugangspunkte,
  Zugangspunkt anklicken = nur dieser.

Daten: `nmcli dev wifi list` alle 2 s, neuer Suchlauf (`nmcli dev wifi rescan`) alle 15 s oder per Knopf.
Fremde Zugangspunkte liefert NetworkManager nur in Prozent; dBm daraus geschätzt („ca.“, -40 dBm = 100 %,
-100 dBm = 0 %). Nicht mehr gesehene Zugangspunkte verschwinden nach 2 min.
