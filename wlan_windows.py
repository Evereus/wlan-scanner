"""WLAN-Zugriff unter Windows über die Native-WLAN-API (wlanapi.dll) per ctypes.

Gleiche Schnittstelle wie wlan_linux.py. Vorteil gegenüber Linux/NetworkManager:
Windows liefert für jeden Zugangspunkt echte dBm (lRssi).

Ab Windows 11 24H2 gibt Windows Suchergebnisse nur heraus, wenn die Standortfreigabe
für Desktop-Apps eingeschaltet ist (sonst ERROR_ACCESS_DENIED) -> Hinweis.

Typen bewusst mit fester Breite (c_uint32 usw.), damit die Strukturgrößen auch beim
Prüfen unter Linux stimmen (WLAN_BSS_ENTRY = 360 Byte).
"""
import ctypes
import os
import time
from ctypes import (POINTER, Structure, byref, c_int32, c_uint16, c_uint32, c_uint64, c_ubyte,
                    c_void_p, c_wchar, c_wchar_p, cast, sizeof)
from dataclasses import dataclass
from xml.sax.saxutils import escape

SYSTEM = "Windows (WLAN-API)"
ALLE_DBM_ECHT = True

DWORD = ULONG = c_uint32
LONG = c_int32
USHORT = c_uint16
UCHAR = BOOLEAN = c_ubyte
BOOL = c_int32
ENUM = c_int32
HANDLE = c_void_p

ERROR_ACCESS_DENIED = 5
ERROR_INVALID_STATE = 5023
ERROR_SERVICE_NOT_ACTIVE = 1062
ERROR_NDIS_DOT11_POWER_STATE_INVALID = 0x80342002


class Hinweis(Exception):
    """Fehler, den der Nutzer beheben kann (Text wird angezeigt)."""


@dataclass
class Geraet:
    id: str
    name: str
    verbunden: bool


# ---------------------------------------------------------------------------
# Strukturen (wlanapi.h / windot11.h)
# ---------------------------------------------------------------------------
class GUID(Structure):
    _fields_ = [("Data1", c_uint32), ("Data2", c_uint16), ("Data3", c_uint16), ("Data4", c_ubyte * 8)]

    def text(self):
        d = bytes(self.Data4)
        return "{%08X-%04X-%04X-%s-%s}" % (self.Data1, self.Data2, self.Data3, d[:2].hex().upper(),
                                            d[2:].hex().upper())


class WLAN_INTERFACE_INFO(Structure):
    _fields_ = [("InterfaceGuid", GUID), ("strInterfaceDescription", c_wchar * 256),
                ("isState", ENUM)]


class WLAN_INTERFACE_INFO_LIST(Structure):
    _fields_ = [("dwNumberOfItems", DWORD), ("dwIndex", DWORD),
                ("InterfaceInfo", WLAN_INTERFACE_INFO * 1)]


class DOT11_SSID(Structure):
    _fields_ = [("uSSIDLength", ULONG), ("ucSSID", UCHAR * 32)]

    def text(self):
        return bytes(self.ucSSID[:self.uSSIDLength]).decode("utf-8", "replace")


class WLAN_RATE_SET(Structure):
    _fields_ = [("uRateSetLength", ULONG), ("usRateSet", USHORT * 126)]


class WLAN_BSS_ENTRY(Structure):
    _fields_ = [("dot11Ssid", DOT11_SSID), ("uPhyId", ULONG), ("dot11Bssid", UCHAR * 6),
                ("dot11BssType", ENUM), ("dot11BssPhyType", ENUM), ("lRssi", LONG),
                ("uLinkQuality", ULONG), ("bInRegDomain", BOOLEAN), ("usBeaconPeriod", USHORT),
                ("ullTimestamp", c_uint64), ("ullHostTimestamp", c_uint64),
                ("usCapabilityInformation", USHORT), ("ulChCenterFrequency", ULONG),
                ("wlanRateSet", WLAN_RATE_SET), ("ulIeOffset", ULONG), ("ulIeSize", ULONG)]


class WLAN_BSS_LIST(Structure):
    _fields_ = [("dwTotalSize", DWORD), ("dwNumberOfItems", DWORD),
                ("wlanBssEntries", WLAN_BSS_ENTRY * 1)]


class WLAN_AVAILABLE_NETWORK(Structure):
    _fields_ = [("strProfileName", c_wchar * 256), ("dot11Ssid", DOT11_SSID),
                ("dot11BssType", ENUM), ("uNumberOfBssids", ULONG),
                ("bNetworkConnectable", BOOL), ("wlanNotConnectableReason", DWORD),
                ("uNumberOfPhyTypes", ULONG), ("dot11PhyTypes", ENUM * 8),
                ("bMorePhyTypes", BOOL), ("wlanSignalQuality", ULONG),
                ("bSecurityEnabled", BOOL), ("dot11DefaultAuthAlgorithm", ENUM),
                ("dot11DefaultCipherAlgorithm", ENUM), ("dwFlags", DWORD), ("dwReserved", DWORD)]


class WLAN_AVAILABLE_NETWORK_LIST(Structure):
    _fields_ = [("dwNumberOfItems", DWORD), ("dwIndex", DWORD),
                ("Network", WLAN_AVAILABLE_NETWORK * 1)]


class WLAN_ASSOCIATION_ATTRIBUTES(Structure):
    _fields_ = [("dot11Ssid", DOT11_SSID), ("dot11BssType", ENUM), ("dot11Bssid", UCHAR * 6),
                ("dot11PhyType", ENUM), ("uDot11PhyIndex", ULONG), ("wlanSignalQuality", ULONG),
                ("ulRxRate", ULONG), ("ulTxRate", ULONG)]


class WLAN_SECURITY_ATTRIBUTES(Structure):
    _fields_ = [("bSecurityEnabled", BOOL), ("bOneXEnabled", BOOL),
                ("dot11AuthAlgorithm", ENUM), ("dot11CipherAlgorithm", ENUM)]


class WLAN_CONNECTION_ATTRIBUTES(Structure):
    _fields_ = [("isState", ENUM), ("wlanConnectionMode", ENUM),
                ("strProfileName", c_wchar * 256),
                ("wlanAssociationAttributes", WLAN_ASSOCIATION_ATTRIBUTES),
                ("wlanSecurityAttributes", WLAN_SECURITY_ATTRIBUTES)]


class NDIS_OBJECT_HEADER(Structure):
    _fields_ = [("Type", UCHAR), ("Revision", UCHAR), ("Size", USHORT)]


class DOT11_BSSID_LIST(Structure):
    _fields_ = [("Header", NDIS_OBJECT_HEADER), ("uNumOfEntries", ULONG),
                ("uTotalNumOfEntries", ULONG), ("BSSIDs", (UCHAR * 6) * 1)]


class WLAN_CONNECTION_PARAMETERS(Structure):
    _fields_ = [("wlanConnectionMode", ENUM), ("strProfile", c_wchar_p),
                ("pDot11Ssid", POINTER(DOT11_SSID)), ("pDesiredBssidList", POINTER(DOT11_BSSID_LIST)),
                ("dot11BssType", ENUM), ("dwFlags", DWORD)]


# Zustände (WLAN_INTERFACE_STATE)
ZUSTAND = {0: "nicht bereit", 1: "verbunden", 2: "Ad-hoc", 3: "trennt", 4: "getrennt",
           5: "verbindet", 6: "sucht", 7: "authentifiziert"}
# DOT11_AUTH_ALGORITHM -> Anzeige (Schreibweise wie bei nmcli, die Oberfläche wertet sie aus)
AUTH = {1: "offen", 2: "WEP", 3: "WPA1 802.1X", 4: "WPA1", 5: "WPA1", 6: "WPA2 802.1X",
        7: "WPA2", 8: "WPA3 802.1X", 9: "WPA3", 10: "OWE", 11: "WPA3 802.1X"}
WLAN_AVAILABLE_NETWORK_HAS_PROFILE = 0x2
OPCODE_CURRENT_CONNECTION = 7
OPCODE_RSSI = 0x10000102


# ---------------------------------------------------------------------------
# DLL laden (nur unter Windows)
# ---------------------------------------------------------------------------
_api = None
_handle = HANDLE()


def _laden():
    global _api
    if _api is not None:
        return _api
    api = ctypes.WinDLL("wlanapi.dll")
    api.WlanOpenHandle.argtypes = [DWORD, c_void_p, POINTER(DWORD), POINTER(HANDLE)]
    api.WlanEnumInterfaces.argtypes = [HANDLE, c_void_p, POINTER(POINTER(WLAN_INTERFACE_INFO_LIST))]
    api.WlanScan.argtypes = [HANDLE, POINTER(GUID), c_void_p, c_void_p, c_void_p]
    api.WlanGetNetworkBssList.argtypes = [HANDLE, POINTER(GUID), POINTER(DOT11_SSID), ENUM, BOOL,
                                          c_void_p, POINTER(POINTER(WLAN_BSS_LIST))]
    api.WlanGetAvailableNetworkList.argtypes = [HANDLE, POINTER(GUID), DWORD, c_void_p,
                                                POINTER(POINTER(WLAN_AVAILABLE_NETWORK_LIST))]
    api.WlanQueryInterface.argtypes = [HANDLE, POINTER(GUID), ENUM, c_void_p, POINTER(DWORD),
                                       POINTER(c_void_p), POINTER(ENUM)]
    api.WlanConnect.argtypes = [HANDLE, POINTER(GUID), POINTER(WLAN_CONNECTION_PARAMETERS), c_void_p]
    api.WlanSetProfile.argtypes = [HANDLE, POINTER(GUID), DWORD, c_wchar_p, c_wchar_p, BOOL,
                                   c_void_p, POINTER(DWORD)]
    api.WlanDeleteProfile.argtypes = [HANDLE, POINTER(GUID), c_wchar_p, c_void_p]
    api.WlanFreeMemory.argtypes = [c_void_p]
    api.WlanReasonCodeToString.argtypes = [DWORD, DWORD, c_wchar_p, c_void_p]
    for f in ("WlanOpenHandle", "WlanEnumInterfaces", "WlanScan", "WlanGetNetworkBssList",
              "WlanGetAvailableNetworkList", "WlanQueryInterface", "WlanConnect", "WlanSetProfile",
              "WlanDeleteProfile", "WlanReasonCodeToString"):
        getattr(api, f).restype = DWORD
    version = DWORD()
    fehler = api.WlanOpenHandle(2, None, byref(version), byref(_handle))
    if fehler:
        _api = False
        raise Hinweis(_fehlertext(fehler, "WLAN-Dienst nicht erreichbar"))
    _api = api
    return api


def _fehlertext(code, was):
    if code == ERROR_ACCESS_DENIED:
        return ("Windows gibt die WLAN-Liste nicht heraus: Bitte die Standortfreigabe einschalten – "
                "Einstellungen → Datenschutz und Sicherheit → Standort → „Standortdienste“ und "
                "„Desktop-Apps den Zugriff auf Ihren Standort erlauben“ einschalten.")
    if code == ERROR_SERVICE_NOT_ACTIVE:
        return "Der Windows-Dienst „WLAN AutoConfig“ (WlanSvc) läuft nicht."
    if code == ERROR_NDIS_DOT11_POWER_STATE_INVALID:
        return "WLAN ist ausgeschaltet (Flugmodus oder WLAN-Schalter)."
    return f"{was} (Windows-Fehler {code})."


def _api_oder_hinweis():
    api = _laden()
    if not api:
        raise Hinweis("Die WLAN-Schnittstelle von Windows ist nicht verfügbar (WLAN AutoConfig?).")
    return api


_GUIDS = {}   # Geräte-ID (GUID-Text) -> GUID


def _guid(geraet):
    return _GUIDS.get(geraet)


def _mac(roh):
    return ":".join("%02X" % b for b in bytes(roh))


def _kanal(mhz):
    if mhz == 2484:
        return 14
    if 2400 <= mhz < 2500:
        return (mhz - 2407) // 5
    if 5925 < mhz < 7200:
        return (mhz - 5950) // 5
    if 4900 <= mhz <= 5925:
        return (mhz - 5000) // 5
    return 0


# ---------------------------------------------------------------------------
# Schnittstelle
# ---------------------------------------------------------------------------
def geraete():
    api = _api_oder_hinweis()
    zeiger = POINTER(WLAN_INTERFACE_INFO_LIST)()
    fehler = api.WlanEnumInterfaces(_handle, None, byref(zeiger))
    if fehler:
        raise Hinweis(_fehlertext(fehler, "WLAN-Geräte nicht lesbar"))
    try:
        n = zeiger.contents.dwNumberOfItems
        eintraege = cast(ctypes.addressof(zeiger.contents.InterfaceInfo), POINTER(WLAN_INTERFACE_INFO * n)).contents
        ergebnis = []
        for e in eintraege:
            gid = e.InterfaceGuid.text()
            _GUIDS[gid] = GUID.from_buffer_copy(e.InterfaceGuid)
            name = e.strInterfaceDescription
            verbunden = e.isState == 1
            if verbunden:
                ssid = (verbindung(gid) or {}).get("ssid")
                if ssid:
                    name += f"  (mit {ssid})"
            elif e.isState == 0:
                name += "  (aus)"
            ergebnis.append(Geraet(gid, name, verbunden))
        return ergebnis
    finally:
        api.WlanFreeMemory(zeiger)


def suchlauf(geraet):
    api = _api_oder_hinweis()
    g = _guid(geraet)
    if g:
        fehler = api.WlanScan(_handle, byref(g), None, None, None)
        if fehler == ERROR_ACCESS_DENIED:
            raise Hinweis(_fehlertext(fehler, ""))


_SICHERHEIT = {}   # ssid -> (anzeige, auth, cipher, profilname)


def _verfuegbare_netze(api, g):
    zeiger = POINTER(WLAN_AVAILABLE_NETWORK_LIST)()
    fehler = api.WlanGetAvailableNetworkList(_handle, byref(g), 0, None, byref(zeiger))
    if fehler:
        raise Hinweis(_fehlertext(fehler, "Netzliste nicht lesbar"))
    try:
        n = zeiger.contents.dwNumberOfItems
        netze = cast(ctypes.addressof(zeiger.contents.Network), POINTER(WLAN_AVAILABLE_NETWORK * n)).contents
        for netz in netze:
            ssid = netz.dot11Ssid.text()
            auth = netz.dot11DefaultAuthAlgorithm
            anzeige = AUTH.get(auth, f"Auth {auth}")
            if auth == 1 and netz.bSecurityEnabled:
                anzeige = "WEP"
            profil = netz.strProfileName if netz.dwFlags & WLAN_AVAILABLE_NETWORK_HAS_PROFILE else ""
            alt = _SICHERHEIT.get(ssid)
            # pro SSID kann es mehrere Einträge geben (mit/ohne Profil) – Profil bevorzugen
            if not alt or (profil and not alt[3]):
                _SICHERHEIT[ssid] = (anzeige, auth, netz.dot11DefaultCipherAlgorithm, profil)
    finally:
        api.WlanFreeMemory(zeiger)


def liste(geraet):
    api = _api_oder_hinweis()
    g = _guid(geraet)
    if not g:
        return None
    _verfuegbare_netze(api, g)
    jetzt = (verbindung(geraet) or {}).get("bssid")
    zeiger = POINTER(WLAN_BSS_LIST)()
    fehler = api.WlanGetNetworkBssList(_handle, byref(g), None, 1, False, None, byref(zeiger))
    if fehler:
        raise Hinweis(_fehlertext(fehler, "Zugangspunkte nicht lesbar"))
    try:
        n = zeiger.contents.dwNumberOfItems
        eintraege = cast(ctypes.addressof(zeiger.contents.wlanBssEntries), POINTER(WLAN_BSS_ENTRY * n)).contents
        ergebnis = []
        for e in eintraege:
            ssid = e.dot11Ssid.text()
            bssid = _mac(e.dot11Bssid)
            mhz = e.ulChCenterFrequency // 1000
            raten = [r & 0x7FFF for r in e.wlanRateSet.usRateSet[:e.wlanRateSet.uRateSetLength // 2]]
            sich = _SICHERHEIT.get(ssid, ("WEP" if e.usCapabilityInformation & 0x10 else "offen",))[0]
            ergebnis.append(dict(
                verbunden=bssid == jetzt, bssid=bssid, ssid=ssid, kanal=_kanal(mhz), freq=mhz,
                rate=f"{max(raten) // 2} Mbit/s (Basis)" if raten else "",
                prozent=e.uLinkQuality, dbm=e.lRssi, sicherheit=sich))
        _BSS_CACHE.clear()
        _BSS_CACHE.update({x["bssid"]: x for x in ergebnis})
        return ergebnis
    finally:
        api.WlanFreeMemory(zeiger)


_BSS_CACHE = {}


def verbindung(geraet):
    api = _api_oder_hinweis()
    g = _guid(geraet)
    if not g:
        return None
    groesse = DWORD()
    daten = c_void_p()
    fehler = api.WlanQueryInterface(_handle, byref(g), OPCODE_CURRENT_CONNECTION, None,
                                    byref(groesse), byref(daten), None)
    if fehler == ERROR_INVALID_STATE:
        return {}
    if fehler:
        return None
    try:
        a = cast(daten, POINTER(WLAN_CONNECTION_ATTRIBUTES)).contents
        if a.isState != 1:
            return {}
        assoz = a.wlanAssociationAttributes
        d = {"bssid": _mac(assoz.dot11Bssid), "ssid": assoz.dot11Ssid.text(),
             "profil": a.strProfileName,
             "rx": f"{assoz.ulRxRate / 1000:.0f} Mbit/s", "tx": f"{assoz.ulTxRate / 1000:.0f} Mbit/s"}
    finally:
        api.WlanFreeMemory(daten)
    rssi = c_void_p()
    if not api.WlanQueryInterface(_handle, byref(g), OPCODE_RSSI, None, byref(groesse),
                                  byref(rssi), None):
        d["dbm"] = str(cast(rssi, POINTER(LONG)).contents.value)
        api.WlanFreeMemory(rssi)
    bss = _BSS_CACHE.get(d["bssid"])
    if bss:
        d["freq"] = str(bss["freq"])
        d.setdefault("dbm", str(bss["dbm"]))
    return d


def profile(geraet, ssid):
    try:
        _verfuegbare_netze(_api_oder_hinweis(), _guid(geraet))
    except (Hinweis, TypeError):
        pass
    p = _SICHERHEIT.get(ssid, (None, None, None, ""))[3]
    return [p] if p else []


def _profil_xml(name, ssid, sicherheit, passwort):
    auth, cipher = _SICHERHEIT.get(ssid, (None, None, None))[1:3] if ssid in _SICHERHEIT else (None, None)
    ssid_hex = ssid.encode("utf-8").hex().upper()
    if passwort is None:
        authentisierung, verschl, schluessel = "open", "none", ""
    else:
        if "WEP" in sicherheit:
            authentisierung, verschl, typ = "open", "WEP", "networkKey"
        else:
            if "WPA3" in sicherheit and "WPA2" not in sicherheit and auth == 9:
                authentisierung = "WPA3SAE"
            elif "WPA1" in sicherheit:
                authentisierung = "WPAPSK"
            else:
                authentisierung = "WPA2PSK"
            verschl = "TKIP" if cipher == 2 else "AES"
            typ = "networkKey" if len(passwort) == 64 else "passPhrase"
        schluessel = (f"<sharedKey><keyType>{typ}</keyType><protected>false</protected>"
                      f"<keyMaterial>{escape(passwort)}</keyMaterial></sharedKey>")
    return (f'<?xml version="1.0"?>\n'
            f'<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
            f"<name>{escape(name)}</name>"
            f"<SSIDConfig><SSID><hex>{ssid_hex}</hex><name>{escape(ssid)}</name></SSID></SSIDConfig>"
            f"<connectionType>ESS</connectionType><connectionMode>auto</connectionMode>"
            f"<MSM><security><authEncryption><authentication>{authentisierung}</authentication>"
            f"<encryption>{verschl}</encryption><useOneX>false</useOneX></authEncryption>"
            f"{schluessel}</security></MSM></WLANProfile>")


def verbinden(geraet, ssid, bssid, sicherheit, profil, passwort):
    api = _api_oder_hinweis()
    g = _guid(geraet)
    if not g:
        return False, "Gerät nicht gefunden."
    angelegt = None
    name = profil
    if passwort is not None or not profil:
        # neues Profil anlegen bzw. Passwort im vorhandenen ersetzen
        name = profil or ssid
        grund = DWORD()
        xml = _profil_xml(name, ssid, sicherheit, passwort)
        if os.environ.get("WLANSCANNER_TROCKEN"):
            print("TROCKEN: WlanSetProfile", xml.replace(passwort or "\0", "***"), flush=True)
            return True, ""
        fehler = api.WlanSetProfile(_handle, byref(g), 0, xml, None, True, None, byref(grund))
        if fehler:
            puffer = ctypes.create_unicode_buffer(512)
            api.WlanReasonCodeToString(grund.value, 512, puffer, None)
            return False, f"Profil konnte nicht gespeichert werden: {puffer.value or fehler}"
        if not profil:
            angelegt = name
    if os.environ.get("WLANSCANNER_TROCKEN"):
        print("TROCKEN: WlanConnect", name, bssid, flush=True)
        return True, ""

    params = WLAN_CONNECTION_PARAMETERS()
    params.wlanConnectionMode = 0          # wlan_connection_mode_profile
    params.strProfile = name
    params.dot11BssType = 1                # infrastructure
    liste_ = None
    if bssid:                              # gewünschter Zugangspunkt, nur für diese Verbindung
        liste_ = DOT11_BSSID_LIST()
        liste_.Header.Type = 0x80          # NDIS_OBJECT_TYPE_DEFAULT
        liste_.Header.Revision = 1
        liste_.Header.Size = sizeof(DOT11_BSSID_LIST)
        liste_.uNumOfEntries = liste_.uTotalNumOfEntries = 1
        for i, teil in enumerate(bssid.split(":")):
            liste_.BSSIDs[0][i] = int(teil, 16)
        params.pDesiredBssidList = ctypes.pointer(liste_)
    fehler = api.WlanConnect(_handle, byref(g), byref(params), None)
    if fehler:
        if angelegt:
            api.WlanDeleteProfile(_handle, byref(g), angelegt, None)
        return False, _fehlertext(fehler, "Verbinden abgelehnt")

    # Ergebnis abwarten: verbunden mit Ziel oder nach Anmeldeversuch wieder getrennt
    beginn = time.monotonic()
    versucht = False
    while time.monotonic() - beginn < 40:
        time.sleep(0.5)
        groesse, daten = DWORD(), c_void_p()
        fehler = api.WlanQueryInterface(_handle, byref(g), OPCODE_CURRENT_CONNECTION, None,
                                        byref(groesse), byref(daten), None)
        if fehler == ERROR_INVALID_STATE:
            if versucht:
                break
            continue
        if fehler:
            continue
        try:
            a = cast(daten, POINTER(WLAN_CONNECTION_ATTRIBUTES)).contents
            zustand = a.isState
            jetzt_ssid = a.wlanAssociationAttributes.dot11Ssid.text()
            jetzt_bssid = _mac(a.wlanAssociationAttributes.dot11Bssid)
        finally:
            api.WlanFreeMemory(daten)
        if zustand in (5, 6, 7):
            versucht = True
        elif zustand == 1 and jetzt_ssid == ssid:
            vergangen = time.monotonic() - beginn
            if (bssid and jetzt_bssid == bssid) or (not bssid and (versucht or vergangen > 3)) \
                    or vergangen > 12:
                return True, ""
        elif zustand == 4 and versucht:
            break
    if angelegt:
        api.WlanDeleteProfile(_handle, byref(g), angelegt, None)
    return False, ("Anmeldung fehlgeschlagen – Windows hat die Verbindung nicht aufgebaut "
                   "(Passwort falsch oder Zugangspunkt nicht erreichbar).")


def falsches_passwort(text):
    return "Anmeldung fehlgeschlagen" in text
