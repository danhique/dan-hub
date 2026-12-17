"""Métricas do próprio servidor Dan Hub (para a seção Monitoramento)."""
from __future__ import annotations

import asyncio
import platform
import time
from collections import deque

import psutil

from .events import bus


class HubMetrics:
    def __init__(self) -> None:
        self.current: dict = {}
        self.history: deque = deque(maxlen=180)
        self._last_net = None
        self._task: asyncio.Task | None = None

    def sample(self) -> dict:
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
            if part.fstype in ("squashfs", "tmpfs", "overlay") or "loop" in part.device:
                continue
            try:
                u = psutil.disk_usage(part.mountpoint)
            except (PermissionError, OSError):
                continue
            disks.append({"mount": part.mountpoint, "total": u.total, "used": u.used, "percent": u.percent})
        temps = None
        if hasattr(psutil, "sensors_temperatures"):
            try:
                raw = psutil.sensors_temperatures() or {}
                temps = [{"label": f"{k} {e.label}".strip(), "current": e.current}
                         for k, entries in raw.items() for e in entries[:4]][:8] or None
            except Exception:
                temps = None
        data = {
            "ts": t, "cpu": psutil.cpu_percent(interval=None), "cpu_count": psutil.cpu_count(),
            "mem_total": vm.total, "mem_used": vm.used, "mem_percent": vm.percent,
            "disks": disks[:6], "net_rx_rate": rx, "net_tx_rate": tx,
            "boot_time": psutil.boot_time(), "temperatures": temps,
            "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(),
                         "python": platform.python_version()},
        }
        self.current = data
        self.history.append({k: data[k] for k in ("ts", "cpu", "mem_percent", "net_rx_rate", "net_tx_rate")})
        return data

    async def _loop(self) -> None:
        psutil.cpu_percent(interval=None)
        while True:
            await asyncio.sleep(5)
            data = await asyncio.to_thread(self.sample)
            await bus.broadcast({"type": "hub.metrics", "metrics": data})

    def start(self) -> None:
        self.sample()
        self._task = asyncio.create_task(self._loop())


hub_metrics = HubMetrics()
