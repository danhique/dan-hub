"""Heurísticas de identificação: tipo de dispositivo, sistema e fabricante.

É uma *estimativa* a partir de sinais reais coletados (serviços mDNS, SSDP,
portas, NetBIOS, nome do host, fabricante do MAC). O usuário pode corrigir o
tipo manualmente, e a correção fica travada.
"""
from __future__ import annotations

import re
from functools import lru_cache

from .netinfo import is_randomized_mac

DEVICE_TYPES = {
    "computer": "Computador", "laptop": "Notebook", "tv": "Smart TV", "tvbox": "TV Box",
    "phone": "Smartphone", "tablet": "Tablet", "router": "Roteador", "printer": "Impressora",
    "speaker": "Caixa de som", "console": "Console", "nas": "Armazenamento (NAS)",
    "camera": "Câmera", "iot": "Dispositivo inteligente", "unknown": "Desconhecido",
}


@lru_cache(maxsize=1)
def _mac_parser():
    try:
        from manuf import manuf
        return manuf.MacParser()
    except Exception:
        return None


def vendor_for_mac(mac: str | None) -> str | None:
    if not mac:
        return None
    if is_randomized_mac(mac):
        return "MAC privado (aleatório)"
    parser = _mac_parser()
    if not parser:
        return None
    try:
        return parser.get_manuf_long(mac) or parser.get_manuf(mac)
    except Exception:
        return None


_TV_BRANDS = re.compile(r"samsung|lg electronics|\blg\b|tcl|hisense|philips|sony|panasonic|semp|aoc|toshiba|vizio|sharp|roku|webos|tizen|bravia", re.I)
_TVBOX = re.compile(r"chromecast|google tv|android ?tv|mi ?box|fire ?tv|shield|tv ?box|amlogic|rockchip|allwinner|x96|mxq|h96|tx3|xiaomi.*box|roku", re.I)
_PHONE = re.compile(r"android-|iphone|galaxy|redmi|xiaomi|motorola|moto[ -]|pixel|oneplus|realme|poco|huawei|oppo|vivo|\bsm-[a-z]\d", re.I)
_TABLET = re.compile(r"ipad|tab[ -]?[as]\d|galaxy-tab|tablet|mediapad|lenovo-tab", re.I)
_LAPTOP = re.compile(r"laptop|notebook|macbook|thinkpad|ideapad|vivobook|zenbook|inspiron|latitude|aspire|pavilion|elitebook", re.I)
_PC = re.compile(r"desktop-|pc-|-pc\b|workstation|win-|windows", re.I)
_PRINTER = re.compile(r"printer|epson|hp ?(deskjet|laserjet|officejet|ink)|brother|canon|kyocera|lexmark", re.I)
_CONSOLE = re.compile(r"playstation|ps[45]|xbox|nintendo|switch", re.I)
_ROUTER = re.compile(r"router|gateway|tp-?link|archer|deco|mercusys|intelbras|huawei.*hg|zte|fritz|mikrotik|ubiquiti|unifi|openwrt|asus.*rt-|linksys|netgear|d-?link|multilaser.*re", re.I)
_SPEAKER = re.compile(r"sonos|echo|alexa|google home|nest (mini|audio|hub)|homepod|soundbar|jbl", re.I)
_CAMERA = re.compile(r"camera|ipcam|hikvision|dahua|imou|ezviz|wyze|tapo c\d", re.I)
_IOT = re.compile(r"esp[_-]?\d|espressif|tuya|shelly|sonoff|tasmota|smart ?plug|lamp|bulb|positivo casa|broadlink|ewelink|tapo p\d|xiaomi.*(plug|lamp)", re.I)


def classify(signals: dict) -> tuple[str, str | None]:
    """Retorna (tipo, sistema). ``signals`` traz: hostname, mdns (dict), ssdp (dict),
    ports (list), netbios (dict|None), vendor, mac, is_gateway."""
    services = set((signals.get("mdns") or {}).get("services", {}).keys())
    ssdp = signals.get("ssdp") or {}
    ports = set(signals.get("ports") or [])
    names = " ".join(filter(None, [
        signals.get("hostname"), (signals.get("netbios") or {}).get("name"),
        ssdp.get("friendly_name"), ssdp.get("manufacturer"), ssdp.get("model"), ssdp.get("server"),
        " ".join((signals.get("mdns") or {}).get("txt", {}).values()),
        " ".join((signals.get("mdns") or {}).get("hostnames", [])),
    ]))
    vendor = signals.get("vendor") or ""
    hay = f"{names} {vendor}"
    upnp_type = (ssdp.get("device_type") or "").lower()
    st = " ".join(ssdp.get("ssdp_st") or []).lower()

    if signals.get("is_gateway") or "internetgatewaydevice" in upnp_type or "internetgatewaydevice" in st:
        return "router", None
    if "_ipp._tcp" in services or "_printer._tcp" in services or _PRINTER.search(hay):
        return "printer", None
    if _CONSOLE.search(hay):
        return "console", None
    if _CAMERA.search(hay) or (554 in ports and not ports & {445, 3389, 22}):
        return "camera", None

    is_cast = "_googlecast._tcp" in services or 8009 in ports or "dial" in st
    is_atv = "_androidtvremote2._tcp" in services or "_androidtvremote._tcp" in services or ports & {6466, 6467}
    if is_atv or _TVBOX.search(hay):
        tv_brand = _TV_BRANDS.search(hay)
        return ("tv" if tv_brand and not _TVBOX.search(hay) else "tvbox"), "Android TV / Google TV"
    if 8060 in ports or re.search(r"roku", hay, re.I):
        return "tvbox", "Roku OS"
    if "mediarenderer" in upnp_type or "mediarenderer" in st or is_cast:
        if _SPEAKER.search(hay):
            return "speaker", None
        if _TV_BRANDS.search(hay) or ports & {8001, 8002, 3000, 3001, 1925, 1926}:
            os_name = "Tizen" if ports & {8001, 8002} or re.search(r"samsung|tizen", hay, re.I) else \
                      "webOS" if ports & {3000, 3001} or re.search(r"\blg\b|webos", hay, re.I) else None
            return "tv", os_name
        return ("tvbox" if is_cast else "tv"), None
    if _SPEAKER.search(hay) or "_spotify-connect._tcp" in services and not ports & {445, 22}:
        return "speaker", None

    if "_adb-tls-connect._tcp" in services or "_adb-tls-pairing._tcp" in services:
        return ("tablet" if _TABLET.search(hay) else "phone"), "Android"
    if 62078 in ports or "_companion-link._tcp" in services and re.search(r"iphone|ipad", hay, re.I):
        return ("tablet" if re.search(r"ipad", hay, re.I) else "phone"), "iOS / iPadOS"
    if _TABLET.search(hay):
        return "tablet", None
    if _PHONE.search(hay):
        return "phone", "Android" if re.search(r"android|galaxy|redmi|moto|pixel|xiaomi", hay, re.I) else None
    if 5555 in ports:
        return "tvbox", "Android (ADB aberto)"

    is_windows = bool(signals.get("netbios")) or 3389 in ports or (445 in ports and 139 in ports)
    if is_windows or "_workstation._tcp" in services or "_smb._tcp" in services or "_ssh._tcp" in services or 22 in ports:
        os_name = "Windows" if is_windows else ("macOS" if re.search(r"apple|mac", hay, re.I) else "Linux / Unix")
        if re.search(r"synology|qnap|nas|truenas|diskstation", hay, re.I):
            return "nas", os_name
        return ("laptop" if _LAPTOP.search(hay) else "computer"), os_name
    if _ROUTER.search(hay):
        return "router", None
    if _IOT.search(hay) or "_hap._tcp" in services:
        return "iot", None
    if _LAPTOP.search(hay):
        return "laptop", None
    if _PC.search(hay):
        return "computer", None
    if is_randomized_mac(signals.get("mac")):
        return "phone", None  # MAC aleatório é típico de celulares/tablets modernos
    return "unknown", None


def best_name(signals: dict) -> str | None:
    ssdp = signals.get("ssdp") or {}
    txt = (signals.get("mdns") or {}).get("txt", {})
    for key, val in txt.items():
        if key.endswith(":fn"):
            return val
    for cand in (ssdp.get("friendly_name"), (signals.get("netbios") or {}).get("name"), signals.get("hostname")):
        if cand:
            return cand
    hostnames = (signals.get("mdns") or {}).get("hostnames") or []
    return next(iter(hostnames), None)


def model_from(signals: dict) -> str | None:
    ssdp = signals.get("ssdp") or {}
    txt = (signals.get("mdns") or {}).get("txt", {})
    for key, val in txt.items():
        if key.endswith(":md") or key.endswith(":model") or key.endswith(":am"):
            return val
    return ssdp.get("model")
