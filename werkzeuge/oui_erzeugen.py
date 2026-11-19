#!/usr/bin/env python3
"""Erzeugt ../oui.gz (AABBCC<TAB>Hersteller) aus einer oui.txt (hwdata/ieee-data/IEEE).

    python3 werkzeuge/oui_erzeugen.py [/usr/share/hwdata/oui.txt]
"""
import gzip
import os
import re
import sys

quelle = sys.argv[1] if len(sys.argv) > 1 else "/usr/share/hwdata/oui.txt"
ziel = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "oui.gz")
eintraege = {}
with open(quelle, encoding="utf-8", errors="replace") as f:
    for z in f:
        m = re.match(r"\s*([0-9A-F]{2})-([0-9A-F]{2})-([0-9A-F]{2})\s+\(hex\)\s+(.*)", z)
        if m:
            eintraege[m.group(1) + m.group(2) + m.group(3)] = m.group(4).strip()
with gzip.open(ziel, "wt", encoding="utf-8", compresslevel=9) as f:
    for k in sorted(eintraege):
        f.write(f"{k}\t{eintraege[k]}\n")
print(f"{len(eintraege)} Einträge -> {os.path.normpath(ziel)}")
