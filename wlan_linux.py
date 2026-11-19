"""WLAN-Zugriff unter Linux über NetworkManager (nmcli) und iw – ohne Root-Rechte.

Gemeinsame Schnittstelle (siehe auch wlan_windows.py):
    geraete()                      -> [Geraet]
    suchlauf(geraet)               -> neuen Scan anstoßen
    liste(geraet)                  -> [dict] Zugangspunkte
    verbindung(geraet)             -> dict der aktuellen Verbindung ({} = keine)
    profile(geraet, ssid)          -> [Profil-ID] gespeicherter Profile
    verbinden(geraet, ssid, bssid, sicherheit, profil, passwort) -> (ok, text)
    falsches_passwort(text)        -> bool
Fehler mit Hinweis für den Nutzer: Exception Hinweis.
"""
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

SYSTEM = "Linux (NetworkManager)"
ALLE_DBM_ECHT = False   # NetworkManager liefert für fremde AP nur Prozent


class Hinweis(Exception):
    """Fehler, den der Nutzer beheben kann (Text wird angezeigt)."""


@dataclass
class Geraet:
    id: str
    name: str
    verbunden: bool


def _programm(name):
    return shutil.which(name) or next(
        (p for p in (f"/usr/sbin/{name}", f"/sbin/{name}") if os.path.exists(p)), None)


IW = _programm("iw")


def _nmcli(*argumente, timeout=10):
    try:
        r = subprocess.run(["nmcli", *argumente], capture_output=True, text=True, timeout=timeout,
                           env=dict(os.environ, LC_ALL="C"))
    except FileNotFoundError:
        raise Hinweis("nmcli nicht gefunden – NetworkManager wird benötigt.")
    except subprocess.TimeoutExpired:
        return None
    return r


def felder(zeile):
    """nmcli -t trennt mit ':' und maskiert ':' in Werten als '\\:'."""
    return [t.replace("\\:", ":").replace("\\\\", "\\") for t in re.split(r"(?<!\\):", zeile)]


_NAMEN = {}


def geraete():
    r = _nmcli("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", timeout=5)
    if r is None:
        return []
    ergebnis = []
    for z in r.stdout.splitlines():
        f = felder(z)
        if len(f) < 4 or f[1] != "wifi":
            continue
        g = f[0]
        if g not in _NAMEN:
            info = _nmcli("-g", "GENERAL.VENDOR,GENERAL.PRODUCT", "dev", "show", g, timeout=5)
            zeilen = info.stdout.splitlines() if info else []
            hersteller = (zeilen[0] if zeilen else "").replace(" Corporation", "").replace(", Inc.", "")
            produkt = zeilen[1].split(" (")[0].split(" [")[0] if len(zeilen) > 1 else ""
            _NAMEN[g] = " ".join(t for t in (hersteller, produkt) if t)
        name = f"{g} · {_NAMEN[g]}" if _NAMEN[g] else g
        verbunden = f[2] == "connected"
        if verbunden and f[3]:
            name += f"  (mit {f[3]})"
        elif f[2] == "unavailable":
            name += "  (aus)"
        ergebnis.append(Geraet(g, name, verbunden))
    return ergebnis


def suchlauf(geraet):
    _nmcli("dev", "wifi", "rescan", "ifname", geraet)


def liste(geraet):
    r = _nmcli("-t", "-f", "IN-USE,BSSID,SSID,CHAN,FREQ,RATE,SIGNAL,SECURITY",
               "dev", "wifi", "list", "ifname", geraet, "--rescan", "no")
    if r is None:
        return None
    ergebnis = []
    for z in r.stdout.splitlines():
        f = felder(z)
        if len(f) < 8:
            continue
        try:
            ergebnis.append(dict(
                verbunden=f[0] == "*", bssid=f[1].upper(), ssid=f[2], kanal=int(f[3]),
                freq=int(f[4].split()[0]), rate=f[5], prozent=int(f[6]), dbm=None,
                sicherheit=f[7].strip() or "offen"))
        except ValueError:
            continue
    return ergebnis


def _verbindung_ohne_iw(geraet):
    """Ersatz ohne iw: verbundener AP aus nmcli, echte dBm aus /proc/net/wireless."""
    r = _nmcli("-t", "-f", "IN-USE,BSSID,SSID,FREQ,RATE", "dev", "wifi", "list",
               "ifname", geraet, "--rescan", "no")
    if r is None:
        return None
    d = {}
    for z in r.stdout.splitlines():
        f = felder(z)
        if len(f) >= 5 and f[0] == "*":
            d = {"bssid": f[1].upper(), "ssid": f[2], "freq": f[3].split()[0], "rate": f[4]}
            break
    if not d:
        return {}
    try:
        with open("/proc/net/wireless") as w:
            for z in w:
                if z.strip().startswith(geraet + ":"):
                    d["dbm"] = str(int(float(z.split()[3])))
    except (OSError, ValueError, IndexError):
        pass
    return d


def verbindung(geraet):
    if not IW:
        return _verbindung_ohne_iw(geraet)
    try:
        aus = subprocess.run([IW, "dev", geraet, "link"], capture_output=True, text=True,
                             timeout=5).stdout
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
    for k in ("rx", "tx"):                       # "270.0 MBit/s MCS 15 40MHz short GI"
        if k in d:
            breite = re.search(r"(\d+)MHz", d[k])
            if breite:
                d["breite"] = breite.group(1)
            d[k] = d[k].split(" MCS")[0].split(" VHT")[0].split(" HE")[0]
    return d


def profile(geraet, ssid):
    r = _nmcli("-t", "-f", "UUID,TYPE", "con", "show", timeout=5)
    if r is None:
        return []
    uuids = []
    for z in r.stdout.splitlines():
        uuid, _, typ = z.partition(":")
        if typ != "802-11-wireless":
            continue
        s = _nmcli("-g", "802-11-wireless.ssid", "con", "show", uuid, timeout=5)
        if s and s.stdout.strip().replace("\\:", ":") == ssid:
            uuids.append(uuid)
    return uuids


def _ausfuehren(befehl):
    """nmcli ausführen; WLANSCANNER_TROCKEN=1 zeigt nur an. -> (ok, meldung)"""
    if os.environ.get("WLANSCANNER_TROCKEN"):
        print("TROCKEN:", " ".join(befehl), flush=True)
        if "add" in befehl:
            return True, "Connection 'x' (00000000-0000-0000-0000-000000000000) successfully added."
        return True, ""
    try:
        r = subprocess.run(befehl, capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr.strip() or r.stdout.strip())


def verbinden(geraet, ssid, bssid, sicherheit, profil, passwort):
    """Mit gespeichertem Profil (profil = UUID) oder neuem Profil verbinden.

    Die BSSID wird nur für diese Verbindung gewählt (nmcli ... ap), nicht im Profil
    gespeichert. Das Passwort geht über eine nur für uns lesbare Datei, nicht über
    die Befehlszeile. Ein neu angelegtes Profil wird bei Fehlschlag wieder entfernt
    und darf erst nach Erfolg automatisch verbinden.
    """
    angelegt = None
    pwdatei = None
    try:
        uuid = profil
        if not uuid:
            befehl = ["nmcli", "con", "add", "type", "wifi", "con-name", ssid,
                      "ssid", ssid, "connection.autoconnect", "no"]
            if passwort is not None:
                if "WEP" in sicherheit:
                    befehl += ["wifi-sec.key-mgmt", "none", "wifi-sec.wep-key-type", "key"]
                else:
                    sae = "WPA3" in sicherheit and "WPA2" not in sicherheit and "WPA1" not in sicherheit
                    befehl += ["wifi-sec.key-mgmt", "sae" if sae else "wpa-psk",
                               "wifi-sec.psk-flags", "0"]
            ok, text = _ausfuehren(befehl)
            if not ok and "ifname" in text:      # ältere nmcli verlangen ifname
                ok, text = _ausfuehren(befehl[:4] + ["ifname", "*"] + befehl[4:])
            if not ok:
                return False, f"Profil konnte nicht angelegt werden: {text}"
            m = re.search(r"\(([0-9a-f-]{36})\)", text)
            uuid = angelegt = m.group(1) if m else None
            if not uuid:
                return False, f"Profil angelegt, aber UUID unbekannt: {text}"
        befehl = ["nmcli", "--wait", "45", "con", "up", "uuid", uuid, "ifname", geraet]
        if bssid:
            befehl += ["ap", bssid]
        if passwort is not None:
            fd, pwdatei = tempfile.mkstemp(prefix="wlanscanner-",
                                           dir=os.environ.get("XDG_RUNTIME_DIR") or None)
            schluessel = ("802-11-wireless-security.wep-key0" if "WEP" in sicherheit
                          else "802-11-wireless-security.psk")
            with os.fdopen(fd, "w") as f:
                f.write(f"{schluessel}:{passwort}\n")
            befehl += ["passwd-file", pwdatei]
        ok, text = _ausfuehren(befehl)
        if ok:
            if angelegt:
                _ausfuehren(["nmcli", "con", "modify", "uuid", angelegt, "connection.autoconnect", "yes"])
            return True, text
        if angelegt:
            _ausfuehren(["nmcli", "con", "delete", "uuid", angelegt])
        return False, text
    finally:
        if pwdatei:
            os.unlink(pwdatei)


def falsches_passwort(text):
    return bool(re.search(r"[Ss]ecrets were required|password|802-1x supplicant|No secrets|psk", text))
