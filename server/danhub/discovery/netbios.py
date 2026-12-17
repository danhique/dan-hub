"""Consulta NetBIOS (NBSTAT, UDP 137): nome de computadores Windows e
alguns NAS/Samba. Envia uma consulta a cada IP vivo por um único socket."""
from __future__ import annotations

import asyncio
import random
import socket
import struct
import time


def _encode_name(name: bytes) -> bytes:
    name = name.ljust(16, b"\x00")
    encoded = b"".join(bytes([0x41 + (c >> 4), 0x41 + (c & 0x0F)]) for c in name)
    return b"\x20" + encoded + b"\x00"


def _query(txid: int) -> bytes:
    header = struct.pack(">HHHHHH", txid, 0x0000, 1, 0, 0, 0)
    return header + _encode_name(b"*") + struct.pack(">HH", 0x0021, 0x0001)


def _parse(data: bytes) -> dict | None:
    try:
        offset = 12 + 34 + 2 + 2 + 4 + 2  # cabeçalho + nome + tipo/classe/ttl/rdlength
        count = data[offset]
        offset += 1
        names, workgroup = [], None
        for _ in range(count):
            raw = data[offset:offset + 15].decode("ascii", "replace").strip()
            suffix = data[offset + 15]
            flags = struct.unpack(">H", data[offset + 16:offset + 18])[0]
            offset += 18
            group = bool(flags & 0x8000)
            if suffix == 0x00 and not group:
                names.append(raw)
            elif suffix == 0x00 and group:
                workgroup = raw
        mac = data[offset:offset + 6]
        mac_str = ":".join(f"{b:02x}" for b in mac) if len(mac) == 6 and any(mac) else None
        if not names:
            return None
        return {"name": names[0], "workgroup": workgroup, "mac": mac_str}
    except (IndexError, struct.error):
        return None


def _scan_blocking(ips: list[str], timeout: float) -> dict[str, dict]:
    results: dict[str, dict] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    try:
        for ip in ips:
            try:
                sock.sendto(_query(random.randint(1, 0xFFFF)), (ip, 137))
            except OSError:
                pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, (ip, _) = sock.recvfrom(2048)
            except BlockingIOError:
                time.sleep(0.05)
                continue
            except OSError:
                time.sleep(0.05)  # ICMP port unreachable no Windows gera erro no recv
                continue
            parsed = _parse(data)
            if parsed:
                results[ip] = parsed
    finally:
        sock.close()
    return results


async def netbios_scan(ips: list[str], timeout: float = 1.5) -> dict[str, dict]:
    if not ips:
        return {}
    return await asyncio.get_running_loop().run_in_executor(None, _scan_blocking, ips, timeout)
