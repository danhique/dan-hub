"""Leitura da tabela ARP do sistema operacional (IP → MAC)."""
from __future__ import annotations

import re
import subprocess

from .netinfo import IS_MAC, IS_WINDOWS, normalize_mac


def read_arp_table() -> dict[str, str]:
    """Retorna {ip: mac} para entradas completas da tabela ARP/neighbor."""
    table: dict[str, str] = {}
    try:
        if IS_WINDOWS:
            out = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=10,
                                 creationflags=0x08000000).stdout
            for ip, mac in re.findall(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})", out):
                if (m := normalize_mac(mac)):
                    table[ip] = m
        elif IS_MAC:
            out = subprocess.run(["arp", "-an"], capture_output=True, text=True, timeout=10).stdout
            for ip, mac in re.findall(r"\((\d+\.\d+\.\d+\.\d+)\) at ([0-9a-fA-F:]+)", out):
                parts = mac.split(":")
                if len(parts) == 6 and (m := normalize_mac("".join(p.zfill(2) for p in parts))):
                    table[ip] = m
        else:
            try:
                out = subprocess.run(["ip", "-4", "neigh"], capture_output=True, text=True, timeout=10).stdout
                for line in out.splitlines():
                    m = re.match(r"(\d+\.\d+\.\d+\.\d+) .*lladdr ([0-9a-f:]{17}) (\w+)", line)
                    if m and m.group(3) not in ("FAILED", "INCOMPLETE") and (mac := normalize_mac(m.group(2))):
                        table[m.group(1)] = mac
            except FileNotFoundError:
                pass
            with open("/proc/net/arp") as fh:
                for line in fh.readlines()[1:]:
                    parts = line.split()
                    if len(parts) >= 4 and parts[2] != "0x0" and (mac := normalize_mac(parts[3])):
                        table.setdefault(parts[0], mac)
    except Exception:
        pass
    return table
