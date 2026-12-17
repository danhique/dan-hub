"""Descoberta SSDP/UPnP: TVs, TV Boxes (DIAL), renderizadores DLNA, roteadores,
consoles e caixas de som. Busca a descrição XML de cada dispositivo para obter
nome amigável, fabricante e modelo."""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

SSDP_ADDR = ("239.255.255.250", 1900)
SEARCH_TARGETS = [
    "ssdp:all",
    "urn:dial-multiscreen-org:service:dial:1",
    "urn:schemas-upnp-org:device:MediaRenderer:1",
]


def _msearch(st: str) -> bytes:
    return (
        "M-SEARCH * HTTP/1.1\r\n"
        f"HOST: {SSDP_ADDR[0]}:{SSDP_ADDR[1]}\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        f"ST: {st}\r\n"
        "USER-AGENT: DanHub/0.1 UPnP/1.1\r\n\r\n"
    ).encode()


def _parse_headers(data: bytes) -> dict[str, str]:
    headers = {}
    for line in data.decode("utf-8", "replace").split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return headers


def _search_blocking(timeout: float, bind_ip: str | None) -> dict[str, dict]:
    found: dict[str, dict] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    if bind_ip:
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(bind_ip))
        except OSError:
            pass
    sock.settimeout(0.3)
    try:
        for st in SEARCH_TARGETS:
            try:
                sock.sendto(_msearch(st), SSDP_ADDR)
            except OSError:
                return found
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, (ip, _) = sock.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                break
            h = _parse_headers(data)
            entry = found.setdefault(ip, {"locations": set(), "st": set(), "server": None})
            if h.get("location"):
                entry["locations"].add(h["location"])
            if h.get("st"):
                entry["st"].add(h["st"])
            entry["server"] = entry["server"] or h.get("server")
    finally:
        sock.close()
    return found


def _fetch_description(url: str, expected_ip: str) -> dict | None:
    host = urlparse(url).hostname or ""
    try:
        # Só busca descrições na própria LAN e no IP que respondeu (evita SSRF por respostas forjadas)
        if host != expected_ip or not ipaddress.ip_address(host).is_private:
            return None
        with urllib.request.urlopen(url, timeout=3) as resp:  # noqa: S310 (URL validada acima)
            body = resp.read(256 * 1024)
        root = ET.fromstring(body)
    except Exception:
        return None
    ns = {"u": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
    dev = root.find("u:device", ns) if ns else root.find("device")
    if dev is None:
        return None

    def text(tag: str) -> str | None:
        el = dev.find(f"u:{tag}", ns) if ns else dev.find(tag)
        return el.text.strip() if el is not None and el.text else None

    services = []
    for svc in dev.iter(f"{{{ns['u']}}}serviceType" if ns else "serviceType"):
        if svc.text:
            services.append(svc.text.strip())
    return {
        "friendly_name": text("friendlyName"),
        "manufacturer": text("manufacturer"),
        "model": " ".join(filter(None, [text("modelName"), text("modelNumber")])) or None,
        "device_type": text("deviceType"),
        "upnp_services": services[:30],
    }


async def ssdp_discover(timeout: float = 3.0, bind_ip: str | None = None) -> dict[str, dict]:
    loop = asyncio.get_running_loop()
    raw = await loop.run_in_executor(None, _search_blocking, timeout, bind_ip)
    results: dict[str, dict] = {}

    async def describe(ip: str, entry: dict) -> None:
        info: dict = {"ssdp_st": sorted(entry["st"])[:20], "server": entry["server"]}
        for loc in list(entry["locations"])[:3]:
            desc = await loop.run_in_executor(None, _fetch_description, loc, ip)
            if desc:
                for k, v in desc.items():
                    if v and not info.get(k):
                        info[k] = v
        results[ip] = info

    await asyncio.gather(*(describe(ip, e) for ip, e in raw.items()))
    return results
