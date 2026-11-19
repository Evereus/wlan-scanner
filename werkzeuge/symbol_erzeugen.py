#!/usr/bin/env python3
"""Zeichnet das Programmsymbol (WLAN-Bögen + Balken) als symbol.png und symbol.ico."""
import os
import sys
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen

app = QGuiApplication(sys.argv[:1])
ziel = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def zeichnen(g):
    bild = QImage(g, g, QImage.Format.Format_ARGB32)
    bild.fill(Qt.GlobalColor.transparent)
    m = QPainter(bild)
    m.setRenderHint(QPainter.RenderHint.Antialiasing)
    m.setPen(Qt.PenStyle.NoPen)
    m.setBrush(QColor("#1f5fa5"))
    m.drawRoundedRect(QRectF(0, 0, g, g), g * 0.2, g * 0.2)
    mitte = QPointF(g * 0.5, g * 0.78)
    for i, farbe in enumerate(("#4ccc4c", "#9be29b", "#ffffff")):
        r = g * (0.18 + 0.17 * i)
        stift = QPen(QColor(farbe), g * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        m.setPen(stift)
        m.drawArc(QRectF(mitte.x() - r, mitte.y() - r, 2 * r, 2 * r), 45 * 16, 90 * 16)
    m.setPen(Qt.PenStyle.NoPen)
    m.setBrush(QColor("#ffffff"))
    m.drawEllipse(mitte, g * 0.06, g * 0.06)
    m.end()
    return bild


zeichnen(256).save(os.path.join(ziel, "symbol.png"))
zeichnen(256).save(os.path.join(ziel, "symbol.ico"))
print("symbol.png + symbol.ico geschrieben")
