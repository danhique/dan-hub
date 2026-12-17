"""Descoberta mDNS/Bonjour contínua (zeroconf).

Fica escutando em segundo plano. Identifica Chromecast/Google TV, Android TV
Remote, AirPlay, impressoras, SMB, SSH, depuração ADB sem fio, etc.
"""
from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger("danhub.mdns")

SERVICE_TYPES = [
    "_googlecast._tcp.local.",
    "_androidtvremote2._tcp.local.",
    "_androidtvremote._tcp.local.",
    "_adb-tls-connect._tcp.local.",
    "_adb-tls-pairing._tcp.local.",
    "_adb._tcp.local.",
    "_airplay._tcp.local.",
    "_raop._tcp.local.",
    "_companion-link._tcp.local.",
    "_spotify-connect._tcp.local.",
    "_workstation._tcp.local.",
    "_smb._tcp.local.",
    "_ssh._tcp.local.",
    "_sftp-ssh._tcp.local.",
    "_rfb._tcp.local.",
    "_http._tcp.local.",
    "_ipp._tcp.local.",
    "_printer._tcp.local.",
    "_hap._tcp.local.",
    "_device-info._tcp.local.",
    "_amzn-wplay._tcp.local.",
    "_nvstream._tcp.local.",
    "_danhub._tcp.local.",
]


class MdnsWatcher:
    def __init__(self) -> None:
        self.by_ip: dict[str, dict] = {}
        self._azc = None
        self._browsers = []
        self._known_types: set[str] = set(SERVICE_TYPES)
        self._pending: set[asyncio.Task] = set()
        self.available = False

    async def start(self) -> None:
        try:
            from zeroconf import IPVersion
            from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf
        except ImportError:
            log.warning("zeroconf não instalado: mDNS desativado")
            return
        try:
            self._azc = AsyncZeroconf(ip_version=IPVersion.V4Only)
            self._browsers.append(AsyncServiceBrowser(self._azc.zeroconf, list(SERVICE_TYPES),
                                                      handlers=[self._on_change]))
            self._browsers.append(AsyncServiceBrowser(self._azc.zeroconf, "_services._dns-sd._udp.local.",
                                                      handlers=[self._on_type]))
            self.available = True
        except Exception as exc:  # porta 5353 ocupada, sem multicast, etc.
            log.warning("mDNS indisponível: %s", exc)

    async def stop(self) -> None:
        for b in self._browsers:
            try:
                await b.async_cancel()
            except Exception:
                pass
        if self._azc:
            await self._azc.async_close()

    async def register_hub(self, port: int, ip: str, name: str) -> None:
        """Anuncia o próprio Dan Hub para que agentes o encontrem sem digitar IP."""
        if not self._azc:
            return
        import socket
        from zeroconf.asyncio import AsyncServiceInfo
        info = AsyncServiceInfo(
            "_danhub._tcp.local.", f"Dan Hub ({name})._danhub._tcp.local.",
            addresses=[socket.inet_aton(ip)], port=port, properties={"v": "1", "path": "/"},
        )
        try:
            await self._azc.async_register_service(info)
        except Exception as exc:
            log.warning("Falha ao anunciar Dan Hub via mDNS: %s", exc)

    # ---------------------------------------------------------------- handlers
    def _on_type(self, zeroconf, service_type, name, state_change) -> None:
        from zeroconf.asyncio import AsyncServiceBrowser
        if name in self._known_types or not name.endswith("._tcp.local."):
            return
        self._known_types.add(name)
        try:
            self._browsers.append(AsyncServiceBrowser(zeroconf, name, handlers=[self._on_change]))
        except Exception:
            pass

    def _on_change(self, zeroconf, service_type, name, state_change) -> None:
        from zeroconf import ServiceStateChange
        if state_change is ServiceStateChange.Removed:
            return
        task = asyncio.ensure_future(self._resolve(zeroconf, service_type, name))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _resolve(self, zeroconf, service_type: str, name: str) -> None:
        from zeroconf.asyncio import AsyncServiceInfo
        info = AsyncServiceInfo(service_type, name)
        if not await info.async_request(zeroconf, 3000):
            return
        props = {}
        for k, v in (info.properties or {}).items():
            try:
                props[k.decode()] = v.decode() if isinstance(v, bytes) else v
            except Exception:
                continue
        instance = name[: -len(service_type) - 1] if name.endswith(service_type) else name
        for ip in info.parsed_addresses():
            if ":" in ip:
                continue
            entry = self.by_ip.setdefault(ip, {"services": {}, "hostnames": set(), "txt": {}, "updated": 0})
            stype = service_type.replace(".local.", "")
            entry["services"][stype] = {"name": instance, "port": info.port}
            if info.server:
                entry["hostnames"].add(info.server.rstrip(".").removesuffix(".local"))
            # Campos úteis de TXT (nome amigável, modelo)
            for key in ("fn", "md", "model", "am", "ty", "manufacturer"):
                if props.get(key) and isinstance(props[key], str):
                    entry["txt"][f"{stype}:{key}"] = props[key][:120]
            entry["updated"] = time.time()

    def snapshot(self, max_age: float = 900) -> dict[str, dict]:
        cutoff = time.time() - max_age
        return {ip: e for ip, e in self.by_ip.items() if e["updated"] >= cutoff}
