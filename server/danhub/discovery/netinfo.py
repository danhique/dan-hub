"""Informações da rede local do próprio servidor: interfaces, sub-redes, gateway."""
from __future__ import annotations

import ipaddress
import platform
import re
import socket
import subprocess
from dataclasses import dataclass

import psutil

IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"

# Interfaces virtuais que geram ruído (Docker, VPNs, Hyper-V, WSL...)
_VIRTUAL = re.compile(r"(docker|br-|veth|virbr|vmnet|vbox|hyper-v|vethernet|wsl|tailscale|zt|tun|tap|utun|lo$|loopback)", re.I)


@dataclass
class LocalInterface:
    name: str
    ip: str
    network: ipaddress.IPv4Network
    mac: str | None


def local_interfaces(include_virtual: bool = False) -> list[LocalInterface]:
    out: list[LocalInterface] = []
    stats = psutil.net_if_stats()
    for name, addrs in psutil.net_if_addrs().items():
        if not include_virtual and _VIRTUAL.search(name):
            continue
        if name in stats and not stats[name].isup:
            continue
        mac = next((a.address for a in addrs if a.family == psutil.AF_LINK and a.address), None)
        for a in addrs:
            if a.family != socket.AF_INET or not a.netmask:
                continue
            ip = ipaddress.ip_address(a.address)
            if ip.is_loopback or ip.is_link_local or not ip.is_private:
                continue
            net = ipaddress.ip_network(f"{a.address}/{a.netmask}", strict=False)
            out.append(LocalInterface(name, a.address, net, normalize_mac(mac) if mac else None))
    return out


def scan_networks(configured: list[str], max_hosts: int) -> list[ipaddress.IPv4Network]:
    """Sub-redes a varrer. Redes maiores que ``max_hosts`` são reduzidas a /24
    em torno do IP do servidor para não inundar a rede."""
    if configured:
        return [ipaddress.ip_network(n, strict=False) for n in configured]
    nets: list[ipaddress.IPv4Network] = []
    for iface in local_interfaces():
        net = iface.network
        if net.num_addresses > max_hosts:
            net = ipaddress.ip_network(f"{iface.ip}/24", strict=False)
        if net not in nets:
            nets.append(net)
    return nets


def default_gateway() -> str | None:
    try:
        if IS_WINDOWS:
            out = subprocess.run(["route", "print", "-4", "0.0.0.0"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)", out, re.M)
            return m.group(1) if m else None
        if IS_MAC:
            out = subprocess.run(["route", "-n", "get", "default"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r"gateway:\s*(\S+)", out)
            return m.group(1) if m else None
        with open("/proc/net/route") as fh:
            for line in fh.readlines()[1:]:
                parts = line.split()
                if parts[1] == "00000000" and int(parts[3], 16) & 2:
                    return socket.inet_ntoa(bytes.fromhex(parts[2])[::-1])
    except Exception:
        return None
    return None


def normalize_mac(mac: str) -> str | None:
    hexchars = re.sub(r"[^0-9a-fA-F]", "", mac or "")
    if len(hexchars) != 12 or hexchars in ("000000000000", "ffffffffffff"):
        return None
    return ":".join(hexchars[i:i + 2] for i in range(0, 12, 2)).lower()


def is_randomized_mac(mac: str | None) -> bool:
    """Bit 'localmente administrado': celulares modernos usam MAC aleatório por rede."""
    if not mac:
        return False
    return bool(int(mac[:2], 16) & 0x02)


def hub_hostname() -> str:
    return socket.gethostname()
