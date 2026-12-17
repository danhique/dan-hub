"""Dan Screen — visualização de tela com consentimento.

Fluxo (MVP):
  1. Usuário pede para ver a tela (exige PIN).
  2. O servidor pede ao agente; o agente mostra uma janela NO COMPUTADOR
     perguntando se permite. Sem resposta em 30 s = recusado.
  3. Se permitido, o agente exibe um aviso fixo "Tela sendo compartilhada
     — Parar" enquanto envia quadros JPEG pelo WebSocket seguro.
  4. O servidor repassa os quadros aos visualizadores autorizados.

Fase 2: WebRTC (menor latência, vídeo H.264/VP8) e controle de mouse/teclado
com consentimento separado.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid

from .events import bus

log = logging.getLogger("danhub.screen")


class ScreenSession:
    def __init__(self, device_id: str, agent, user: dict, fps: int, quality: int, max_width: int):
        self.id = uuid.uuid4().hex
        self.device_id = device_id
        self.agent = agent
        self.user = user
        self.fps, self.quality, self.max_width = fps, quality, max_width
        self.status = "requested"
        self.reason: str | None = None
        self.viewers: set = set()
        self.created = time.time()
        self.frames = 0
        self.last_frame: bytes | None = None

    def public(self) -> dict:
        return {"id": self.id, "device_id": self.device_id, "status": self.status, "reason": self.reason,
                "requested_by": self.user["username"], "created": self.created, "frames": self.frames,
                "hostname": self.agent.hostname, "fps": self.fps}


class ScreenManager:
    def __init__(self) -> None:
        self.sessions: dict[str, ScreenSession] = {}

    async def request(self, agent, device_id: str, user: dict, fps: int = 4, quality: int = 60,
                      max_width: int = 1600) -> ScreenSession:
        for s in self.sessions.values():
            if s.device_id == device_id and s.status in ("requested", "active"):
                return s
        s = ScreenSession(device_id, agent, user, max(1, min(fps, 15)), max(20, min(quality, 90)),
                          max(640, min(max_width, 2560)))
        self.sessions[s.id] = s
        await agent.send({"type": "screen.start", "id": s.id, "requester": user["username"],
                          "fps": s.fps, "quality": s.quality, "max_width": s.max_width})
        await bus.emit("screen.requested", f"{user['username']} pediu para ver a tela de {agent.hostname}",
                       category="audit", actor=user["username"], device_id=device_id)
        await self._notify(s)
        return s

    async def stop(self, session_id: str, by: str) -> None:
        s = self.sessions.get(session_id)
        if not s:
            return
        if s.status in ("requested", "active"):
            try:
                await s.agent.send({"type": "screen.stop", "id": s.id})
            except Exception:
                pass
        await self._end(s, "ended", f"Encerrado por {by}")

    async def _end(self, s: ScreenSession, status: str, reason: str | None) -> None:
        if s.status in ("ended", "denied"):
            return
        s.status, s.reason = status, reason
        await self._notify(s)
        for v in list(s.viewers):
            try:
                await v.send_json({"type": "status", "session": s.public()})
                await v.close()
            except Exception:
                pass
        s.viewers.clear()
        await bus.emit(f"screen.{status}", f"Tela de {s.agent.hostname}: {reason or status}",
                       category="audit", device_id=s.device_id)
        asyncio.get_running_loop().call_later(60, self.sessions.pop, s.id, None)

    async def on_agent_message(self, agent, m: dict) -> None:
        s = self.sessions.get(m.get("id", ""))
        if not s or s.agent is not agent:
            return
        t = m["type"]
        if t == "screen.started":
            s.status = "active"
            await bus.emit("screen.started", f"Compartilhamento de tela autorizado em {agent.hostname}",
                           category="audit", device_id=s.device_id)
            await self._notify(s)
        elif t == "screen.denied":
            await self._end(s, "denied", m.get("reason") or "Recusado no computador.")
        elif t == "screen.stopped":
            await self._end(s, "ended", m.get("reason") or "Encerrado no computador.")

    async def on_frame(self, agent, session_id: str, jpeg: bytes) -> None:
        s = self.sessions.get(session_id)
        if not s or s.agent is not agent or s.status != "active":
            return
        s.frames += 1
        s.last_frame = jpeg
        for v in list(s.viewers):
            try:
                await v.send_bytes(jpeg)
            except Exception:
                s.viewers.discard(v)

    async def on_agent_disconnect(self, agent) -> None:
        for s in list(self.sessions.values()):
            if s.agent is agent:
                await self._end(s, "ended", "Agente desconectado.")

    async def _notify(self, s: ScreenSession) -> None:
        await bus.broadcast({"type": "screen.updated", "session": s.public()})
        for v in list(s.viewers):
            try:
                await v.send_json({"type": "status", "session": s.public()})
            except Exception:
                s.viewers.discard(v)


screens = ScreenManager()
