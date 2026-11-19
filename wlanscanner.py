#!/usr/bin/python3
"""WLAN-Scanner – zeigt Netze, einzelne Zugangspunkte und Signalstärken.

Datenquellen (ohne Root-Rechte):
  - nmcli dev wifi list   : alle Zugangspunkte (BSSID, Kanal, Signal in %)
  - nmcli dev wifi rescan : neuen Suchlauf anstoßen (alle 15 s)
  - iw dev <wlan> link    : echte dBm-Werte des verbundenen Zugangspunkts (jede Sekunde)
    (ohne iw, z. B. Raspberry Pi OS: /proc/net/wireless + nmcli)
  - oui.txt (hwdata/ieee-data oder neben dem Programm) : Hersteller zur MAC-Adresse

NetworkManager liefert für fremde Zugangspunkte nur Prozent; daraus wird
der dBm-Wert zurückgerechnet (NM: -40 dBm = 100 %, -100 dBm = 0 %), daher „ca.“.
"""
import collections
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

AKTUALISIEREN_S = 2        # Liste neu lesen
SUCHLAUF_S = 15            # neuen Scan anstoßen
VERBINDUNG_S = 1           # iw link
VERLAUF_S = 300            # 5 min Verlauf
VERGESSEN_S = 120          # nicht mehr gesehene Zugangspunkte nach 2 min entfernen

FARBEN = [
    (0.26, 0.65, 0.96), (1.00, 0.60, 0.15), (0.40, 0.80, 0.35), (0.93, 0.33, 0.40),
    (0.70, 0.50, 0.95), (0.20, 0.80, 0.80), (0.95, 0.80, 0.20), (0.95, 0.45, 0.75),
    (0.60, 0.70, 0.30), (0.55, 0.60, 0.70),
]


# --------------------------------------------------------------------------
# Hilfen
# --------------------------------------------------------------------------
def prozent_zu_dbm(q):
    return round(-40 - (100 - q) * 0.6)


def signal_farbe(dbm):
    if dbm >= -60:
        return (0.30, 0.80, 0.30)
    if dbm >= -70:
        return (0.95, 0.80, 0.15)
    if dbm >= -80:
        return (1.00, 0.55, 0.10)
    return (0.90, 0.25, 0.25)


def signal_wort(dbm):
    if dbm >= -55:
        return "sehr gut"
    if dbm >= -67:
        return "gut"
    if dbm >= -75:
        return "mäßig"
    if dbm >= -85:
        return "schwach"
    return "sehr schwach"


def hex_farbe(rgb):
    return "#%02x%02x%02x" % tuple(int(c * 255) for c in rgb)


def band(freq):
    if freq >= 5925:
        return "6 GHz"
    return "5 GHz" if freq >= 4900 else "2,4 GHz"


def programm(name):
    return shutil.which(name) or next(
        (p for p in (f"/usr/sbin/{name}", f"/sbin/{name}") if os.path.exists(p)), None)


def nmcli_felder(zeile):
    """nmcli -t trennt mit ':' und maskiert ':' in Werten als '\\:'."""
    teile = re.split(r"(?<!\\):", zeile)
    return [t.replace("\\:", ":").replace("\\\\", "\\") for t in teile]


_GERAETE_NAMEN = {}


def wlan_geraete():
    """[(gerät, anzeigename, verbunden)] aller WLAN-Geräte laut NetworkManager."""
    try:
        aus = subprocess.run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    ergebnis = []
    for z in aus.splitlines():
        f = nmcli_felder(z)
        if len(f) < 4 or f[1] != "wifi":
            continue
        g = f[0]
        if g not in _GERAETE_NAMEN:
            try:
                info = subprocess.run(["nmcli", "-g", "GENERAL.VENDOR,GENERAL.PRODUCT", "dev", "show", g],
                                      capture_output=True, text=True, timeout=5).stdout.splitlines()
            except (OSError, subprocess.TimeoutExpired):
                info = []
            hersteller = (info[0] if info else "").replace(" Corporation", "").replace(", Inc.", "")
            produkt = info[1].split(" (")[0].split(" [")[0] if len(info) > 1 else ""
            _GERAETE_NAMEN[g] = " ".join(t for t in (hersteller, produkt) if t)
        name = f"{g} · {_GERAETE_NAMEN[g]}" if _GERAETE_NAMEN[g] else g
        verbunden = f[2] == "connected"
        if verbunden and f[3]:
            name += f"  (mit {f[3]})"
        elif f[2] == "unavailable":
            name += "  (aus)"
        ergebnis.append((g, name, verbunden))
    return ergebnis


def wlan_profile(ssid):
    """UUIDs gespeicherter WLAN-Profile mit dieser SSID."""
    try:
        aus = subprocess.run(["nmcli", "-t", "-f", "UUID,TYPE", "con", "show"],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    uuids = []
    for z in aus.splitlines():
        uuid, _, typ = z.partition(":")
        if typ != "802-11-wireless":
            continue
        r = subprocess.run(["nmcli", "-g", "802-11-wireless.ssid", "con", "show", uuid],
                           capture_output=True, text=True, timeout=5)
        if r.stdout.strip().replace("\\:", ":") == ssid:
            uuids.append(uuid)
    return uuids


def nmcli_ausfuehren(befehl):
    """nmcli ausführen; WLANSCANNER_TROCKEN=1 zeigt nur an. -> (ok, meldung)"""
    if os.environ.get("WLANSCANNER_TROCKEN"):
        print("TROCKEN:", " ".join(befehl), flush=True)
        if "add" in befehl:
            return True, "Verbindung »x« (00000000-0000-0000-0000-000000000000) erfolgreich hinzugefügt."
        return True, ""
    try:
        r = subprocess.run(befehl, capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr.strip() or r.stdout.strip())


class Hersteller:
    def __init__(self):
        self.tabelle = {}
        threading.Thread(target=self._laden, daemon=True).start()

    def _laden(self):
        hier = os.path.dirname(os.path.abspath(__file__))
        pfad = next((p for p in ("/usr/share/hwdata/oui.txt", "/usr/share/ieee-data/oui.txt",
                                 "/usr/share/misc/oui.txt", os.path.join(hier, "oui.txt"))
                     if os.path.exists(p)), None)
        if not pfad:
            return
        try:
            with open(pfad, encoding="utf-8", errors="replace") as f:
                for z in f:
                    if "(hex)" in z:
                        p, _, name = z.partition("(hex)")
                        self.tabelle[p.strip().replace("-", ":").upper()] = name.strip()
        except OSError:
            pass

    def name(self, bssid):
        erstes = int(bssid[:2], 16)
        if erstes & 0x02:
            return "virtuell (lokal vergeben)"
        return self.tabelle.get(bssid[:8].upper(), "")


# --------------------------------------------------------------------------
# Datenmodell
# --------------------------------------------------------------------------
class Zugangspunkt:
    def __init__(self, bssid):
        self.bssid = bssid
        self.ssid = ""
        self.kanal = 0
        self.freq = 0
        self.rate = ""
        self.prozent = 0
        self.dbm = -100
        self.echt = False        # dBm von iw statt aus Prozent gerechnet
        self.sicherheit = ""
        self.verbunden = False
        self.zuletzt = 0.0
        self.verlauf = collections.deque()   # (zeit, dbm)

    def merken(self, jetzt):
        self.verlauf.append((jetzt, self.dbm))
        while self.verlauf and jetzt - self.verlauf[0][0] > VERLAUF_S:
            self.verlauf.popleft()


class Abfrage(threading.Thread):
    """Liest im Hintergrund nmcli/iw und reicht Ergebnisse an die Oberfläche."""

    def __init__(self, geraet, bei_liste, bei_verbindung):
        super().__init__(daemon=True)
        self.geraet = geraet
        self.bei_liste = bei_liste
        self.bei_verbindung = bei_verbindung
        self.pause = threading.Event()
        self.jetzt_suchen = threading.Event()
        self.iw = programm("iw")

    def run(self):
        letzte_liste = letzter_scan = 0
        while True:
            t = time.monotonic()
            if not self.pause.is_set():
                if self.jetzt_suchen.is_set() or t - letzter_scan > SUCHLAUF_S:
                    self.jetzt_suchen.clear()
                    letzter_scan = t
                    subprocess.run(["nmcli", "dev", "wifi", "rescan", "ifname", self.geraet],
                                   capture_output=True, timeout=10)
                    letzte_liste = t - AKTUALISIEREN_S + 1.5   # Ergebnisse kurz danach holen
                if t - letzte_liste > AKTUALISIEREN_S:
                    letzte_liste = t
                    geraet = self.geraet
                    GLib.idle_add(self.bei_liste, geraet, self._liste())
                geraet = self.geraet
                GLib.idle_add(self.bei_verbindung, geraet, self._verbindung())
            time.sleep(VERBINDUNG_S)

    def _liste(self):
        try:
            aus = subprocess.run(
                ["nmcli", "-t", "-f", "IN-USE,BSSID,SSID,CHAN,FREQ,RATE,SIGNAL,SECURITY",
                 "dev", "wifi", "list", "ifname", self.geraet, "--rescan", "no"],
                capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        ergebnis = []
        for z in aus.splitlines():
            f = nmcli_felder(z)
            if len(f) < 8:
                continue
            try:
                ergebnis.append(dict(
                    verbunden=f[0] == "*", bssid=f[1].upper(), ssid=f[2], kanal=int(f[3]),
                    freq=int(f[4].split()[0]), rate=f[5], prozent=int(f[6]),
                    sicherheit=f[7].strip() or "offen"))
            except ValueError:
                continue
        return ergebnis

    def _verbindung_ohne_iw(self):
        """Ersatz ohne iw: verbundener AP aus nmcli, echte dBm aus /proc/net/wireless."""
        try:
            aus = subprocess.run(
                ["nmcli", "-t", "-f", "IN-USE,BSSID,SSID,FREQ,RATE",
                 "dev", "wifi", "list", "ifname", self.geraet, "--rescan", "no"],
                capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        d = {}
        for z in aus.splitlines():
            f = nmcli_felder(z)
            if len(f) >= 5 and f[0] == "*":
                d = {"bssid": f[1].upper(), "ssid": f[2], "freq": f[3].split()[0], "rate": f[4]}
                break
        if not d:
            return {}
        try:
            with open("/proc/net/wireless") as w:
                for z in w:
                    if z.strip().startswith(self.geraet + ":"):
                        d["dbm"] = str(int(float(z.split()[3])))
        except (OSError, ValueError, IndexError):
            pass
        return d

    def _verbindung(self):
        if not self.iw:
            return self._verbindung_ohne_iw()
        try:
            aus = subprocess.run([self.iw, "dev", self.geraet, "link"],
                                 capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        m = re.search(r"Connected to ([0-9a-fA-F:]{17})", aus)
        if not m:
            return {}
        d = {"bssid": m.group(1).upper()}
        for schluessel, muster in (("ssid", r"SSID: (.*)"), ("freq", r"freq: ([\d.]+)"),
                                   ("dbm", r"signal: (-?\d+)"), ("rx", r"rx bitrate: (.*)"),
                                   ("tx", r"tx bitrate: (.*)")):
            m = re.search(muster, aus)
            if m:
                d[schluessel] = m.group(1).strip()
        return d


# --------------------------------------------------------------------------
# Oberfläche
# --------------------------------------------------------------------------
class Fenster(Gtk.Window):
    # Spalten der Liste
    (S_NAME, S_BSSID, S_HERST, S_BAND, S_KANAL, S_PROZ, S_PROZTEXT, S_DBM, S_DBMTEXT,
     S_RATE, S_SICH, S_GEWICHT, S_FARBE, S_IST_AP, S_SSID) = range(15)

    def __init__(self):
        super().__init__(title="WLAN-Scanner")
        self.set_default_size(1060, 700)
        # Bildschirmgröße (WLANSCANNER_GROESSE=BxH überschreibt, zum Testen)
        #   schmal  (< 1100 px breit, z. B. HyperPixel 720x720): Spalten ausblenden
        #   niedrig (< 800 px hoch, z. B. uConsole 1280x720): Bereiche niedriger
        # In beiden Fällen füllt das Fenster den Bildschirm aus.
        breite = hoehe = 0
        vorgabe = re.fullmatch(r"(\d+)x(\d+)", os.environ.get("WLANSCANNER_GROESSE", ""))
        if vorgabe:
            breite, hoehe = int(vorgabe.group(1)), int(vorgabe.group(2))
        else:
            anzeige = Gdk.Display.get_default()
            monitor = (anzeige.get_primary_monitor() or anzeige.get_monitor(0)) if anzeige else None
            if monitor:
                g = monitor.get_geometry()
                breite, hoehe = g.width, g.height
        self.klein = 0 < breite < 1100
        self.niedrig = self.klein or 0 < hoehe < 800
        if self.niedrig:
            self.maximize()
        self.set_icon_name("network-wireless")
        self.connect("destroy", Gtk.main_quit)
        self.connect("key-press-event", self._taste)

        self.geraete = wlan_geraete()
        self.geraet = next((g for g, _n, _v in self.geraete if _v), None) or \
            (self.geraete[0][0] if self.geraete else None)
        self.verbinde_gerade = False
        self._fuellt = False
        self.hersteller = Hersteller()
        self.aps = {}            # bssid -> Zugangspunkt
        self.farbe_ssid = {}
        self.verbindung = {}
        self.verbindung_verlauf = collections.deque()
        self.zeilen_ap = {}      # bssid -> Gtk.TreeRowReference
        self.zeilen_netz = {}    # ssid  -> Gtk.TreeRowReference
        self.ausgewaehlt = None  # ("ap", bssid) oder ("netz", ssid)

        self._oberflaeche()
        if not self.geraet:
            self.status.set_text("Kein WLAN-Gerät gefunden (nmcli).")
            return
        self.abfrage = Abfrage(self.geraet, self._neue_liste, self._neue_verbindung)
        self.abfrage.jetzt_suchen.set()
        self.abfrage.start()
        GLib.timeout_add_seconds(1, self._takt)
        GLib.timeout_add_seconds(5, self._geraete_pruefen)

    # ---------- Aufbau ----------
    def _oberflaeche(self):
        kopf = Gtk.HeaderBar(show_close_button=True, title="WLAN-Scanner")
        self.set_titlebar(kopf)
        knopf = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        knopf.set_tooltip_text("Jetzt neu suchen")
        knopf.connect("clicked", lambda *_: self.abfrage.jetzt_suchen.set())
        kopf.pack_start(knopf)
        self.pause_knopf = Gtk.ToggleButton()
        self.pause_knopf.add(Gtk.Image.new_from_icon_name("media-playback-pause-symbolic",
                                                          Gtk.IconSize.BUTTON))
        self.pause_knopf.set_tooltip_text("Anhalten / weiter")
        self.pause_knopf.connect("toggled", self._pause)
        kopf.pack_start(self.pause_knopf)
        self.kopf = kopf

        self.geraete_wahl = Gtk.ComboBoxText()
        self.geraete_wahl.set_tooltip_text("WLAN-Gerät, mit dem gesucht und verbunden wird (G)")
        self._geraete_fuellen()
        self.geraete_wahl.connect("changed", self._geraet_gewechselt)
        kopf.pack_start(self.geraete_wahl)

        self.verbinden_knopf = Gtk.Button(label="Verbinden")
        self.verbinden_knopf.set_image(Gtk.Image.new_from_icon_name(
            "network-wireless-symbolic", Gtk.IconSize.BUTTON))
        self.verbinden_knopf.set_always_show_image(True)
        self.verbinden_knopf.get_style_context().add_class("suggested-action")
        self.verbinden_knopf.set_tooltip_text(
            "Mit dem gewählten Zugangspunkt bzw. Netz verbinden (Enter, Doppelklick oder V)")
        self.verbinden_knopf.set_sensitive(False)
        self.verbinden_knopf.connect("clicked", lambda *_: self._verbinden())
        kopf.pack_end(self.verbinden_knopf)
        self.drehen = Gtk.Spinner()
        kopf.pack_end(self.drehen)

        haupt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        self.add(haupt)

        # Meldungen zum Verbinden
        self.meldung = Gtk.InfoBar(show_close_button=True)
        self.meldung_text = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.meldung.get_content_area().add(self.meldung_text)
        self.meldung.connect("response", lambda b, _r: b.hide())
        self.meldung.set_no_show_all(True)
        haupt.pack_start(self.meldung, False, False, 0)

        # Verbindungs-Kasten
        rahmen = Gtk.Frame(label=" Aktuelle Verbindung ")
        kasten = Gtk.Box(spacing=16, margin=10)
        rahmen.add(kasten)
        self.gross = Gtk.Label(xalign=0.5)
        self.gross.set_size_request(150, -1)
        kasten.pack_start(self.gross, False, False, 0)
        self.info = Gtk.Label(xalign=0, yalign=0.5, selectable=True)
        self.info.set_max_width_chars(46 if self.klein else 60)
        self.info.set_line_wrap(True)
        kasten.pack_start(self.info, False, False, 0)
        self.mini = Gtk.DrawingArea()
        self.mini.set_size_request(160 if self.klein else 320, 90)
        self.mini.connect("draw", self._zeichne_mini)
        kasten.pack_end(self.mini, True, True, 0)
        haupt.pack_start(rahmen, False, False, 0)

        # Reiter
        reiter = Gtk.Notebook()
        reiter.set_size_request(-1, 240 if self.niedrig else 420)
        haupt.pack_start(reiter, True, True, 0)

        self.modell = Gtk.TreeStore(str, str, str, str, int, int, str, int, str, str, str,
                                    int, str, bool, str)
        self.modell.set_sort_column_id(self.S_PROZ, Gtk.SortType.DESCENDING)
        self.liste = Gtk.TreeView(model=self.modell)
        self.liste.set_enable_search(False)   # Buchstaben sind Tastenkürzel
        self.liste.set_enable_tree_lines(True)
        self.liste.get_selection().connect("changed", self._auswahl)
        self.liste.connect("row-activated", lambda *_: self._verbinden())
        self._spalten()
        rollen = Gtk.ScrolledWindow()
        rollen.add(self.liste)
        reiter.append_page(rollen, Gtk.Label(label="Netze & Zugangspunkte"))

        self.kanalbild = Gtk.DrawingArea()
        self.kanalbild.connect("draw", self._zeichne_kanaele)
        reiter.append_page(self.kanalbild, Gtk.Label(label="Kanäle"))

        self.verlaufbild = Gtk.DrawingArea()
        self.verlaufbild.connect("draw", self._zeichne_verlauf)
        reiter.append_page(self.verlaufbild, Gtk.Label(label="Verlauf"))
        self.reiter = reiter

        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        self.status.get_style_context().add_class("dim-label")
        haupt.pack_start(self.status, False, False, 0)

    def _spalten(self):
        def textspalte(titel, spalte, sortieren=None, breite=None, ellipse=False):
            r = Gtk.CellRendererText()
            if ellipse:
                r.set_property("ellipsize", Pango.EllipsizeMode.END)
            c = Gtk.TreeViewColumn(titel, r, text=spalte, weight=self.S_GEWICHT)
            c.set_resizable(True)
            c.set_sort_column_id(spalte if sortieren is None else sortieren)
            if breite:
                c.set_min_width(breite)
                c.set_expand(ellipse)
            self.liste.append_column(c)
            return c, r

        c, r = textspalte("Netz / Zugangspunkt", self.S_NAME, breite=150 if self.klein else 220,
                          ellipse=True)
        c.add_attribute(r, "foreground", self.S_FARBE)
        textspalte("MAC (BSSID)", self.S_BSSID)
        herst, _ = textspalte("Hersteller", self.S_HERST, breite=140, ellipse=True)
        bnd, _ = textspalte("Band", self.S_BAND)
        c, r = textspalte("Kanal", self.S_KANAL)
        r.set_property("xalign", 1.0)

        p = Gtk.CellRendererProgress()
        c = Gtk.TreeViewColumn("Signal", p, value=self.S_PROZ, text=self.S_PROZTEXT)
        c.set_min_width(130)
        c.set_sort_column_id(self.S_PROZ)
        self.liste.append_column(c)

        c, r = textspalte("dBm", self.S_DBMTEXT, sortieren=self.S_DBM)
        r.set_property("xalign", 1.0)
        rate, _ = textspalte("Rate", self.S_RATE)
        textspalte("Sicherheit", self.S_SICH)
        if self.klein:   # schmaler Bildschirm: Wichtiges zuerst sichtbar
            for spalte in (herst, bnd, rate):
                spalte.set_visible(False)

    def _taste(self, _w, ev):
        """Tastatur (z. B. uConsole ohne Touch): F5/R suchen, Leertaste Pause,
        1/2/3 bzw. Strg+Bild auf/ab Reiter, Strg+Q oder Esc beenden."""
        name = Gdk.keyval_name(ev.keyval) or ""
        strg = bool(ev.state & Gdk.ModifierType.CONTROL_MASK)
        if name == "F5" or (name.lower() == "r" and not strg):
            self.abfrage.jetzt_suchen.set()
        elif name == "space":
            self.pause_knopf.set_active(not self.pause_knopf.get_active())
        elif name in ("1", "2", "3", "KP_1", "KP_2", "KP_3"):
            self.reiter.set_current_page(int(name[-1]) - 1)
        elif name in ("Tab",) and strg:
            self.reiter.next_page() if self.reiter.get_current_page() < 2 else self.reiter.set_current_page(0)
        elif name.lower() == "v" and not strg:
            self._verbinden()
        elif name.lower() == "g" and not strg:
            self.geraete_wahl.popup()
        elif name == "Escape" or (strg and name.lower() == "q"):
            Gtk.main_quit()
        else:
            return False
        return True

    def _pause(self, knopf):
        if knopf.get_active():
            self.abfrage.pause.set()
        else:
            self.abfrage.pause.clear()

    # ---------- Gerät wählen ----------
    def _geraete_fuellen(self):
        self._fuellt = True
        self.geraete_wahl.remove_all()
        for g, name, _v in self.geraete:
            self.geraete_wahl.append(g, name)
        if self.geraet:
            self.geraete_wahl.set_active_id(self.geraet)
        self.geraete_wahl.set_sensitive(len(self.geraete) > 1)
        self._fuellt = False

    def _geraete_pruefen(self):
        """USB-WLAN-Sticks ein-/ausgesteckt? Liste auffrischen."""
        neu = wlan_geraete()
        if [(g, n) for g, n, _ in neu] != [(g, n) for g, n, _ in self.geraete]:
            self.geraete = neu
            if self.geraet not in [g for g, _n, _v in neu] and neu:
                self.geraet = neu[0][0]
                self._geraet_setzen(self.geraet)
            self._geraete_fuellen()
        return True

    def _geraet_gewechselt(self, wahl):
        g = wahl.get_active_id()
        if self._fuellt or not g or g == self.geraet:
            return
        self._geraet_setzen(g)

    def _geraet_setzen(self, g):
        self.geraet = g
        self.aps.clear()
        self.zeilen_ap.clear()
        self.zeilen_netz.clear()
        self.modell.clear()
        self.verbindung = {}
        self.verbindung_verlauf.clear()
        self._zeige_verbindung()
        self.abfrage.geraet = g
        self.abfrage.jetzt_suchen.set()
        for w in (self.mini, self.kanalbild, self.verlaufbild):
            w.queue_draw()
        self._knopf_pruefen()

    # ---------- Verbinden ----------
    def _ziel(self):
        """(ssid, bssid|None, sicherheit) der Auswahl oder None."""
        if not self.ausgewaehlt:
            return None
        art, wert = self.ausgewaehlt
        if art == "ap":
            ap = self.aps.get(wert)
            return (ap.ssid, ap.bssid, ap.sicherheit) if ap else None
        aps = [a for a in self.aps.values() if a.ssid == wert]
        if not aps:
            return None
        bester = max(aps, key=lambda a: a.dbm)
        return wert, None, bester.sicherheit

    def _knopf_pruefen(self):
        ziel = self._ziel()
        self.verbinden_knopf.set_sensitive(bool(ziel and ziel[0]) and not self.verbinde_gerade)

    def _melden(self, text, art=Gtk.MessageType.INFO):
        self.meldung.set_message_type(art)
        self.meldung_text.set_text(text)
        self.meldung_text.show()
        self.meldung.show()

    def _verbinden(self):
        ziel = self._ziel()
        if self.verbinde_gerade or not ziel:
            return
        ssid, bssid, sich = ziel
        if not ssid:
            self._melden("Versteckte Netze kann der Scanner nicht verbinden (SSID unbekannt).",
                         Gtk.MessageType.WARNING)
            return
        if "802.1X" in sich:
            self._melden(f"»{ssid}« nutzt WPA-Enterprise (Benutzername + Zertifikat). Bitte über die "
                         "Netzwerkeinstellungen des Systems verbinden.", Gtk.MessageType.WARNING)
            return
        ap = self.aps.get(bssid) if bssid else None
        if ap and ap.verbunden:
            self._melden(f"Mit diesem Zugangspunkt von »{ssid}« ist {self.geraet} schon verbunden.")
            return
        offen = sich in ("", "offen", "--")
        self.verbinde_gerade = True
        self._knopf_pruefen()
        self.drehen.start()
        wo = f"Zugangspunkt {bssid}" if bssid else "stärksten Zugangspunkt"
        self._melden(f"Prüfe gespeicherte Profile für »{ssid}« …")

        def weiter(profile):
            if profile:
                self._melden(f"Verbinde {self.geraet} mit »{ssid}« ({wo}) …")
                self._im_hintergrund(ssid, bssid, sich, profile[0], None, neu=False)
            elif offen:
                self._melden(f"Verbinde {self.geraet} mit dem offenen Netz »{ssid}« ({wo}) …")
                self._im_hintergrund(ssid, bssid, sich, None, None, neu=True)
            else:
                pw = self._passwort_fragen(ssid, sich)
                if pw is None:
                    self._fertig(None, "Abgebrochen.")
                    return
                self._melden(f"Verbinde {self.geraet} mit »{ssid}« ({wo}) …")
                self._im_hintergrund(ssid, bssid, sich, None, pw, neu=True)

        def profile_suchen():
            profile = wlan_profile(ssid)            # nmcli-Aufrufe im Hintergrund
            GLib.idle_add(lambda: weiter(profile) and False)

        threading.Thread(target=profile_suchen, daemon=True).start()

    def _passwort_fragen(self, ssid, sich, fehler=None):
        d = Gtk.Dialog(title="WLAN-Passwort", transient_for=self, modal=True)
        d.add_buttons("Abbrechen", Gtk.ResponseType.CANCEL, "Verbinden", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        box = d.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)
        text = f"Passwort für »{GLib.markup_escape_text(ssid)}« ({GLib.markup_escape_text(sich)}):"
        if fehler:
            text = f"<span foreground='#e05050'>{GLib.markup_escape_text(fehler)}</span>\n" + text
        lab = Gtk.Label(xalign=0)
        lab.set_markup(text)
        box.add(lab)
        feld = Gtk.Entry(visibility=False, activates_default=True, width_chars=32)
        feld.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        box.add(feld)
        zeigen = Gtk.CheckButton(label="Passwort anzeigen")
        zeigen.connect("toggled", lambda c: feld.set_visibility(c.get_active()))
        box.add(zeigen)
        hinweis = Gtk.Label(xalign=0, label="Wird im WLAN-Profil des Systems gespeichert.")
        hinweis.get_style_context().add_class("dim-label")
        box.add(hinweis)
        d.show_all()
        while True:
            antwort = d.run()
            pw = feld.get_text()
            if antwort != Gtk.ResponseType.OK:
                pw = None
                break
            if 8 <= len(pw) <= 63 or len(pw) == 64 or "WEP" in sich:
                break
            lab.set_markup("<span foreground='#e05050'>WPA-Passwörter haben 8 bis 63 Zeichen.</span>\n"
                           + text)
        d.destroy()
        return pw

    def _im_hintergrund(self, ssid, bssid, sich, uuid, pw, neu):
        geraet = self.geraet

        def arbeit():
            angelegt = None
            pwdatei = None
            try:
                if neu:
                    befehl = ["nmcli", "con", "add", "type", "wifi", "con-name", ssid,
                              "ssid", ssid, "connection.autoconnect", "no"]
                    if pw is not None:
                        if "WEP" in sich:
                            befehl += ["wifi-sec.key-mgmt", "none", "wifi-sec.wep-key-type", "key"]
                        else:
                            sae = "WPA3" in sich and "WPA2" not in sich and "WPA1" not in sich
                            befehl += ["wifi-sec.key-mgmt", "sae" if sae else "wpa-psk",
                                       "wifi-sec.psk-flags", "0"]
                    ok, text = nmcli_ausfuehren(befehl)
                    if not ok and "ifname" in text:      # ältere nmcli verlangen ifname
                        ok, text = nmcli_ausfuehren(befehl[:4] + ["ifname", "*"] + befehl[4:])
                    if not ok:
                        return False, f"Profil konnte nicht angelegt werden: {text}"
                    m = re.search(r"\(([0-9a-f-]{36})\)", text)
                    uuid = angelegt = m.group(1) if m else None
                    if not uuid:
                        return False, f"Profil angelegt, aber UUID unbekannt: {text}"
                else:
                    uuid = self_uuid
                befehl = ["nmcli", "--wait", "45", "con", "up", "uuid", uuid, "ifname", geraet]
                if bssid:
                    befehl += ["ap", bssid]     # nur für diese Verbindung, nicht im Profil
                if pw is not None:
                    # Passwort über Datei (nur für uns lesbar), nicht auf der Befehlszeile
                    ordner = os.environ.get("XDG_RUNTIME_DIR") or None
                    fd, pwdatei = tempfile.mkstemp(prefix="wlanscanner-", dir=ordner)
                    schluessel = ("802-11-wireless-security.wep-key0" if "WEP" in sich
                                  else "802-11-wireless-security.psk")
                    with os.fdopen(fd, "w") as f:
                        f.write(f"{schluessel}:{pw}\n")
                    befehl += ["passwd-file", pwdatei]
                ok, text = nmcli_ausfuehren(befehl)
                if ok:
                    if angelegt:   # erst nach Erfolg automatisch verbinden lassen
                        nmcli_ausfuehren(["nmcli", "con", "modify", "uuid", angelegt,
                                          "connection.autoconnect", "yes"])
                    return True, text
                if angelegt:   # eigenes, gerade angelegtes Profil wieder entfernen
                    nmcli_ausfuehren(["nmcli", "con", "delete", "uuid", angelegt])
                return False, text
            finally:
                if pwdatei:
                    os.unlink(pwdatei)

        self_uuid = uuid

        def los():
            ok, text = arbeit()
            GLib.idle_add(self._fertig, ok, text, ssid, bssid, sich, neu)

        threading.Thread(target=los, daemon=True).start()

    def _fertig(self, ok, text, ssid=None, bssid=None, sich="", neu=False):
        self.verbinde_gerade = False
        self.drehen.stop()
        self._knopf_pruefen()
        if ok is None:
            self.meldung.hide()
        elif ok:
            wo = f" (Zugangspunkt {bssid})" if bssid else ""
            self._melden(f"✓ {self.geraet} ist mit »{ssid}«{wo} verbunden.")
            self.abfrage.jetzt_suchen.set()
        else:
            falsches_pw = re.search(r"[Ss]ecrets were required|password|802-1x supplicant|"
                                    r"No secrets|psk", text)
            self._melden(f"Verbindung mit »{ssid}« fehlgeschlagen:\n{text}"
                         + ("\nVermutlich falsches Passwort." if falsches_pw else ""),
                         Gtk.MessageType.ERROR)
            if falsches_pw and not neu:
                # gespeichertes Profil hat ein falsches/fehlendes Passwort -> neu fragen
                pw = self._passwort_fragen(ssid, sich, "Das gespeicherte Passwort passt nicht.")
                if pw is not None:
                    uuids = wlan_profile(ssid)
                    if uuids:
                        self.verbinde_gerade = True
                        self.drehen.start()
                        self._knopf_pruefen()
                        self._melden(f"Verbinde {self.geraet} mit »{ssid}« …")
                        self._im_hintergrund(ssid, bssid, sich, uuids[0], pw, neu=False)
        return False

    # ---------- Daten ----------
    def _farbe(self, ssid):
        if ssid not in self.farbe_ssid:
            self.farbe_ssid[ssid] = FARBEN[len(self.farbe_ssid) % len(FARBEN)]
        return self.farbe_ssid[ssid]

    def _neue_verbindung(self, geraet, d):
        if d is None or geraet != self.geraet:   # Ergebnis eines vorher gewählten Geräts
            return False
        self.verbindung = d
        jetzt = time.monotonic()
        if d.get("dbm"):
            dbm = int(d["dbm"])
            self.verbindung_verlauf.append((jetzt, dbm))
            ap = self.aps.get(d["bssid"])
            if ap:
                ap.dbm, ap.echt = dbm, True
        while self.verbindung_verlauf and jetzt - self.verbindung_verlauf[0][0] > VERLAUF_S:
            self.verbindung_verlauf.popleft()
        self._zeige_verbindung()
        self.mini.queue_draw()
        return False

    def _neue_liste(self, geraet, liste):
        if liste is None or geraet != self.geraet:
            return False
        jetzt = time.monotonic()
        verbunden_bssid = self.verbindung.get("bssid")
        for e in liste:
            ap = self.aps.get(e["bssid"])
            if not ap:
                ap = self.aps[e["bssid"]] = Zugangspunkt(e["bssid"])
            ap.ssid, ap.kanal, ap.freq, ap.rate = e["ssid"], e["kanal"], e["freq"], e["rate"]
            ap.prozent, ap.sicherheit = e["prozent"], e["sicherheit"]
            ap.verbunden = e["verbunden"] or e["bssid"] == verbunden_bssid
            ap.zuletzt = jetzt
            if ap.verbunden and self.verbindung.get("dbm"):
                ap.dbm, ap.echt = int(self.verbindung["dbm"]), True
            else:
                ap.dbm, ap.echt = prozent_zu_dbm(ap.prozent), False
            ap.merken(jetzt)
        for bssid in [b for b, a in self.aps.items() if jetzt - a.zuletzt > VERGESSEN_S]:
            del self.aps[bssid]
        self._liste_aktualisieren(jetzt)
        self.kanalbild.queue_draw()
        self.verlaufbild.queue_draw()
        return False

    def _takt(self):
        n_netze = len({a.ssid for a in self.aps.values()})
        pause = "  ·  angehalten" if self.pause_knopf.get_active() else ""
        self.kopf.set_subtitle(f"{self.geraet}  ·  {n_netze} Netze  ·  {len(self.aps)} Zugangspunkte{pause}")
        return True

    # ---------- Liste ----------
    def _zeile(self, ref):
        return self.modell.get_iter(ref.get_path()) if ref and ref.valid() else None

    def _liste_aktualisieren(self, jetzt):
        m = self.modell
        netze = collections.defaultdict(list)
        for ap in self.aps.values():
            netze[ap.ssid].append(ap)

        # verschwundene Zeilen entfernen (erst Zugangspunkte, dann Netze)
        for bssid in [b for b in self.zeilen_ap if b not in self.aps]:
            it = self._zeile(self.zeilen_ap.pop(bssid))
            if it:
                m.remove(it)
        for ssid in [s for s in self.zeilen_netz if s not in netze]:
            it = self._zeile(self.zeilen_netz.pop(ssid))
            if it:
                m.remove(it)

        neu_eingefuegt = False
        for ssid, aps in netze.items():
            bester = max(aps, key=lambda a: a.dbm)
            farbe = hex_farbe(self._farbe(ssid))
            verbunden = any(a.verbunden for a in aps)
            baender = sorted({band(a.freq) for a in aps})
            name = ssid or "(verstecktes Netz)"
            werte = {
                self.S_NAME: f"{name}   ({len(aps)} AP)" if len(aps) > 1 else name,
                self.S_BSSID: "", self.S_HERST: "",
                self.S_BAND: " + ".join(baender), self.S_KANAL: bester.kanal,
                self.S_PROZ: bester.prozent, self.S_PROZTEXT: f"{bester.prozent} %",
                self.S_DBM: bester.dbm,
                self.S_DBMTEXT: f"{'' if bester.echt else 'ca. '}{bester.dbm}",
                self.S_RATE: "", self.S_SICH: bester.sicherheit,
                self.S_GEWICHT: int(Pango.Weight.BOLD if verbunden else Pango.Weight.SEMIBOLD),
                self.S_FARBE: farbe, self.S_IST_AP: False, self.S_SSID: ssid,
            }
            eltern = self._zeile(self.zeilen_netz.get(ssid))
            if not eltern:
                eltern = m.append(None)
                self.zeilen_netz[ssid] = Gtk.TreeRowReference.new(m, m.get_path(eltern))
                neu_eingefuegt = True
            m.set(eltern, werte)

            for ap in aps:
                it = self._zeile(self.zeilen_ap.get(ap.bssid))
                if not it:
                    it = m.append(eltern)
                    self.zeilen_ap[ap.bssid] = Gtk.TreeRowReference.new(m, m.get_path(it))
                    neu_eingefuegt = True
                veraltet = jetzt - ap.zuletzt > AKTUALISIEREN_S * 4
                m.set(it, {
                    self.S_NAME: ("● verbunden" if ap.verbunden else
                                  ("weg" if veraltet else signal_wort(ap.dbm))),
                    self.S_BSSID: ap.bssid, self.S_HERST: self.hersteller.name(ap.bssid),
                    self.S_BAND: band(ap.freq), self.S_KANAL: ap.kanal,
                    self.S_PROZ: ap.prozent, self.S_PROZTEXT: f"{ap.prozent} %",
                    self.S_DBM: ap.dbm, self.S_DBMTEXT: f"{'' if ap.echt else 'ca. '}{ap.dbm}",
                    self.S_RATE: ap.rate, self.S_SICH: ap.sicherheit,
                    self.S_GEWICHT: int(Pango.Weight.BOLD if ap.verbunden else Pango.Weight.NORMAL),
                    self.S_FARBE: hex_farbe(signal_farbe(ap.dbm)) if not veraltet else "#888888",
                    self.S_IST_AP: True, self.S_SSID: ap.ssid,
                })
        if neu_eingefuegt:
            self.liste.expand_all()
        self.status.set_text(
            "„ca.“ = aus Prozent geschätzt · gut ab −67 dBm · Zeile wählen → Verlauf · "
            "Tasten: F5 suchen, Enter/V verbinden, G Gerät, Leertaste Pause, 1/2/3 Reiter, Strg+Q Ende"
            if self.niedrig else
            "dBm: verbundener Zugangspunkt gemessen, andere aus Prozent geschätzt (ca.).  "
            "Gut ab −67 dBm, für Videotelefonie besser als −70 dBm.  "
            "Zeile anklicken → Verlauf, Doppelklick → verbinden.")

    def _auswahl(self, sel):
        m, it = sel.get_selected()
        if not it:
            self.ausgewaehlt = None
        elif m[it][self.S_IST_AP]:
            self.ausgewaehlt = ("ap", m[it][self.S_BSSID])
        else:
            self.ausgewaehlt = ("netz", m[it][self.S_SSID])
        self.verlaufbild.queue_draw()
        self._knopf_pruefen()

    # ---------- Verbindung ----------
    def _zeige_verbindung(self):
        d = self.verbindung
        if not d:
            self.gross.set_markup("<span size='xx-large' weight='bold'>–</span>")
            self.info.set_text("Nicht mit einem WLAN verbunden.")
            return
        ap = self.aps.get(d["bssid"])
        if d.get("dbm"):
            dbm, ca = int(d["dbm"]), ""
        elif ap:
            dbm, ca = ap.dbm, "ca. "          # kein Messwert: aus Prozent geschätzt
        else:
            dbm, ca = -100, "? "
        self.gross.set_markup(
            f"<span font_size='28000' weight='bold' foreground='{hex_farbe(signal_farbe(dbm))}'>{dbm}</span>"
            f"\n<span size='large'>{ca}dBm · {signal_wort(dbm)}</span>")
        freq = float(d.get("freq", 0))
        kanal = f"Kanal {ap.kanal}, " if ap else ""
        breite = re.search(r"(\d+)MHz", d.get("rx", ""))
        breite = f", {breite.group(1)} MHz breit" if breite else ""
        herst = self.hersteller.name(d["bssid"])
        z = [
            f"<b>{GLib.markup_escape_text(d.get('ssid', ''))}</b>",
            f"Zugangspunkt {d['bssid']}" + (f"  ({GLib.markup_escape_text(herst)})" if herst else ""),
            f"{band(freq)}, {kanal}{freq:.0f} MHz{breite}",
            (f"Empfang {d.get('rx', '?').split(' MCS')[0]}   Senden {d.get('tx', '?').split(' MCS')[0]}"
             if "rx" in d else f"Rate {d.get('rate', '?')}"),
        ]
        if ap:
            z.append(f"Sicherheit: {GLib.markup_escape_text(ap.sicherheit)}")
        self.info.set_markup("\n".join(z))

    # ---------- Zeichnen ----------
    def _textfarbe(self, w):
        c = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        return c.red, c.green, c.blue

    def _zeichne_mini(self, w, cr):
        b, h = w.get_allocated_width(), w.get_allocated_height()
        t = self._textfarbe(w)
        self._kurven(cr, 0, 0, b, h, t, [(self.verbindung_verlauf, None, 2.0)],
                     zeitfenster=120, beschriften=False)
        cr.set_source_rgba(*t, 0.6)
        cr.set_font_size(10)
        cr.move_to(4, 12)
        cr.show_text("letzte 2 min")

    def _kurven(self, cr, x0, y0, b, h, t, reihen, zeitfenster=VERLAUF_S, beschriften=True):
        """reihen: [(deque[(zeit, dbm)], farbe|None, linienbreite)]"""
        lo, hi = -95, -30
        links = 38 if beschriften else 0
        unten = 18 if beschriften else 0
        gb, gh = b - links - 6, h - unten - 4

        def y(dbm):
            return y0 + 4 + (hi - max(lo, min(hi, dbm))) / (hi - lo) * gh

        cr.set_line_width(1)
        cr.set_font_size(10)
        for stufe in (-40, -50, -60, -70, -80, -90):
            cr.set_source_rgba(*t, 0.12)
            cr.move_to(x0 + links, y(stufe))
            cr.line_to(x0 + links + gb, y(stufe))
            cr.stroke()
            if beschriften:
                cr.set_source_rgba(*t, 0.6)
                cr.move_to(x0 + 2, y(stufe) + 3)
                cr.show_text(str(stufe))
        # Gut-Grenze -67 dBm
        cr.set_source_rgba(0.3, 0.8, 0.3, 0.35)
        cr.set_dash([4, 4])
        cr.move_to(x0 + links, y(-67))
        cr.line_to(x0 + links + gb, y(-67))
        cr.stroke()
        cr.set_dash([])
        if beschriften:
            cr.set_source_rgba(*t, 0.6)
            for s in range(0, zeitfenster + 1, 60):
                x = x0 + links + gb - s / zeitfenster * gb
                cr.move_to(x - 12, y0 + h - 4)
                cr.show_text("jetzt" if s == 0 else f"-{s // 60} min")

        jetzt = time.monotonic()
        for verlauf, farbe, breite in reihen:
            punkte = [(x0 + links + gb - (jetzt - zt) / zeitfenster * gb, y(d))
                      for zt, d in verlauf if jetzt - zt <= zeitfenster]
            if len(punkte) < 2:
                continue
            letzter = verlauf[-1][1]
            cr.set_source_rgb(*(farbe or signal_farbe(letzter)))
            cr.set_line_width(breite)
            cr.move_to(*punkte[0])
            for p in punkte[1:]:
                cr.line_to(*p)
            cr.stroke()

    def _zeichne_verlauf(self, w, cr):
        b, h = w.get_allocated_width(), w.get_allocated_height()
        t = self._textfarbe(w)
        aps = list(self.aps.values())
        if self.ausgewaehlt and self.ausgewaehlt[0] == "ap":
            aps = [a for a in aps if a.bssid == self.ausgewaehlt[1]]
            titel = "Verlauf des ausgewählten Zugangspunkts"
        elif self.ausgewaehlt and self.ausgewaehlt[0] == "netz":
            aps = [a for a in aps if a.ssid == self.ausgewaehlt[1]]
            titel = "Verlauf aller Zugangspunkte dieses Netzes"
        else:
            aps = sorted(aps, key=lambda a: -a.dbm)[:10]
            titel = "Verlauf der 10 stärksten Zugangspunkte – in der Liste ein Netz oder einen AP wählen"
        einzeln = len({a.ssid for a in aps}) == 1 and len(aps) > 1
        reihen, legende = [], []
        for i, a in enumerate(aps):
            farbe = FARBEN[i % len(FARBEN)] if einzeln else self._farbe(a.ssid)
            reihen.append((a.verlauf, farbe, 3.0 if a.verbunden else 1.6))
            legende.append((farbe, f"{a.ssid or '(versteckt)'}  {a.bssid[-8:]}  K{a.kanal}  {a.dbm} dBm"))

        cr.set_source_rgba(*t, 0.85)
        cr.set_font_size(13)
        cr.move_to(12, 22)
        cr.show_text(titel)
        legende_b = 220 if self.klein else 300
        self._kurven(cr, 10, 34, b - legende_b - 20, h - 44, t, reihen)
        cr.set_font_size(11)
        for i, (farbe, text) in enumerate(legende):
            yy = 50 + i * 18
            cr.set_source_rgb(*farbe)
            cr.rectangle(b - legende_b, yy - 9, 12, 10)
            cr.fill()
            cr.set_source_rgba(*t, 0.85)
            cr.move_to(b - legende_b + 18, yy)
            cr.show_text(text[:32] if self.klein else text[:44])
        if not aps:
            cr.move_to(20, 60)
            cr.show_text("Noch keine Messwerte.")

    def _zeichne_kanaele(self, w, cr):
        b, h = w.get_allocated_width(), w.get_allocated_height()
        t = self._textfarbe(w)
        aps = list(self.aps.values())
        a24 = [a for a in aps if a.freq < 4900]
        a5 = [a for a in aps if 4900 <= a.freq < 5925]
        oben_h = (h - 30) * 0.5
        self._band_bild(cr, 10, 8, b - 20, oben_h, t, a24, list(range(1, 14)), 2, "2,4 GHz")
        kanaele5 = [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128,
                    132, 136, 140, 149, 153, 157, 161, 165]
        self._band_bild(cr, 10, oben_h + 24, b - 20, h - oben_h - 30, t, a5, kanaele5, 0, "5 GHz")

    def _band_bild(self, cr, x0, y0, b, h, t, aps, kanaele, halbbreite, titel):
        """halbbreite: wie viele Kanäle ein 20-MHz-Signal zu jeder Seite überdeckt."""
        lo, hi = -95, -30
        links, unten, oben = 38, 20, 22
        gb, gh = b - links - 10, h - unten - oben
        n = len(kanaele)
        rand = halbbreite + 0.5 if halbbreite else 0.6

        def x_von(index):
            return x0 + links + (index + rand) / (n - 1 + 2 * rand) * gb

        def y(dbm):
            return y0 + oben + (hi - max(lo, min(hi, dbm))) / (hi - lo) * gh

        # Empfehlung
        if halbbreite:
            kandidaten = [1, 6, 11]

            def stoerung(k):
                return sum((a.dbm + 100) * (5 - abs(a.kanal - k)) for a in aps if abs(a.kanal - k) < 5)
        else:
            kandidaten = kanaele

            def stoerung(k):
                return sum(a.dbm + 100 for a in aps if a.kanal == k) + (0.5 if k >= 52 and k <= 140 else 0)
        empf = min(kandidaten, key=stoerung) if aps else None

        cr.set_source_rgba(*t, 0.9)
        cr.set_font_size(13)
        cr.move_to(x0, y0 + 14)
        text = f"{titel}:  {len(aps)} Zugangspunkte"
        if empf is not None:
            text += f"   ·   am wenigsten belegt: Kanal {empf}"
            if not halbbreite and 52 <= empf <= 140:
                text += " (DFS-Kanal)"
        cr.show_text(text)

        cr.set_font_size(10)
        cr.set_line_width(1)
        for stufe in (-40, -50, -60, -70, -80, -90):
            cr.set_source_rgba(*t, 0.12)
            cr.move_to(x0 + links, y(stufe))
            cr.line_to(x0 + links + gb, y(stufe))
            cr.stroke()
            cr.set_source_rgba(*t, 0.6)
            cr.move_to(x0 + 2, y(stufe) + 3)
            cr.show_text(str(stufe))
        for i, k in enumerate(kanaele):
            cr.set_source_rgba(0.3, 0.85, 0.3, 1) if k == empf else cr.set_source_rgba(*t, 0.6)
            cr.move_to(x_von(i) - 6, y0 + h - 4)
            cr.show_text(str(k))

        index = {k: i for i, k in enumerate(kanaele)}
        for a in sorted(aps, key=lambda a: a.dbm):
            i = index.get(a.kanal)
            if i is None:
                continue
            farbe = self._farbe(a.ssid)
            xm, ys, yb = x_von(i), y(a.dbm), y(lo)
            if halbbreite:
                # Signalform über ±2 Kanäle (20 MHz)
                xl, xr = x_von(i - halbbreite), x_von(i + halbbreite)
                cr.move_to(xl, yb)
                cr.curve_to(xl + (xm - xl) * 0.4, ys, xm - (xm - xl) * 0.4, ys, xm, ys)
                cr.curve_to(xm + (xr - xm) * 0.4, ys, xr - (xr - xm) * 0.4, ys, xr, yb)
            else:
                bw = gb / (n + 1) * 0.42
                cr.rectangle(xm - bw, ys, 2 * bw, yb - ys)
            cr.set_source_rgba(*farbe, 0.18)
            cr.fill_preserve()
            cr.set_source_rgba(*farbe, 0.95)
            cr.set_line_width(3 if a.verbunden else 1.5)
            cr.stroke()
            cr.set_font_size(10)
            name = (a.ssid or "(versteckt)")[:16]
            cr.move_to(xm - cr.text_extents(name).width / 2, ys - 4)
            cr.show_text(name)


def main():
    Fenster().show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
