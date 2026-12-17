"""Orquestrador da descoberta de rede.

Ciclo de varredura:
 1. Sub-redes locais (ou as configuradas) → lista de IPs candidatos
    (+ IPs cadastrados manualmente + IPs anunciados via mDNS).
 2. Presença: ping ICMP e, se bloqueado, sondas TCP (RST também prova presença).
 3. Tabela ARP → MAC; fabricante pelo prefixo OUI (se o pacote ``manuf`` existir).
 4. NetBIOS, DNS reverso, SSDP/UPnP (+ XML de descrição) e mDNS contínuo.
 5. Portas conhecidas (só em dispositivos novos ou a cada 15 min).
 6. Classificação heurística, gravação, eventos de entrada/saída.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import platform
import time

from .. import devices
from ..config import settings
from ..events import bus
from ..db import get_db, now
from .arp import read_arp_table
from .classify import best_name, classify, model_from, vendor_for_mac
from .mdns import MdnsWatcher
from .netbios import netbios_scan
from .netinfo import default_gateway, hub_hostname, local_interfaces, scan_networks
from .probe import is_alive, open_ports, reverse_dns
from .ssdp import ssdp_discover

log = logging.getLogger("danhub.scanner")

PORT_RESCAN = 900


class Scanner:
    def __init__(self) -> None:
        self.mdns = MdnsWatcher()
        self.running = False
        self.last_scan: float | None = None
        self.last_duration: float | None = None
        self.last_error: str | None = None
        self.networks: list[str] = []
        self.progress: dict = {}
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._lock = asyncio.Lock()
        self._ports_checked: dict[str, float] = {}

    # ------------------------------------------------------------------ ciclo
    async def start(self) -> None:
        await self.mdns.start()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self.mdns.stop()

    def trigger(self) -> None:
        self._wake.set()

    async def _loop(self) -> None:
        await asyncio.sleep(1)
        while True:
            try:
                await self.scan_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)
                log.exception("Falha na varredura")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=settings.scan_interval)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    def status(self) -> dict:
        return {
            "running": self.running, "last_scan": self.last_scan, "last_duration": self.last_duration,
            "last_error": self.last_error, "networks": self.networks, "progress": self.progress,
            "interval": settings.scan_interval, "mdns": self.mdns.available,
            "methods": ["ICMP", "TCP", "ARP", "NetBIOS", "DNS reverso", "SSDP/UPnP"]
                       + (["mDNS/Bonjour"] if self.mdns.available else []),
        }

    async def _set_progress(self, stage: str, done: int = 0, total: int = 0) -> None:
        self.progress = {"stage": stage, "done": done, "total": total}
        await bus.broadcast({"type": "scan.status", "status": self.status()})

    # ------------------------------------------------------------------ varredura
    async def scan_once(self) -> None:
        if self._lock.locked():
            return
        async with self._lock:
            self.running = True
            started = time.time()
            try:
                await self._scan()
                self.last_error = None
            finally:
                self.running = False
                self.last_scan = time.time()
                self.last_duration = round(self.last_scan - started, 1)
                self.progress = {}
                await bus.broadcast({"type": "scan.status", "status": self.status()})

    async def _scan(self) -> None:
        nets = scan_networks(settings.subnets, settings.max_hosts_per_subnet)
        self.networks = [str(n) for n in nets]
        local_ips = {i.ip for i in local_interfaces(include_virtual=True)}
        gateway = default_gateway()

        candidates: set[str] = set()
        for net in nets:
            hosts = list(net.hosts()) if net.num_addresses > 2 else list(net)
            candidates.update(str(h) for h in hosts[: settings.max_hosts_per_subnet])
        manual = [d["ip"] for d in get_db().all("SELECT ip FROM devices WHERE manual=1 AND ip IS NOT NULL")]
        mdns_snapshot = self.mdns.snapshot(max_age=max(settings.offline_after * 2, 300))
        candidates.update(manual)
        candidates.update(ip for ip in mdns_snapshot if _private(ip))
        candidates -= local_ips

        # 1) Presença
        alive: set[str] = set()
        method: dict[str, str] = {}
        sem = asyncio.Semaphore(64 if platform.system() != "Windows" else 32)
        done = 0
        total = len(candidates)
        await self._set_progress("presença", 0, total)

        async def check(ip: str) -> None:
            nonlocal done
            async with sem:
                m = await is_alive(ip)
                if m:
                    alive.add(ip)
                    method[ip] = m
            done += 1
            if done % 32 == 0:
                await self._set_progress("presença", done, total)

        await asyncio.gather(*(check(ip) for ip in candidates))
        # mDNS recente também conta como presença (celulares bloqueiam ping)
        recent_mdns = {ip for ip, e in self.mdns.snapshot(max_age=settings.offline_after).items() if _private(ip)}
        alive |= recent_mdns - local_ips

        # 2) Enriquecimento
        await self._set_progress("identificação", 0, len(alive))
        arp = read_arp_table()
        # Presença só por TCP precisa de confirmação: na sub-rede local, o host tem de
        # aparecer na tabela ARP; fora dela, só vale porta realmente aberta.
        for ip, m in list(method.items()):
            local = any(ipaddress.ip_address(ip) in n for n in nets)
            if m.startswith("tcp") and ((local and ip not in arp) or (not local and m == "tcp-rst")):
                alive.discard(ip)
        bind_ip = next(iter(i.ip for i in local_interfaces()), None)
        netbios, ssdp = await asyncio.gather(netbios_scan(sorted(alive)), ssdp_discover(3.0, bind_ip))
        alive |= {ip for ip in ssdp if _private(ip) and ip not in local_ips}

        rdns = dict(zip(sorted(alive), await asyncio.gather(*(reverse_dns(ip) for ip in sorted(alive)))))
        t = time.time()
        need_ports = [ip for ip in alive if t - self._ports_checked.get(ip, 0) > PORT_RESCAN]
        port_results = await asyncio.gather(*(open_ports(ip, settings.probe_ports) for ip in need_ports))
        ports_now = dict(zip(need_ports, port_results))
        for ip in need_ports:
            self._ports_checked[ip] = t

        seen_ids: set[str] = set()
        for ip in sorted(alive, key=lambda s: ipaddress.ip_address(s)):
            nb = netbios.get(ip)
            mac = arp.get(ip) or (nb or {}).get("mac")
            signals = {
                "ip": ip, "mac": mac, "hostname": rdns.get(ip), "netbios": nb,
                "mdns": _jsonable_mdns(mdns_snapshot.get(ip)), "ssdp": ssdp.get(ip),
                "is_gateway": ip == gateway,
            }
            dev_id = await self._upsert(signals, ports_now.get(ip))
            seen_ids.add(dev_id)

        await self._upsert_self(local_ips, nets)
        await self._mark_offline()

    async def _upsert(self, s: dict, ports: list[int] | None) -> str:
        dev = devices.find(mac=s["mac"], ip=s["ip"])
        vendor = vendor_for_mac(s["mac"]) if s["mac"] else None
        services = sorted((s["mdns"] or {}).get("services", {}).keys())
        if s["ssdp"]:
            services.append("ssdp/upnp")
            if any("dial" in x for x in s["ssdp"].get("ssdp_st", [])):
                services.append("dial")
        if s["netbios"]:
            services.append("netbios")
        sources = ["rede"] + (["mDNS"] if s["mdns"] else []) + (["SSDP"] if s["ssdp"] else []) \
            + (["NetBIOS"] if s["netbios"] else [])

        info: dict = dict(dev.get("info") or {}) if dev else {}
        if s["mdns"]:
            info["mdns"] = s["mdns"]
        if s["ssdp"]:
            info["ssdp"] = s["ssdp"]
        if s["netbios"]:
            info["netbios"] = s["netbios"]
        if s["is_gateway"]:
            info["is_gateway"] = True

        if ports is None:
            ports = (dev or {}).get("open_ports") or []
        s["ports"] = ports
        s["vendor"] = vendor or (dev or {}).get("vendor")
        dtype, os_name = classify(s)
        name = best_name(s)
        model = model_from(s)

        if dev is None:
            dev = devices.create(
                mac=s["mac"], ip=s["ip"], hostname=name, vendor=s["vendor"], model=model,
                device_type=dtype, os=os_name, online=1, sources=sources, services=services,
                open_ports=ports, info=info,
            )
            await bus.emit("device.new", f"Novo dispositivo na rede: {devices.display_name(dev)} ({s['ip']})",
                           category="device", device_id=dev["id"], data={"ip": s["ip"], "mac": s["mac"]})
            await bus.broadcast({"type": "device.updated", "device": devices.serialize(dev)})
            return dev["id"]

        fields: dict = {
            "services": sorted(set(services) | set(dev.get("services") or [])) if dev.get("agent_id") else services,
            "open_ports": ports, "info": info,
        }
        if s["mac"] and not dev.get("mac"):
            fields["mac"] = s["mac"]
        if name and not dev.get("agent_id"):
            fields["hostname"] = name
        if s["vendor"]:
            fields["vendor"] = s["vendor"]
        if model:
            fields["model"] = model
        if not dev.get("type_locked") and not dev.get("agent_id"):
            if dtype != "unknown" or dev.get("device_type") == "unknown":
                fields["device_type"] = dtype
            if os_name:
                fields["os"] = os_name
        devices.update(dev["id"], **fields)
        dev, came_back = devices.mark_seen(devices.get(dev["id"]), s["ip"], "rede")
        for src in sources[1:]:
            if src not in dev["sources"]:
                dev = devices.update(dev["id"], sources=[*dev["sources"], src])
        if came_back:
            await bus.emit("device.online", f"{devices.display_name(dev)} entrou na rede ({s['ip']})",
                           category="device", device_id=dev["id"], data={"ip": s["ip"]})
        await bus.broadcast({"type": "device.updated", "device": devices.serialize(dev)})
        return dev["id"]

    async def _upsert_self(self, local_ips: set[str], nets) -> None:
        """O próprio servidor também aparece no painel (marcado como Dan Hub)."""
        ifaces = local_interfaces()
        if not ifaces:
            return
        primary = ifaces[0]
        dev = get_db().one("SELECT * FROM devices WHERE json_extract(info,'$.is_hub')=1")
        dev = dev or devices.find(mac=primary.mac, ip=primary.ip)
        system = platform.system()
        os_name = {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(system, system)
        fields = dict(ip=primary.ip, hostname=hub_hostname(), os=f"{os_name} {platform.release()}",
                      info={**((dev or {}).get("info") or {}), "is_hub": True,
                            "interfaces": [{"name": i.name, "ip": i.ip, "network": str(i.network)} for i in ifaces]})
        if dev is None:
            dev = devices.create(mac=primary.mac, device_type="computer", online=1, sources=["servidor"], **fields)
        else:
            if not dev.get("type_locked") and not dev.get("agent_id"):
                fields["device_type"] = "computer"
            devices.update(dev["id"], **fields)
            dev, _ = devices.mark_seen(devices.get(dev["id"]), None, "servidor")
        await bus.broadcast({"type": "device.updated", "device": devices.serialize(dev)})

    async def _mark_offline(self) -> None:
        from ..integrations.agent import agents  # agentes conectados nunca ficam offline por timeout
        cutoff = now() - settings.offline_after
        for dev in get_db().all("SELECT * FROM devices WHERE online=1 AND (last_seen IS NULL OR last_seen < ?)", (cutoff,)):
            if dev.get("agent_id") and agents.is_connected(dev["agent_id"]):
                continue
            dev = devices.update(dev["id"], online=0, online_since=None)
            await bus.emit("device.offline", f"{devices.display_name(dev)} saiu da rede",
                           category="device", device_id=dev["id"], data={"ip": dev.get("ip")})
            await bus.broadcast({"type": "device.updated", "device": devices.serialize(dev)})


def _private(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


def _jsonable_mdns(entry: dict | None) -> dict | None:
    if not entry:
        return None
    return {"services": entry["services"], "hostnames": sorted(entry["hostnames"]), "txt": entry["txt"]}


scanner = Scanner()
