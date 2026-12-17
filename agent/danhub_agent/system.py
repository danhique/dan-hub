"""Coleta de informações e métricas do computador (psutil + utilitários do SO)."""
from __future__ import annotations

import platform
import re
import socket
import subprocess
import time

import psutil

IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def platform_info() -> dict:
    battery = None
    try:
        b = psutil.sensors_battery()
        battery = b is not None
    except Exception:
        battery = False
    return {
        "system": platform.system(), "release": platform.release(), "version": platform.version()[:80],
        "machine": platform.machine(), "processor": (platform.processor() or "")[:80],
        "cpu_count": psutil.cpu_count(), "mem_total": psutil.virtual_memory().total, "battery": battery,
    }


def addresses() -> tuple[list[str], list[str]]:
    macs, ips = [], []
    for name, addrs in psutil.net_if_addrs().items():
        for a in addrs:
            if a.family == psutil.AF_LINK and a.address and a.address not in ("00:00:00:00:00:00", "00-00-00-00-00-00"):
                macs.append(a.address)
            elif a.family == socket.AF_INET and not a.address.startswith("127."):
                ips.append(a.address)
    return macs, ips


def wifi_signal() -> dict | None:
    """Sinal do Wi‑Fi deste computador (o roteador não expõe o dos outros sem API própria)."""
    try:
        if IS_WINDOWS:
            out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True,
                                 timeout=5, creationflags=NO_WINDOW).stdout
            sig = re.search(r"^\s*(?:Signal|Sinal)\s*:\s*(\d+)%", out, re.M)
            ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.M)
            rate = re.search(r"^\s*(?:Receive rate|Taxa de recep\S+)\s*\(Mbps\)\s*:\s*([\d.,]+)", out, re.M)
            if sig:
                return {"percent": int(sig.group(1)), "ssid": ssid.group(1).strip() if ssid else None,
                        "rate_mbps": rate.group(1) if rate else None}
        elif not IS_MAC:
            with open("/proc/net/wireless") as fh:
                lines = fh.readlines()[2:]
            if lines:
                parts = lines[0].split()
                dbm = float(parts[3].rstrip("."))
                percent = max(0, min(100, int(2 * (dbm + 100))))
                ssid = None
                try:
                    ssid = subprocess.run(["iwgetid", "-r"], capture_output=True, text=True, timeout=3).stdout.strip() or None
                except FileNotFoundError:
                    pass
                return {"percent": percent, "dbm": dbm, "ssid": ssid}
    except Exception:
        return None
    return None


def temperatures() -> list[dict] | None:
    if not hasattr(psutil, "sensors_temperatures"):
        return None  # Windows: psutil não lê sensores (exigiria WMI como administrador)
    try:
        raw = psutil.sensors_temperatures() or {}
    except Exception:
        return None
    out = [{"label": f"{k} {e.label}".strip(), "current": e.current, "high": e.high}
           for k, entries in raw.items() for e in entries[:4]]
    return out[:10] or None


class MetricsCollector:
    def __init__(self) -> None:
        self._last_net = None
        psutil.cpu_percent(interval=None)

    def collect(self) -> dict:
        t = time.time()
        net = psutil.net_io_counters()
        rx = tx = 0.0
        if self._last_net:
            dt = max(t - self._last_net[0], 0.001)
            rx = (net.bytes_recv - self._last_net[1]) / dt
            tx = (net.bytes_sent - self._last_net[2]) / dt
        self._last_net = (t, net.bytes_recv, net.bytes_sent)
        vm = psutil.virtual_memory()
        disks = []
        for part in psutil.disk_partitions(all=False):
            if part.fstype in ("squashfs", "tmpfs", "overlay") or "loop" in part.device or "cdrom" in part.opts:
                continue
            try:
                u = psutil.disk_usage(part.mountpoint)
            except (PermissionError, OSError):
                continue
            disks.append({"mount": part.mountpoint, "total": u.total, "used": u.used, "percent": u.percent})
        battery = None
        try:
            b = psutil.sensors_battery()
            if b:
                battery = {"percent": round(b.percent), "plugged": b.power_plugged}
        except Exception:
            pass
        _, ips = addresses()
        return {
            "cpu": psutil.cpu_percent(interval=None), "cpu_count": psutil.cpu_count(),
            "cpu_freq": round(psutil.cpu_freq().current) if psutil.cpu_freq() else None,
            "mem_total": vm.total, "mem_used": vm.used, "mem_percent": vm.percent,
            "disks": disks[:8], "net_rx_rate": rx, "net_tx_rate": tx,
            "net_rx_total": net.bytes_recv, "net_tx_total": net.bytes_sent,
            "boot_time": psutil.boot_time(), "temperatures": temperatures(), "battery": battery,
            "wifi": wifi_signal(), "ips": ips, "process_count": len(psutil.pids()),
            "users": [u.name for u in psutil.users()][:5],
        }


def processes(limit: int = 40) -> dict:
    procs = []
    for p in psutil.process_iter(["pid", "name", "username", "memory_info", "cpu_percent", "status"]):
        try:
            info = p.info
            procs.append({"pid": info["pid"], "name": info["name"], "user": (info.get("username") or "")[-30:],
                          "cpu": info.get("cpu_percent") or 0.0,
                          "mem": info["memory_info"].rss if info.get("memory_info") else 0,
                          "status": info.get("status")})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda x: (x["cpu"], x["mem"]), reverse=True)
    return {"total": len(procs), "processes": procs[:limit]}
