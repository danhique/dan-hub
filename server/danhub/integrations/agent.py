"""Integração com o agente Dan Hub (Windows/Linux/macOS).

O agente *sai* em direção ao servidor por WebSocket seguro (TLS com
certificado fixado no pareamento) — nenhuma porta precisa ser aberta no
computador. O servidor nunca executa nada no agente além das ações que o
próprio agente permite em sua política local (``agent.toml``).

Protocolo (quadros de texto JSON + quadros binários):
  agente → hub  hello{mode: pair|auth}, metrics, response, file.*, screen.*
  hub → agente  pair.code, pair.approved, pair.rejected, auth.ok, request, file.*, screen.*
  binário       [1 byte tipo][16 bytes id][dados]  tipo 1 = arquivo, 2 = quadro de tela
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
import uuid
from collections import deque

from fastapi import WebSocket, WebSocketDisconnect

from .. import devices
from ..db import get_db, now
from ..events import bus
from ..security import pairing_throttle, token_hash
from .base import Cap, Integration

log = logging.getLogger("danhub.agent")

BIN_FILE, BIN_SCREEN = 1, 2
PROTOCOL_VERSION = 1


class AgentError(Exception):
    pass


class AgentSession:
    def __init__(self, ws: WebSocket, hello: dict, ip: str):
        self.ws = ws
        self.ip = ip
        self.agent_id: str = hello["agent_id"]
        self.hostname: str = hello.get("hostname") or "?"
        self.platform: dict = hello.get("platform") or {}
        self.version: str = hello.get("version") or "?"
        self.policy: dict = hello.get("policy") or {}
        self.commands: list[dict] = hello.get("commands") or []
        self.macs: list[str] = hello.get("macs") or []
        self.ips: list[str] = hello.get("ips") or []
        self.device_id: str | None = None
        self.metrics: dict = {}
        self.history: deque = deque(maxlen=180)  # ~15 min a cada 5 s
        self.connected_at = time.time()
        self._send_lock = asyncio.Lock()
        self._pending: dict[str, asyncio.Future] = {}

    async def send(self, msg: dict) -> None:
        async with self._send_lock:
            await self.ws.send_json(msg)

    async def send_bytes(self, data: bytes) -> None:
        async with self._send_lock:
            await self.ws.send_bytes(data)

    async def request(self, action: str, params: dict | None = None, timeout: float = 20) -> dict:
        req_id = uuid.uuid4().hex
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        try:
            await self.send({"type": "request", "req_id": req_id, "action": action, "params": params or {}})
            res = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise AgentError("O agente não respondeu a tempo.")
        finally:
            self._pending.pop(req_id, None)
        if not res.get("ok"):
            raise AgentError(res.get("error") or "Falha no agente.")
        return res.get("result") or {}

    def resolve(self, msg: dict) -> None:
        fut = self._pending.get(msg.get("req_id", ""))
        if fut and not fut.done():
            fut.set_result(msg)

    def fail_all(self) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_result({"ok": False, "error": "Agente desconectado."})


class PendingPairing:
    def __init__(self, ws: WebSocket, hello: dict, ip: str):
        self.id = uuid.uuid4().hex[:12]
        self.ws = ws
        self.hello = hello
        self.ip = ip
        self.code = f"{secrets.randbelow(10**6):06d}"
        self.created = time.time()
        self.result: asyncio.Future = asyncio.get_running_loop().create_future()

    def public(self) -> dict:
        return {"id": self.id, "hostname": self.hello.get("hostname"), "ip": self.ip,
                "platform": self.hello.get("platform"), "created": self.created,
                "agent_id": self.hello.get("agent_id")}


class AgentManager:
    PAIRING_TTL = 600

    def __init__(self) -> None:
        self.sessions: dict[str, AgentSession] = {}
        self.pairings: dict[str, PendingPairing] = {}

    # ---------------------------------------------------------------- consulta
    def is_connected(self, agent_id: str | None) -> bool:
        return bool(agent_id) and agent_id in self.sessions

    def by_device(self, device_id: str) -> AgentSession | None:
        for s in self.sessions.values():
            if s.device_id == device_id:
                return s
        return None

    def require(self, device_id: str) -> AgentSession:
        s = self.by_device(device_id)
        if not s:
            raise AgentError("Agente Dan Hub não conectado neste dispositivo.")
        return s

    def pending_pairings(self) -> list[dict]:
        t = time.time()
        for pid in [p for p, v in self.pairings.items() if t - v.created > self.PAIRING_TTL]:
            self.pairings.pop(pid).result.cancel()
        return [p.public() for p in self.pairings.values()]

    # ---------------------------------------------------------------- pareamento
    async def approve(self, pairing_id: str, code: str, user: dict, ip: str) -> dict:
        key = f"pair:{ip}"
        pairing_throttle.check(key)
        p = self.pairings.get(pairing_id)
        if not p:
            raise AgentError("Pedido de pareamento não encontrado ou expirado.")
        if not secrets.compare_digest(code.strip(), p.code):
            pairing_throttle.fail(key)
            raise AgentError("Código incorreto. Confira o código exibido no computador do agente.")
        pairing_throttle.success(key)
        token = secrets.token_urlsafe(32)
        agent_id = p.hello["agent_id"]
        get_db().execute(
            "INSERT INTO agents(agent_id,hostname,token_hash,paired_at,paired_by,revoked) VALUES(?,?,?,?,?,0) "
            "ON CONFLICT(agent_id) DO UPDATE SET token_hash=excluded.token_hash, paired_at=excluded.paired_at, "
            "paired_by=excluded.paired_by, revoked=0, hostname=excluded.hostname",
            (agent_id, p.hello.get("hostname"), token_hash(token), now(), user["username"]),
        )
        self.pairings.pop(pairing_id, None)
        if not p.result.done():
            p.result.set_result(token)
        await bus.emit("agent.paired", f"Agente pareado: {p.hello.get('hostname')} ({p.ip})", category="audit",
                       actor=user["username"], ip=ip)
        return {"agent_id": agent_id}

    async def reject(self, pairing_id: str, user: dict, ip: str) -> None:
        p = self.pairings.pop(pairing_id, None)
        if p and not p.result.done():
            p.result.set_result(None)
            await bus.emit("agent.pair_rejected", f"Pareamento recusado: {p.hello.get('hostname')}",
                           category="audit", actor=user["username"], ip=ip)

    async def revoke(self, agent_id: str) -> None:
        get_db().execute("UPDATE agents SET revoked=1 WHERE agent_id=?", (agent_id,))
        s = self.sessions.get(agent_id)
        if s:
            try:
                await s.send({"type": "revoked"})
                await s.ws.close(code=4003)
            except Exception:
                pass

    # ---------------------------------------------------------------- conexão
    async def handle(self, ws: WebSocket, ip: str) -> None:
        await ws.accept()
        try:
            hello = await asyncio.wait_for(ws.receive_json(), 15)
        except Exception:
            await ws.close(code=4000)
            return
        if hello.get("type") != "hello" or not _valid_agent_id(hello.get("agent_id")):
            await ws.close(code=4000)
            return
        if hello.get("mode") == "pair":
            await self._pair(ws, hello, ip)
            return
        if hello.get("mode") == "local":
            await self._pair_local(ws, hello, ip)
            return
        row = get_db().one("SELECT * FROM agents WHERE agent_id=?", (hello["agent_id"],))
        if not row or row["revoked"] or not secrets.compare_digest(row["token_hash"], token_hash(hello.get("token") or "")):
            await ws.send_json({"type": "auth.failed", "error": "Agente não autorizado. Faça o pareamento novamente."})
            await ws.close(code=4001)
            await bus.emit("agent.auth_failed", f"Agente não autorizado tentou conectar ({ip})", category="audit", ip=ip)
            return
        await self._run(ws, hello, ip)

    async def _pair_local(self, ws: WebSocket, hello: dict, ip: str) -> None:
        """Agente rodando NO MESMO computador do Hub (app do Windows): prova isso lendo
        a chave local gravada na pasta de dados do servidor. Só aceito via loopback."""
        from ..security import is_loopback, local_pair_key
        if not is_loopback(ip) or not secrets.compare_digest(str(hello.get("local_key", "")), local_pair_key()):
            await ws.send_json({"type": "pair.rejected"})
            await ws.close(code=4003)
            await bus.emit("agent.auth_failed", f"Pareamento local recusado ({ip})", category="audit", ip=ip)
            return
        token = secrets.token_urlsafe(32)
        get_db().execute(
            "INSERT INTO agents(agent_id,hostname,token_hash,paired_at,paired_by,revoked) VALUES(?,?,?,?,?,0) "
            "ON CONFLICT(agent_id) DO UPDATE SET token_hash=excluded.token_hash, paired_at=excluded.paired_at, "
            "paired_by=excluded.paired_by, revoked=0, hostname=excluded.hostname",
            (hello["agent_id"], hello.get("hostname"), token_hash(token), now(), "pareamento local"),
        )
        await ws.send_json({"type": "pair.approved", "token": token, "agent_id": hello["agent_id"]})
        await bus.emit("agent.paired", f"Agente local pareado: {hello.get('hostname')}", category="audit", ip=ip)
        await ws.close()

    async def _pair(self, ws: WebSocket, hello: dict, ip: str) -> None:
        if len(self.pairings) >= 10:
            await ws.close(code=4029)
            return
        p = PendingPairing(ws, hello, ip)
        self.pairings[p.id] = p
        await ws.send_json({"type": "pair.code", "code": p.code, "expires_in": self.PAIRING_TTL})
        await bus.broadcast({"type": "pairing.request", "pairing": p.public()})
        await bus.emit("agent.pair_request", f"Pedido de pareamento de {hello.get('hostname')} ({ip})",
                       category="audit", ip=ip)
        try:
            # mantém a conexão; se o agente desistir, o pedido some
            waiter = asyncio.ensure_future(ws.receive_text())
            done, _ = await asyncio.wait({p.result, waiter}, timeout=self.PAIRING_TTL,
                                         return_when=asyncio.FIRST_COMPLETED)
            waiter.cancel()
            if p.result in done and not p.result.cancelled() and p.result.result():
                await ws.send_json({"type": "pair.approved", "token": p.result.result(), "agent_id": hello["agent_id"]})
            else:
                await ws.send_json({"type": "pair.rejected"})
        except Exception:
            pass
        finally:
            self.pairings.pop(p.id, None)
            await bus.broadcast({"type": "pairing.closed", "id": p.id})
            try:
                await ws.close()
            except Exception:
                pass

    async def _run(self, ws: WebSocket, hello: dict, ip: str) -> None:
        session = AgentSession(ws, hello, ip)
        old = self.sessions.get(session.agent_id)
        if old:
            try:
                await old.ws.close(code=4002)
            except Exception:
                pass
        self.sessions[session.agent_id] = session
        session.device_id = await self._link_device(session)
        get_db().execute("UPDATE agents SET last_connected=?, device_id=?, hostname=? WHERE agent_id=?",
                         (now(), session.device_id, session.hostname, session.agent_id))
        await session.send({"type": "auth.ok", "device_id": session.device_id, "protocol": PROTOCOL_VERSION})
        await bus.emit("agent.connected", f"Agente conectado: {session.hostname} ({ip})", category="device",
                       device_id=session.device_id)
        await self._broadcast_device(session.device_id)
        from ..share import transfers
        from ..screen import screens
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    data = msg["bytes"]
                    if len(data) < 17:
                        continue
                    kind, obj_id, payload = data[0], uuid.UUID(bytes=data[1:17]).hex, data[17:]
                    if kind == BIN_FILE:
                        await transfers.on_agent_chunk(session, obj_id, payload)
                    elif kind == BIN_SCREEN:
                        await screens.on_frame(session, obj_id, payload)
                    continue
                import json
                try:
                    m = json.loads(msg.get("text") or "{}")
                except ValueError:
                    continue
                t = m.get("type", "")
                if t == "response":
                    session.resolve(m)
                elif t == "metrics":
                    await self._on_metrics(session, m.get("data") or {})
                elif t.startswith("file."):
                    await transfers.on_agent_message(session, m)
                elif t.startswith("screen."):
                    await screens.on_agent_message(session, m)
                elif t == "policy":
                    session.policy = m.get("policy") or session.policy
                    session.commands = m.get("commands") or session.commands
                    await self._broadcast_device(session.device_id)
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("Erro na sessão do agente %s", session.hostname)
        finally:
            session.fail_all()
            if self.sessions.get(session.agent_id) is session:
                self.sessions.pop(session.agent_id, None)
                await transfers.on_agent_disconnect(session)
                await screens.on_agent_disconnect(session)
                await bus.emit("agent.disconnected", f"Agente desconectado: {session.hostname}",
                               category="device", device_id=session.device_id)
                await self._broadcast_device(session.device_id)

    async def _link_device(self, s: AgentSession) -> str:
        """Associa o agente a um dispositivo descoberto (por MAC, depois IP) ou cria um novo."""
        from ..discovery.netinfo import normalize_mac
        dev = devices.find(agent_id=s.agent_id)
        macs = [m for m in (normalize_mac(x) for x in s.macs) if m]
        if not dev:
            for mac in macs:
                if (dev := devices.find(mac=mac)):
                    break
        if not dev:
            dev = devices.find(ip=s.ip)
            # um dispositivo que já pertence a OUTRO agente nunca é reaproveitado pelo IP
            if dev and dev.get("agent_id") and dev["agent_id"] != s.agent_id:
                dev = None
        kind = s.platform.get("kind")
        dtype = kind if kind in ("phone", "tablet", "tv", "tvbox", "laptop", "computer") else \
            ("laptop" if s.platform.get("battery") else "computer")
        os_name = f"{s.platform.get('system', '')} {s.platform.get('release', '')}".strip()
        fields = dict(agent_id=s.agent_id, hostname=s.hostname, os=os_name or None, ip=s.ip)
        if s.platform.get("model"):
            fields["model"] = s.platform["model"]
        if dev is None:
            dev = devices.create(mac=macs[0] if macs else None, device_type=dtype,
                                 online=1, sources=["agente"], **fields)
        else:
            get_db().execute("UPDATE devices SET agent_id=NULL WHERE agent_id=? AND id<>?", (s.agent_id, dev["id"]))
            if not dev.get("type_locked"):
                fields["device_type"] = dtype
            devices.update(dev["id"], **fields)
            devices.mark_seen(devices.get(dev["id"]), s.ip, "agente")
        return dev["id"]

    async def _on_metrics(self, s: AgentSession, data: dict) -> None:
        data["ts"] = time.time()
        s.metrics = data
        s.history.append({k: data.get(k) for k in ("ts", "cpu", "mem_percent", "net_rx_rate", "net_tx_rate")})
        if s.device_id:
            dev = devices.get(s.device_id)
            if dev:
                devices.mark_seen(dev, None, "agente")
            await bus.broadcast({"type": "metrics", "device_id": s.device_id, "metrics": data})

    async def _broadcast_device(self, device_id: str | None) -> None:
        if device_id and (dev := devices.get(device_id)):
            await bus.broadcast({"type": "device.updated", "device": devices.serialize(dev)})


def _valid_agent_id(v) -> bool:
    try:
        uuid.UUID(str(v))
        return True
    except ValueError:
        return False


agents = AgentManager()


class AgentIntegration(Integration):
    name = "agent"
    label = "Agente Dan Hub"

    def context(self, device: dict) -> dict:
        agent_id = device.get("agent_id")
        if not agent_id:
            return {}
        s = agents.sessions.get(agent_id)
        row = get_db().one("SELECT last_connected, revoked FROM agents WHERE agent_id=?", (agent_id,))
        if row and row["revoked"]:
            return {}
        if s:
            return {"agent": {"connected": True, "version": s.version, "platform": s.platform,
                              "policy": s.policy, "commands": s.commands, "metrics": s.metrics,
                              "last_connected": s.connected_at}}
        return {"agent": {"connected": False, "last_connected": (row or {}).get("last_connected"),
                          "policy": {}, "commands": [], "metrics": {}}}

    def capabilities(self, device: dict, ctx: dict) -> dict[str, Cap]:
        agent = ctx.get("agent")
        if not agent:
            return {}
        if not agent["connected"]:
            off = "Agente instalado, mas desconectado no momento."
            return {k: Cap("unavailable", off) for k in ("files", "screen", "volume", "media", "commands")}
        pol = agent.get("policy") or {}
        feats = pol.get("features") or {}
        caps = {
            "monitoring": Cap("available", "CPU, memória, discos, rede, processos" +
                              (", temperatura" if feats.get("temperature") else "") + "."),
            "files": Cap("available", f"Pasta compartilhada: {pol.get('shared_folder', '?')}"),
        }
        caps["volume"] = Cap("available", "Volume e mudo do sistema.") if feats.get("volume") else \
            Cap("unavailable", feats.get("volume_reason") or "Controle de volume não suportado neste sistema.")
        caps["media"] = Cap("available", "Reproduzir/pausar, próxima, anterior.") if feats.get("media") else \
            Cap("unavailable", feats.get("media_reason") or "Teclas de mídia não suportadas neste sistema.")
        if not pol.get("allow_screen", True):
            caps["screen"] = Cap("unavailable", "Desativado na política do agente.")
        elif not feats.get("screen"):
            caps["screen"] = Cap("unavailable", feats.get("screen_reason") or "Captura de tela indisponível.")
        else:
            caps["screen"] = Cap("available", "Visualização com consentimento na tela do computador.")
        caps["remote_input"] = Cap("pending", "Planejado para a fase 2, com consentimento separado.")
        caps["power"] = Cap("available", "Desligar/reiniciar (com contagem regressiva cancelável).") \
            if pol.get("allow_power") else Cap("unavailable", feats.get("power_reason") or
                                               "Bloqueado na política do agente (allow_power = false).")
        n = len(agent.get("commands") or [])
        if n:
            caps["commands"] = Cap("available", f"{n} comando(s) liberado(s) no agent.toml.")
        elif not feats.get("no_commands"):
            caps["commands"] = Cap("unavailable", "Nenhum comando liberado no agent.toml do computador.")
        if (agent.get("platform") or {}).get("battery"):
            caps["battery"] = Cap("available", "Nível de bateria.")
        if feats.get("open_media"):
            caps["cast"] = Cap("available", "Envia e abre vídeos, fotos e músicas na tela do aparelho (app Dan Hub).")
        if feats.get("notifications") is False and feats.get("notifications_reason"):
            caps["notifications"] = Cap("pending", feats["notifications_reason"])
        if feats.get("remote_input") is False:
            caps["remote_input"] = Cap("unavailable", feats.get("remote_input_reason") or "Não suportado.")
        return caps
