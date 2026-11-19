#!/usr/bin/env python3
"""WLAN-Scanner – Netze, einzelne Zugangspunkte, Kanäle, Signalverlauf; verbinden.

Läuft unter Linux (Laptop, uConsole; NetworkManager) und Windows (WLAN-API).
Oberfläche: PyQt6. Datenquelle: wlan_linux.py bzw. wlan_windows.py.

Aufruf:
    wlanscanner.py                 normal
    wlanscanner.py --selbsttest    startet, sammelt ein paar Sekunden Daten, gibt Zusammenfassung aus
    wlanscanner.py --foto=DATEI [--reiter=N] [--nach=SEKUNDEN]   Bildschirmfoto und Ende
    (zusätzlich --ausgabe=DATEI: Bericht des Selbsttests in eine Datei, z. B. bei der .exe)
Umgebung: WLANSCANNER_GROESSE=BxH (Bildschirmgröße vortäuschen), WLANSCANNER_TROCKEN=1
(beim Verbinden nur anzeigen, nichts ändern).
"""
import collections
import gzip
import os
import re
import subprocess
import sys
import threading
import time
import traceback

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QMainWindow, QProgressBar, QPushButton, QStyle,
                             QStyledItemDelegate, QStyleOptionProgressBar, QTabWidget,
                             QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

if sys.platform == "win32":
    import wlan_windows as wlan
else:
    import wlan_linux as wlan

VERSION = "2.0"
AKTUALISIEREN_S = 2        # Liste neu lesen
SUCHLAUF_S = 15            # neuen Scan anstoßen
VERBINDUNG_S = 1           # aktuelle Verbindung messen
VERLAUF_S = 300            # 5 min Verlauf
VERGESSEN_S = 120          # nicht mehr gesehene Zugangspunkte nach 2 min entfernen

FARBEN = [QColor(c) for c in ("#42a5f5", "#ff9926", "#66cc59", "#ed5466", "#b380f2", "#33cccc",
                              "#f2cc33", "#f273bf", "#99b34d", "#8c99b3")]
FARBE_ROLLE = Qt.ItemDataRole.UserRole + 2


def hier(*teile):
    basis = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(basis, *teile)


# --------------------------------------------------------------------------
# Hilfen
# --------------------------------------------------------------------------
def prozent_zu_dbm(q):
    return round(-40 - (100 - q) * 0.6)


def signal_farbe(dbm):
    if dbm >= -60:
        return QColor("#4ccc4c")
    if dbm >= -70:
        return QColor("#f2cc26")
    if dbm >= -80:
        return QColor("#ff8c1a")
    return QColor("#e64040")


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


def band(freq):
    if freq >= 5925:
        return "6 GHz"
    return "5 GHz" if freq >= 4900 else "2,4 GHz"


class Hersteller:
    """MAC-Präfix -> Hersteller: Systemliste (Linux) oder mitgelieferte oui.gz."""

    def __init__(self):
        self.tabelle = {}
        threading.Thread(target=self._laden, daemon=True).start()

    def _laden(self):
        for pfad in ("/usr/share/hwdata/oui.txt", "/usr/share/ieee-data/oui.txt",
                     "/usr/share/misc/oui.txt"):
            if os.path.exists(pfad):
                try:
                    with open(pfad, encoding="utf-8", errors="replace") as f:
                        for z in f:
                            if "(hex)" in z:
                                p, _, name = z.partition("(hex)")
                                self.tabelle[p.strip().replace("-", "").upper()] = name.strip()
                    return
                except OSError:
                    pass
        try:
            with gzip.open(hier("oui.gz"), "rt", encoding="utf-8") as f:
                for z in f:
                    p, _, name = z.rstrip("\n").partition("\t")
                    self.tabelle[p] = name
        except OSError:
            pass

    def name(self, bssid):
        if int(bssid[:2], 16) & 0x02:
            return "virtuell (lokal vergeben)"
        return self.tabelle.get(bssid[:8].replace(":", "").upper(), "")


# --------------------------------------------------------------------------
# Daten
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
        self.echt = False        # gemessene dBm statt aus Prozent geschätzt
        self.sicherheit = ""
        self.verbunden = False
        self.zuletzt = 0.0
        self.verlauf = collections.deque()   # (zeit, dbm)

    def merken(self, jetzt):
        self.verlauf.append((jetzt, self.dbm))
        while self.verlauf and jetzt - self.verlauf[0][0] > VERLAUF_S:
            self.verlauf.popleft()


class Bote(QObject):
    liste = pyqtSignal(str, object)
    verbindung = pyqtSignal(str, object)
    hinweis = pyqtSignal(str)
    verbunden = pyqtSignal(bool, str, object)     # ok, text, ziel
    geraete = pyqtSignal(object)
    profile = pyqtSignal(object, object)          # ziel, profile


class Abfrage(threading.Thread):
    """Liest im Hintergrund die WLAN-Daten und meldet sie per Qt-Signal."""

    def __init__(self, geraet, bote):
        super().__init__(daemon=True)
        self.geraet = geraet
        self.bote = bote
        self.pause = threading.Event()
        self.jetzt_suchen = threading.Event()
        self.halt = threading.Event()

    def run(self):
        letzte_liste = letzter_scan = 0
        while not self.halt.is_set():
            t = time.monotonic()
            g = self.geraet
            if g and not self.pause.is_set():
                try:
                    if self.jetzt_suchen.is_set() or t - letzter_scan > SUCHLAUF_S:
                        self.jetzt_suchen.clear()
                        letzter_scan = t
                        wlan.suchlauf(g)
                        letzte_liste = t - AKTUALISIEREN_S + 1.5
                    if t - letzte_liste > AKTUALISIEREN_S:
                        letzte_liste = t
                        self.bote.liste.emit(g, wlan.liste(g))
                    self.bote.verbindung.emit(g, wlan.verbindung(g))
                except wlan.Hinweis as h:
                    self.bote.hinweis.emit(str(h))
                except Exception as e:      # Hintergrund darf nie sterben
                    self.bote.hinweis.emit(f"Fehler beim Lesen: {e}")
            self.halt.wait(VERBINDUNG_S)


# --------------------------------------------------------------------------
# Liste
# --------------------------------------------------------------------------
SP_NAME, SP_BSSID, SP_HERST, SP_BAND, SP_KANAL, SP_SIGNAL, SP_DBM, SP_RATE, SP_SICH = range(9)
SORTIER = Qt.ItemDataRole.UserRole
ART = Qt.ItemDataRole.UserRole + 1


class Eintrag(QTreeWidgetItem):
    def __lt__(self, anderer):
        sp = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(sp, SORTIER), anderer.data(sp, SORTIER)
        if a is not None and b is not None:
            return a < b
        return self.text(sp).lower() < anderer.text(sp).lower()


class Zeile(QStyledItemDelegate):
    """Etwas höhere Zeilen (auch fingerfreundlicher)."""

    def sizeHint(self, option, index):
        g = super().sizeHint(option, index)
        g.setHeight(max(g.height() + 8, 24))
        return g


class SignalBalken(Zeile):
    def paint(self, maler, option, index):
        wert = index.data(SORTIER)
        if wert is None:
            return super().paint(maler, option, index)
        self.initStyleOption(option, index)
        stil = option.widget.style() if option.widget else QApplication.style()
        stil.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, maler, option.widget)
        balken = QStyleOptionProgressBar()
        balken.rect = option.rect.adjusted(3, 4, -3, -4)
        balken.minimum, balken.maximum, balken.progress = 0, 100, int(wert)
        balken.text = f"{int(wert)} %"
        balken.textVisible = True
        balken.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Horizontal
        balken.palette = QPalette(option.palette)
        farbe = index.data(FARBE_ROLLE)
        if isinstance(farbe, QColor):
            balken.palette.setColor(QPalette.ColorRole.Highlight, farbe.darker(140))
        stil.drawControl(QStyle.ControlElement.CE_ProgressBar, balken, maler, option.widget)


# --------------------------------------------------------------------------
# Zeichenflächen
# --------------------------------------------------------------------------
def textfarbe(w, alpha=1.0):
    c = QColor(w.palette().color(QPalette.ColorRole.WindowText))
    c.setAlphaF(alpha)
    return c


def schrift(maler, px, fett=False):
    f = QFont(maler.font())
    f.setPixelSize(px)
    f.setBold(fett)
    maler.setFont(f)


def kurven(w, maler, x0, y0, b, h, reihen, zeitfenster=VERLAUF_S, beschriften=True):
    """reihen: [(deque[(zeit, dbm)], QColor|None, linienbreite)]"""
    lo, hi = -95, -30
    links = 38 if beschriften else 0
    unten = 18 if beschriften else 0
    gb, gh = b - links - 6, h - unten - 4

    def y(dbm):
        return y0 + 4 + (hi - max(lo, min(hi, dbm))) / (hi - lo) * gh

    schrift(maler, 10)
    for stufe in (-40, -50, -60, -70, -80, -90):
        maler.setPen(QPen(textfarbe(w, 0.15), 1))
        maler.drawLine(QPointF(x0 + links, y(stufe)), QPointF(x0 + links + gb, y(stufe)))
        if beschriften:
            maler.setPen(textfarbe(w, 0.6))
            maler.drawText(QPointF(x0 + 2, y(stufe) + 4), str(stufe))
    maler.setPen(QPen(QColor(77, 204, 77, 110), 1, Qt.PenStyle.DashLine))
    maler.drawLine(QPointF(x0 + links, y(-67)), QPointF(x0 + links + gb, y(-67)))
    if beschriften:
        maler.setPen(textfarbe(w, 0.6))
        for s in range(0, zeitfenster + 1, 60):
            x = x0 + links + gb - s / zeitfenster * gb
            maler.drawText(QPointF(x - 14, y0 + h - 4), "jetzt" if s == 0 else f"-{s // 60} min")
    jetzt = time.monotonic()
    for verlauf, farbe, breite in reihen:
        punkte = [QPointF(x0 + links + gb - (jetzt - zt) / zeitfenster * gb, y(d))
                  for zt, d in list(verlauf) if jetzt - zt <= zeitfenster]
        if len(punkte) < 2:
            continue
        maler.setPen(QPen(farbe or signal_farbe(verlauf[-1][1]), breite))
        pfad = QPainterPath(punkte[0])
        for p in punkte[1:]:
            pfad.lineTo(p)
        maler.drawPath(pfad)


class Flaeche(QWidget):
    def __init__(self, zeichnen, min_h=90):
        super().__init__()
        self.zeichnen = zeichnen
        self.setMinimumHeight(min_h)

    def paintEvent(self, _ev):
        maler = QPainter(self)
        maler.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.zeichnen(self, maler, self.width(), self.height())
        maler.end()


# --------------------------------------------------------------------------
# Passwort
# --------------------------------------------------------------------------
class PasswortDialog(QDialog):
    def __init__(self, eltern, ssid, sicherheit, fehler=None):
        super().__init__(eltern)
        self.setWindowTitle("WLAN-Passwort")
        self.sicherheit = sicherheit
        lay = QVBoxLayout(self)
        self.text = f"Passwort für »{ssid}« ({sicherheit}):"
        self.kopf = QLabel()
        self.kopf.setTextFormat(Qt.TextFormat.PlainText)
        self._kopf(fehler)
        lay.addWidget(self.kopf)
        self.feld = QLineEdit()
        self.feld.setEchoMode(QLineEdit.EchoMode.Password)
        self.feld.setMinimumWidth(300)
        lay.addWidget(self.feld)
        zeigen = QCheckBox("Passwort anzeigen")
        zeigen.toggled.connect(lambda an: self.feld.setEchoMode(
            QLineEdit.EchoMode.Normal if an else QLineEdit.EchoMode.Password))
        lay.addWidget(zeigen)
        hinweis = QLabel("Wird im WLAN-Profil des Systems gespeichert.")
        hinweis.setEnabled(False)
        lay.addWidget(hinweis)
        knoepfe = QDialogButtonBox()
        knoepfe.addButton("Abbrechen", QDialogButtonBox.ButtonRole.RejectRole)
        ok = knoepfe.addButton("Verbinden", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        knoepfe.accepted.connect(self._pruefen)
        knoepfe.rejected.connect(self.reject)
        lay.addWidget(knoepfe)

    def _kopf(self, fehler):
        self.kopf.setText((fehler + "\n" if fehler else "") + self.text)
        self.kopf.setStyleSheet("color: #e05050;" if fehler else "")

    def _pruefen(self):
        pw = self.feld.text()
        if 8 <= len(pw) <= 64 or "WEP" in self.sicherheit:
            self.accept()
        else:
            self._kopf("WPA-Passwörter haben 8 bis 63 Zeichen.")

    @staticmethod
    def fragen(eltern, ssid, sicherheit, fehler=None):
        d = PasswortDialog(eltern, ssid, sicherheit, fehler)
        return d.feld.text() if d.exec() == QDialog.DialogCode.Accepted else None


# --------------------------------------------------------------------------
# Hauptfenster
# --------------------------------------------------------------------------
class Fenster(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WLAN-Scanner")
        self.resize(1080, 720)
        breite = hoehe = 0
        vorgabe = re.fullmatch(r"(\d+)x(\d+)", os.environ.get("WLANSCANNER_GROESSE", ""))
        if vorgabe:
            breite, hoehe = int(vorgabe.group(1)), int(vorgabe.group(2))
        elif QApplication.primaryScreen():
            g = QApplication.primaryScreen().geometry()
            breite, hoehe = g.width(), g.height()
        self.klein = 0 < breite < 1100                 # z. B. HyperPixel 720x720
        self.niedrig = self.klein or 0 < hoehe < 800   # z. B. uConsole 1280x720

        self.hersteller = Hersteller()
        self.aps = {}
        self.farbe_ssid = {}
        self.verbindung = {}
        self.verbindung_verlauf = collections.deque()
        self.zeilen_ap = {}
        self.zeilen_netz = {}
        self.ausgewaehlt = None
        self.verbinde_gerade = False
        self.letzter_hinweis = ""

        self.bote = Bote()
        self.bote.liste.connect(self._neue_liste)
        self.bote.verbindung.connect(self._neue_verbindung)
        self.bote.hinweis.connect(self._hinweis)
        self.bote.verbunden.connect(self._fertig)
        self.bote.geraete.connect(self._geraete_neu)
        self.bote.profile.connect(self._weiter)

        try:
            self.geraete = wlan.geraete()
        except wlan.Hinweis as h:
            self.geraete = []
            self.letzter_hinweis = str(h)
        self.geraet = next((g.id for g in self.geraete if g.verbunden), None) or \
            (self.geraete[0].id if self.geraete else None)

        self._oberflaeche()
        if self.letzter_hinweis:
            self._melden(self.letzter_hinweis, "warnung")
        elif not self.geraet:
            self._melden("Kein WLAN-Gerät gefunden.", "warnung")
        self.abfrage = Abfrage(self.geraet, self.bote)
        self.abfrage.jetzt_suchen.set()
        self.abfrage.start()
        self.takt = QTimer(self)
        self.takt.timeout.connect(self._takt)
        self.takt.start(1000)
        self.geraete_takt = QTimer(self)
        self.geraete_takt.timeout.connect(self._geraete_pruefen)
        self.geraete_takt.start(5000)
        QApplication.instance().installEventFilter(self)
        self._zeige_verbindung()

    # ---------- Aufbau ----------
    def _oberflaeche(self):
        mitte = QWidget()
        self.setCentralWidget(mitte)
        haupt = QVBoxLayout(mitte)
        haupt.setContentsMargins(10, 8, 10, 6)
        haupt.setSpacing(8)

        # Kopfzeile
        kopf = QHBoxLayout()
        self.suchen_knopf = QPushButton("⟳ Suchen")
        self.suchen_knopf.setToolTip("Jetzt neu suchen (F5 / R)")
        self.suchen_knopf.clicked.connect(lambda: self.abfrage.jetzt_suchen.set())
        kopf.addWidget(self.suchen_knopf)
        self.pause_knopf = QPushButton("⏸ Pause")
        self.pause_knopf.setCheckable(True)
        self.pause_knopf.setToolTip("Anhalten / weiter (Leertaste)")
        self.pause_knopf.toggled.connect(self._pause)
        kopf.addWidget(self.pause_knopf)
        self.geraete_wahl = QComboBox()
        self.geraete_wahl.setToolTip("WLAN-Gerät, mit dem gesucht und verbunden wird (G)")
        self.geraete_wahl.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.geraete_wahl.setMaximumWidth(330 if self.klein else 520)
        self._geraete_fuellen()
        self.geraete_wahl.currentIndexChanged.connect(self._geraet_gewechselt)
        kopf.addWidget(self.geraete_wahl)
        kopf.addStretch(1)
        self.unterzeile = QLabel()
        self.unterzeile.setEnabled(False)
        kopf.addWidget(self.unterzeile)
        kopf.addStretch(1)
        self.drehen = QProgressBar()
        self.drehen.setRange(0, 0)
        self.drehen.setFixedWidth(60)
        self.drehen.setMaximumHeight(14)
        self.drehen.hide()
        kopf.addWidget(self.drehen)
        self.verbinden_knopf = QPushButton("Verbinden")
        self.verbinden_knopf.setToolTip("Mit dem gewählten Zugangspunkt bzw. Netz verbinden "
                                        "(Enter, Doppelklick oder V)")
        self.verbinden_knopf.setEnabled(False)
        self.verbinden_knopf.setStyleSheet(
            "QPushButton:enabled { background: #1f6fc5; color: white; padding: 4px 14px; "
            "border-radius: 4px; } QPushButton:disabled { padding: 4px 14px; }")
        self.verbinden_knopf.clicked.connect(self._verbinden)
        kopf.addWidget(self.verbinden_knopf)
        haupt.addLayout(kopf)

        # Meldungsleiste
        self.meldung = QFrame()
        ml = QHBoxLayout(self.meldung)
        ml.setContentsMargins(10, 6, 6, 6)
        self.meldung_text = QLabel()
        self.meldung_text.setWordWrap(True)
        self.meldung_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ml.addWidget(self.meldung_text, 1)
        zu = QToolButton()
        zu.setText("✕")
        zu.setAutoRaise(True)
        zu.clicked.connect(self.meldung.hide)
        ml.addWidget(zu)
        self.meldung.hide()
        haupt.addWidget(self.meldung)

        # Verbindung
        rahmen = QGroupBox("Aktuelle Verbindung")
        kasten = QHBoxLayout(rahmen)
        self.gross = QLabel()
        self.gross.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gross.setMinimumWidth(140)
        kasten.addWidget(self.gross)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info.setMinimumWidth(300 if self.klein else 380)
        self.info.setMaximumWidth(420 if self.klein else 560)
        kasten.addWidget(self.info)
        self.mini = Flaeche(self._zeichne_mini, 90)
        self.mini.setMinimumWidth(140 if self.klein else 260)
        kasten.addWidget(self.mini, 1)
        haupt.addWidget(rahmen)

        # Reiter
        self.reiter = QTabWidget()
        self.reiter.setMinimumHeight(240 if self.niedrig else 400)
        haupt.addWidget(self.reiter, 1)

        self.baum = QTreeWidget()
        self.baum.setColumnCount(9)
        self.baum.setHeaderLabels(["Netz / Zugangspunkt", "MAC (BSSID)", "Hersteller", "Band", "Kanal",
                                   "Signal", "dBm", "Rate", "Sicherheit"])
        self.baum.setItemDelegate(Zeile(self.baum))
        self.baum.setItemDelegateForColumn(SP_SIGNAL, SignalBalken(self.baum))
        self.baum.setSortingEnabled(True)
        self.baum.sortByColumn(SP_SIGNAL, Qt.SortOrder.DescendingOrder)
        self.baum.setUniformRowHeights(True)
        self.baum.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for sp, b in ((SP_NAME, 170 if self.klein else 230), (SP_BSSID, 140), (SP_HERST, 170),
                      (SP_BAND, 135), (SP_KANAL, 55), (SP_SIGNAL, 120), (SP_DBM, 62), (SP_RATE, 110),
                      (SP_SICH, 110)):
            self.baum.setColumnWidth(sp, b)
        if self.klein:
            for sp in (SP_HERST, SP_BAND, SP_RATE):
                self.baum.setColumnHidden(sp, True)
        self.baum.itemSelectionChanged.connect(self._auswahl)
        self.baum.itemDoubleClicked.connect(lambda *_: self._verbinden())
        self.reiter.addTab(self.baum, "Netze && Zugangspunkte")

        self.kanalbild = Flaeche(self._zeichne_kanaele, 200)
        self.reiter.addTab(self.kanalbild, "Kanäle")
        self.verlaufbild = Flaeche(self._zeichne_verlauf, 200)
        self.reiter.addTab(self.verlaufbild, "Verlauf")

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setEnabled(False)
        dbm_text = ("dBm aller Zugangspunkte gemessen." if wlan.ALLE_DBM_ECHT else
                    "„ca.“ = aus Prozent geschätzt (nur der verbundene Zugangspunkt wird gemessen).")
        self.status.setText(
            f"{dbm_text} Gut ab −67 dBm. Tasten: F5/R suchen · Enter/V verbinden · G Gerät · "
            "Leertaste Pause · 1/2/3 Reiter · Esc/Strg+Q Ende")
        haupt.addWidget(self.status)

    # ---------- Tastatur (auch ohne Maus, z. B. uConsole) ----------
    def eventFilter(self, obj, ev):
        if ev.type() != ev.Type.KeyPress or QApplication.activeWindow() is not self:
            return False
        if isinstance(QApplication.focusWidget(), QLineEdit) or self.geraete_wahl.view().isVisible():
            return False
        taste, strg = ev.key(), bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
        k = Qt.Key
        if taste == k.Key_F5 or (taste == k.Key_R and not strg):
            self.abfrage.jetzt_suchen.set()
        elif taste == k.Key_Space:
            self.pause_knopf.toggle()
        elif taste in (k.Key_1, k.Key_2, k.Key_3) and not strg:
            self.reiter.setCurrentIndex(taste - k.Key_1)
        elif taste in (k.Key_Return, k.Key_Enter) or (taste == k.Key_V and not strg):
            self._verbinden()
        elif taste == k.Key_G and not strg:
            self.geraete_wahl.showPopup()
        elif taste == k.Key_Escape or (strg and taste == k.Key_Q):
            self.close()
        else:
            return False
        return True

    def closeEvent(self, ev):
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(ev)

    def _pause(self, an):
        (self.abfrage.pause.set if an else self.abfrage.pause.clear)()
        self.pause_knopf.setText("▶ Weiter" if an else "⏸ Pause")

    # ---------- Geräte ----------
    def _geraete_fuellen(self):
        self.geraete_wahl.blockSignals(True)
        self.geraete_wahl.clear()
        for g in self.geraete:
            self.geraete_wahl.addItem(g.name, g.id)
        if not self.geraete:
            self.geraete_wahl.addItem("kein WLAN-Gerät")
        i = self.geraete_wahl.findData(self.geraet)
        if i >= 0:
            self.geraete_wahl.setCurrentIndex(i)
        self.geraete_wahl.setEnabled(len(self.geraete) > 1)
        self.geraete_wahl.blockSignals(False)

    def _geraete_pruefen(self):
        def lesen():
            try:
                self.bote.geraete.emit(wlan.geraete())
            except Exception:
                pass
        threading.Thread(target=lesen, daemon=True).start()

    def _geraete_neu(self, neu):
        if [(g.id, g.name) for g in neu] == [(g.id, g.name) for g in self.geraete]:
            return
        self.geraete = neu
        if neu and self.geraet not in [g.id for g in neu]:
            self._geraet_setzen(neu[0].id)
        self._geraete_fuellen()

    def _geraet_gewechselt(self, i):
        g = self.geraete_wahl.itemData(i)
        if g and g != self.geraet:
            self._geraet_setzen(g)

    def _geraet_setzen(self, g):
        self.geraet = g
        self.aps.clear()
        self.zeilen_ap.clear()
        self.zeilen_netz.clear()
        self.baum.clear()
        self.verbindung = {}
        self.verbindung_verlauf.clear()
        self._zeige_verbindung()
        self.abfrage.geraet = g
        self.abfrage.jetzt_suchen.set()
        for w in (self.mini, self.kanalbild, self.verlaufbild):
            w.update()
        self._knopf_pruefen()

    # ---------- Daten ----------
    def _farbe(self, ssid):
        if ssid not in self.farbe_ssid:
            self.farbe_ssid[ssid] = FARBEN[len(self.farbe_ssid) % len(FARBEN)]
        return self.farbe_ssid[ssid]

    def _hinweis(self, text):
        if text != self.letzter_hinweis:
            self.letzter_hinweis = text
            self._melden(text, "warnung")

    def _neue_verbindung(self, geraet, d):
        if d is None or geraet != self.geraet:
            return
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
        self.mini.update()

    def _neue_liste(self, geraet, liste):
        if liste is None or geraet != self.geraet:
            return
        if self.letzter_hinweis and liste:
            self.letzter_hinweis = ""
            if self.meldung_text.property("art") == "warnung":
                self.meldung.hide()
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
            elif e.get("dbm") is not None:
                ap.dbm, ap.echt = int(e["dbm"]), True
            else:
                ap.dbm, ap.echt = prozent_zu_dbm(ap.prozent), False
            ap.merken(jetzt)
        for bssid in [b for b, a in self.aps.items() if jetzt - a.zuletzt > VERGESSEN_S]:
            del self.aps[bssid]
        self._liste_aktualisieren(jetzt)
        self.kanalbild.update()
        self.verlaufbild.update()

    def _takt(self):
        n_netze = len({a.ssid for a in self.aps.values()})
        pause = "  ·  angehalten" if self.pause_knopf.isChecked() else ""
        self.unterzeile.setText(f"{n_netze} Netze  ·  {len(self.aps)} Zugangspunkte{pause}")
        self.setWindowTitle(f"WLAN-Scanner – {n_netze} Netze, {len(self.aps)} Zugangspunkte")

    # ---------- Liste ----------
    def _setzen(self, item, werte, fett, farbe, signalfarbe):
        schr = QFont(self.baum.font())
        schr.setBold(fett)
        for sp, (text, sortier) in werte.items():
            item.setText(sp, text)
            item.setData(sp, SORTIER, sortier)
            item.setFont(sp, schr)
            if sp in (SP_KANAL, SP_DBM):
                item.setTextAlignment(sp, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        item.setForeground(SP_NAME, QBrush(farbe))
        item.setData(SP_SIGNAL, FARBE_ROLLE, signalfarbe)

    def _liste_aktualisieren(self, jetzt):
        netze = collections.defaultdict(list)
        for ap in self.aps.values():
            netze[ap.ssid].append(ap)
        self.baum.setSortingEnabled(False)
        for bssid in [b for b in self.zeilen_ap if b not in self.aps]:
            item = self.zeilen_ap.pop(bssid)
            if item.parent():
                item.parent().removeChild(item)
        for ssid in [s for s in self.zeilen_netz if s not in netze]:
            item = self.zeilen_netz.pop(ssid)
            self.baum.takeTopLevelItem(self.baum.indexOfTopLevelItem(item))

        for ssid, aps in netze.items():
            bester = max(aps, key=lambda a: a.dbm)
            verbunden = any(a.verbunden for a in aps)
            name = ssid or "(verstecktes Netz)"
            eltern = self.zeilen_netz.get(ssid)
            neu = eltern is None
            if neu:
                eltern = self.zeilen_netz[ssid] = Eintrag(self.baum)
                eltern.setData(0, ART, ("netz", ssid))
            self._setzen(eltern, {
                SP_NAME: (f"{name}   ({len(aps)} AP)" if len(aps) > 1 else name, name.lower()),
                SP_BSSID: ("", None), SP_HERST: ("", None),
                SP_BAND: (" + ".join(sorted({band(a.freq) for a in aps})), None),
                SP_KANAL: (str(bester.kanal), bester.kanal),
                SP_SIGNAL: ("", bester.prozent),
                SP_DBM: (f"{'' if bester.echt else 'ca. '}{bester.dbm}", bester.dbm),
                SP_RATE: ("", None), SP_SICH: (bester.sicherheit, None),
            }, True, self._farbe(ssid), signal_farbe(bester.dbm))
            for ap in aps:
                item = self.zeilen_ap.get(ap.bssid)
                if item is None:
                    item = self.zeilen_ap[ap.bssid] = Eintrag(eltern)
                    item.setData(0, ART, ("ap", ap.bssid))
                veraltet = jetzt - ap.zuletzt > AKTUALISIEREN_S * 4
                self._setzen(item, {
                    SP_NAME: ("● verbunden" if ap.verbunden else
                              ("weg" if veraltet else signal_wort(ap.dbm)), None),
                    SP_BSSID: (ap.bssid, None), SP_HERST: (self.hersteller.name(ap.bssid), None),
                    SP_BAND: (band(ap.freq), None), SP_KANAL: (str(ap.kanal), ap.kanal),
                    SP_SIGNAL: ("", ap.prozent),
                    SP_DBM: (f"{'' if ap.echt else 'ca. '}{ap.dbm}", ap.dbm),
                    SP_RATE: (ap.rate, None), SP_SICH: (ap.sicherheit, None),
                }, ap.verbunden, QColor("#888888") if veraltet else signal_farbe(ap.dbm),
                    signal_farbe(ap.dbm))
            if neu:
                eltern.setExpanded(True)
        self.baum.setSortingEnabled(True)
        self._knopf_pruefen()

    def _auswahl(self):
        items = self.baum.selectedItems()
        self.ausgewaehlt = items[0].data(0, ART) if items else None
        self.verlaufbild.update()
        self._knopf_pruefen()

    # ---------- Verbindungskasten ----------
    def _zeige_verbindung(self):
        d = self.verbindung
        if not d:
            self.gross.setText("<span style='font-size:28pt; font-weight:bold'>–</span>")
            self.info.setText("Nicht mit einem WLAN verbunden.")
            return
        ap = self.aps.get(d["bssid"])
        if d.get("dbm"):
            dbm, ca = int(d["dbm"]), ""
        elif ap:
            dbm, ca = ap.dbm, "ca. "
        else:
            dbm, ca = -100, "? "
        self.gross.setText(
            f"<div style='font-size:28pt; font-weight:bold; color:{signal_farbe(dbm).name()}'>{dbm}</div>"
            f"<div style='font-size:11pt'>{ca}dBm · {signal_wort(dbm)}</div>")
        freq = float(d.get("freq") or (ap.freq if ap else 0))
        kanal = f"Kanal {ap.kanal}, " if ap else ""
        breite = f", {d['breite']} MHz breit" if d.get("breite") else ""
        herst = self.hersteller.name(d["bssid"])

        def esc(s):
            return (s or "").replace("&", "&amp;").replace("<", "&lt;")
        z = [f"<b>{esc(d.get('ssid'))}</b>",
             f"Zugangspunkt {d['bssid']}" + (f" ({esc(herst)})" if herst else ""),
             f"{band(freq)}, {kanal}{freq:.0f} MHz{breite}" if freq else "",
             (f"Empfang {d.get('rx', '?')}   Senden {d.get('tx', '?')}" if "rx" in d or "tx" in d
              else f"Rate {d.get('rate', '?')}")]
        if ap:
            z.append(f"Sicherheit: {esc(ap.sicherheit)}")
        self.info.setText("<br>".join(t for t in z if t))

    # ---------- Zeichnen ----------
    def _zeichne_mini(self, w, maler, b, h):
        kurven(w, maler, 0, 0, b, h, [(self.verbindung_verlauf, None, 2.0)], zeitfenster=120,
               beschriften=False)
        maler.setPen(textfarbe(w, 0.6))
        schrift(maler, 10)
        maler.drawText(QPointF(4, 12), "letzte 2 min")

    def _zeichne_verlauf(self, w, maler, b, h):
        aps = list(self.aps.values())
        art = self.ausgewaehlt
        if art and art[0] == "ap":
            aps = [a for a in aps if a.bssid == art[1]]
            titel = "Verlauf des ausgewählten Zugangspunkts"
        elif art and art[0] == "netz":
            aps = [a for a in aps if a.ssid == art[1]]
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
        maler.setPen(textfarbe(w, 0.85))
        schrift(maler, 13)
        maler.drawText(QPointF(12, 22), titel)
        legende_b = 220 if self.klein else 300
        kurven(w, maler, 10, 34, b - legende_b - 20, h - 44, reihen)
        schrift(maler, 11)
        for i, (farbe, text) in enumerate(legende):
            yy = 50 + i * 18
            maler.fillRect(QRectF(b - legende_b, yy - 9, 12, 10), farbe)
            maler.setPen(textfarbe(w, 0.85))
            maler.drawText(QPointF(b - legende_b + 18, yy), text[:32] if self.klein else text[:44])
        if not aps:
            maler.setPen(textfarbe(w, 0.85))
            maler.drawText(QPointF(20, 60), "Noch keine Messwerte.")

    def _zeichne_kanaele(self, w, maler, b, h):
        aps = list(self.aps.values())
        a24 = [a for a in aps if a.freq < 4900]
        a5 = [a for a in aps if 4900 <= a.freq < 5925]
        oben_h = (h - 30) * 0.5
        self._band_bild(w, maler, 10, 8, b - 20, oben_h, a24, list(range(1, 14)), 2, "2,4 GHz")
        kanaele5 = [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128,
                    132, 136, 140, 149, 153, 157, 161, 165]
        self._band_bild(w, maler, 10, oben_h + 24, b - 20, h - oben_h - 30, a5, kanaele5, 0, "5 GHz")

    def _band_bild(self, w, maler, x0, y0, b, h, aps, kanaele, halbbreite, titel):
        lo, hi = -95, -30
        links, unten, oben = 38, 20, 22
        gb, gh = b - links - 10, h - unten - oben
        n = len(kanaele)
        rand = halbbreite + 0.5 if halbbreite else 0.6

        def x_von(index):
            return x0 + links + (index + rand) / (n - 1 + 2 * rand) * gb

        def y(dbm):
            return y0 + oben + (hi - max(lo, min(hi, dbm))) / (hi - lo) * gh

        if halbbreite:
            kandidaten = [1, 6, 11]

            def stoerung(k):
                return sum((a.dbm + 100) * (5 - abs(a.kanal - k)) for a in aps if abs(a.kanal - k) < 5)
        else:
            kandidaten = kanaele

            def stoerung(k):
                return sum(a.dbm + 100 for a in aps if a.kanal == k) + (0.5 if 52 <= k <= 140 else 0)
        empf = min(kandidaten, key=stoerung) if aps else None

        maler.setPen(textfarbe(w, 0.9))
        schrift(maler, 13)
        text = f"{titel}:  {len(aps)} Zugangspunkte"
        if empf is not None:
            text += f"   ·   am wenigsten belegt: Kanal {empf}"
            if not halbbreite and 52 <= empf <= 140:
                text += " (DFS-Kanal)"
        maler.drawText(QPointF(x0, y0 + 14), text)

        schrift(maler, 10)
        for stufe in (-40, -50, -60, -70, -80, -90):
            maler.setPen(QPen(textfarbe(w, 0.15), 1))
            maler.drawLine(QPointF(x0 + links, y(stufe)), QPointF(x0 + links + gb, y(stufe)))
            maler.setPen(textfarbe(w, 0.6))
            maler.drawText(QPointF(x0 + 2, y(stufe) + 4), str(stufe))
        for i, k in enumerate(kanaele):
            maler.setPen(QColor("#4dd94d") if k == empf else textfarbe(w, 0.6))
            maler.drawText(QRectF(x_von(i) - 15, y0 + h - 16, 30, 14), Qt.AlignmentFlag.AlignCenter, str(k))

        index = {k: i for i, k in enumerate(kanaele)}
        for a in sorted(aps, key=lambda a: a.dbm):
            i = index.get(a.kanal)
            if i is None:
                continue
            farbe = self._farbe(a.ssid)
            xm, ys, yb = x_von(i), y(a.dbm), y(lo)
            pfad = QPainterPath()
            if halbbreite:
                xl, xr = x_von(i - halbbreite), x_von(i + halbbreite)
                pfad.moveTo(xl, yb)
                pfad.cubicTo(xl + (xm - xl) * 0.4, ys, xm - (xm - xl) * 0.4, ys, xm, ys)
                pfad.cubicTo(xm + (xr - xm) * 0.4, ys, xr - (xr - xm) * 0.4, ys, xr, yb)
            else:
                bw = gb / (n + 1) * 0.42
                pfad.addRect(QRectF(xm - bw, ys, 2 * bw, yb - ys))
            fuell = QColor(farbe)
            fuell.setAlphaF(0.18)
            maler.fillPath(pfad, fuell)
            maler.setPen(QPen(farbe, 3 if a.verbunden else 1.5))
            maler.drawPath(pfad)
            name = (a.ssid or "(versteckt)")[:16]
            maler.drawText(QRectF(xm - 60, ys - 16, 120, 14),
                           Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, name)

    # ---------- Verbinden ----------
    def _melden(self, text, art="info"):
        farben = {"info": "#2f6fb5", "ok": "#2e8b3d", "warnung": "#c77a12", "fehler": "#c0392b"}
        f = QColor(farben.get(art, "#2f6fb5"))
        self.meldung.setStyleSheet(
            f"QFrame {{ background: rgba({f.red()},{f.green()},{f.blue()},45); "
            f"border: 1px solid {f.name()}; border-radius: 4px; }} "
            "QLabel, QToolButton { border: none; background: none; }")
        self.meldung_text.setText(text)
        self.meldung_text.setProperty("art", art)
        self.meldung.show()

    def _ziel(self):
        if not self.ausgewaehlt:
            return None
        art, wert = self.ausgewaehlt
        if art == "ap":
            ap = self.aps.get(wert)
            return (ap.ssid, ap.bssid, ap.sicherheit) if ap else None
        aps = [a for a in self.aps.values() if a.ssid == wert]
        if not aps:
            return None
        return wert, None, max(aps, key=lambda a: a.dbm).sicherheit

    def _knopf_pruefen(self):
        ziel = self._ziel()
        self.verbinden_knopf.setEnabled(bool(ziel and ziel[0]) and not self.verbinde_gerade)

    def _verbinden(self):
        ziel = self._ziel()
        if self.verbinde_gerade or not ziel or not self.geraet:
            return
        ssid, bssid, sich = ziel
        if not ssid:
            self._melden("Versteckte Netze kann der Scanner nicht verbinden (SSID unbekannt).", "warnung")
            return
        if "802.1X" in sich:
            self._melden(f"»{ssid}« nutzt WPA-Enterprise (Benutzername + Zertifikat). Bitte über die "
                         "Netzwerkeinstellungen des Systems verbinden.", "warnung")
            return
        ap = self.aps.get(bssid) if bssid else None
        if ap and ap.verbunden:
            self._melden(f"Mit diesem Zugangspunkt von »{ssid}« ist das Gerät schon verbunden.")
            return
        self._beschaeftigt(True)
        self._melden(f"Prüfe gespeicherte Profile für »{ssid}« …")
        ziel = (self.geraet, ssid, bssid, sich)

        def profile_suchen():
            try:
                p = wlan.profile(ziel[0], ssid)
            except Exception:
                p = []
            self.bote.profile.emit(ziel, p)
        threading.Thread(target=profile_suchen, daemon=True).start()

    def _weiter(self, ziel, profile):
        geraet, ssid, bssid, sich = ziel
        offen = sich in ("", "offen", "--", "OWE")
        pw = None
        if not profile and not offen:
            pw = PasswortDialog.fragen(self, ssid, sich)
            if pw is None:
                self._beschaeftigt(False)
                self.meldung.hide()
                return
        self._starten(geraet, ssid, bssid, sich, profile[0] if profile else None, pw)

    def _starten(self, geraet, ssid, bssid, sich, profil, pw):
        wo = f"Zugangspunkt {bssid}" if bssid else "stärksten Zugangspunkt"
        self._melden(f"Verbinde mit »{ssid}« ({wo}) …")
        ziel = (geraet, ssid, bssid, sich, profil)

        def arbeit():
            try:
                ok, text = wlan.verbinden(geraet, ssid, bssid, sich, profil, pw)
            except wlan.Hinweis as h:
                ok, text = False, str(h)
            except Exception as e:
                ok, text = False, f"Fehler: {e}"
            self.bote.verbunden.emit(ok, text, ziel)
        threading.Thread(target=arbeit, daemon=True).start()

    def _beschaeftigt(self, an):
        self.verbinde_gerade = an
        self.drehen.setVisible(an)
        self._knopf_pruefen()

    def _fertig(self, ok, text, ziel):
        geraet, ssid, bssid, sich, profil = ziel
        self._beschaeftigt(False)
        if ok:
            wo = f" (Zugangspunkt {bssid})" if bssid else ""
            self._melden(f"✓ Verbunden mit »{ssid}«{wo}.", "ok")
            self.abfrage.jetzt_suchen.set()
            return
        falsch = wlan.falsches_passwort(text)
        self._melden(f"Verbindung mit »{ssid}« fehlgeschlagen:\n{text}"
                     + ("\nVermutlich falsches Passwort." if falsch else ""), "fehler")
        if falsch and profil:
            pw = PasswortDialog.fragen(self, ssid, sich, "Das gespeicherte Passwort passt nicht.")
            if pw is not None:
                self._beschaeftigt(True)
                self._starten(geraet, ssid, bssid, sich, profil, pw)


# --------------------------------------------------------------------------
# Start
# --------------------------------------------------------------------------
def dunkel_gewuenscht():
    if sys.platform == "win32":
        return False      # der Windows-Stil von Qt folgt dem System selbst
    try:
        aus = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                             capture_output=True, text=True, timeout=2).stdout
        if "dark" in aus:
            return True
        aus = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"],
                             capture_output=True, text=True, timeout=2).stdout
        return "dark" in aus.lower()
    except (OSError, subprocess.TimeoutExpired):
        return False


def dunkle_palette():
    p = QPalette()
    for rolle, farbe in ((QPalette.ColorRole.Window, "#2b2b2b"), (QPalette.ColorRole.WindowText, "#e6e6e6"),
                         (QPalette.ColorRole.Base, "#242424"), (QPalette.ColorRole.AlternateBase, "#2f2f2f"),
                         (QPalette.ColorRole.Text, "#e6e6e6"), (QPalette.ColorRole.Button, "#353535"),
                         (QPalette.ColorRole.ButtonText, "#e6e6e6"), (QPalette.ColorRole.Highlight, "#1f5fa5"),
                         (QPalette.ColorRole.HighlightedText, "#ffffff"), (QPalette.ColorRole.ToolTipBase, "#353535"),
                         (QPalette.ColorRole.ToolTipText, "#e6e6e6"), (QPalette.ColorRole.PlaceholderText, "#8a8a8a")):
        p.setColor(rolle, QColor(farbe))
    for rolle in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, rolle, QColor("#8c8c8c"))
    return p


def main():
    # PyQt6 bricht sonst bei einem Fehler in einem Slot das ganze Programm ab
    sys.excepthook = lambda typ, wert, tb: traceback.print_exception(typ, wert, tb)
    argumente = dict(a.lstrip("-").split("=", 1) if "=" in a else (a.lstrip("-"), "1")
                     for a in sys.argv[1:])
    app = QApplication(sys.argv[:1])
    app.setApplicationName("WLAN-Scanner")
    app.setDesktopFileName("wlanscanner")
    if os.path.exists(hier("symbol.png")):
        app.setWindowIcon(QIcon(hier("symbol.png")))
    if sys.platform != "win32":
        app.setStyle("Fusion")
        if dunkel_gewuenscht():
            app.setPalette(dunkle_palette())
    fenster = Fenster()
    vorgabe = re.fullmatch(r"(\d+)x(\d+)", os.environ.get("WLANSCANNER_GROESSE", ""))
    if vorgabe and "foto" in argumente:      # Foto in vorgegebener Bildschirmgröße
        fenster.resize(int(vorgabe.group(1)), int(vorgabe.group(2)) - 40)
        fenster.show()
    elif fenster.niedrig:
        fenster.showMaximized()
    else:
        fenster.show()

    if "selbsttest" in argumente or "foto" in argumente:
        nach = float(argumente.get("nach", "8"))
        if "auswahl" in argumente:
            def waehlen():
                item = fenster.zeilen_ap.get(argumente["auswahl"]) or fenster.zeilen_netz.get(argumente["auswahl"])
                if item:
                    fenster.baum.setCurrentItem(item)
            QTimer.singleShot(int(nach * 1000) - 500, waehlen)

        def ende():
            if "foto" in argumente:
                fenster.reiter.setCurrentIndex(int(argumente.get("reiter", "0")))
                QApplication.processEvents()
                fenster.grab().save(argumente["foto"])
            bericht = "\n".join([
                f"WLAN-Scanner {VERSION} · {wlan.SYSTEM} · Python {sys.version.split()[0]}",
                f"Geräte: {[g.name for g in fenster.geraete]}",
                f"Zugangspunkte: {len(fenster.aps)}  Netze: {len({a.ssid for a in fenster.aps.values()})}",
                f"Verbindung: {fenster.verbindung.get('ssid', '-')} {fenster.verbindung.get('dbm', '')}",
                f"Hinweis: {fenster.letzter_hinweis or '-'}",
                f"Hersteller-Einträge: {len(fenster.hersteller.tabelle)}"])
            if sys.stdout:
                print(bericht, flush=True)
            if "ausgabe" in argumente:      # .exe ohne Konsole: Bericht in Datei
                with open(argumente["ausgabe"], "w", encoding="utf-8") as f:
                    f.write(bericht + "\n")
            app.quit()
        QTimer.singleShot(int(nach * 1000), ende)
    code = app.exec()
    # Hintergrund-Thread anhalten, dann hart beenden: sonst kann ein noch laufender
    # nmcli-Aufruf beim Abbau von Qt in schon gelöschte Objekte schreiben (Absturz).
    fenster.abfrage.halt.set()
    fenster.abfrage.join(timeout=3)
    sys.stdout and sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
