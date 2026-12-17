"""Barramento de eventos interno.

Tudo que acontece no Dan Hub (dispositivo entrou/saiu, transferência,
login, ação sensível) passa por aqui. O barramento:
  * grava no histórico (tabela ``events``) quando ``persist=True``;
  * repassa às interfaces conectadas por WebSocket;
  * alimenta o motor de automações.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

from .db import dumps, get_db, now

log = logging.getLogger("danhub.events")

Listener = Callable[[str, dict], Awaitable[None]]


class EventBus:
    def __init__(self) -> None:
        self._listeners: list[Listener] = []
        self._ui_clients: set["UIClient"] = set()

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    # ---------- clientes da interface ----------
    def add_client(self, client: "UIClient") -> None:
        self._ui_clients.add(client)

    def remove_client(self, client: "UIClient") -> None:
        self._ui_clients.discard(client)

    async def broadcast(self, message: dict) -> None:
        dead = []
        for client in list(self._ui_clients):
            try:
                await client.send(message)
            except Exception:  # cliente caiu
                dead.append(client)
        for c in dead:
            self._ui_clients.discard(c)

    # ---------- emissão ----------
    async def emit(
        self,
        kind: str,
        message: str,
        *,
        category: str = "system",
        actor: str | None = None,
        ip: str | None = None,
        device_id: str | None = None,
        data: dict | None = None,
        persist: bool = True,
    ) -> None:
        payload = {
            "ts": now(), "kind": kind, "category": category, "message": message,
            "actor": actor, "ip": ip, "device_id": device_id, "data": data or {},
        }
        if persist:
            payload["id"] = get_db().insert(
                "INSERT INTO events(ts,category,kind,message,actor,ip,device_id,data) VALUES(?,?,?,?,?,?,?,?)",
                (payload["ts"], category, kind, message, actor, ip, device_id, dumps(data or {})),
            )
        log.info("[%s] %s", kind, message)
        await self.broadcast({"type": "event", "event": payload})
        for listener in self._listeners:
            try:
                await listener(kind, payload)
            except Exception:
                log.exception("Erro em ouvinte de evento %s", kind)


class UIClient:
    """Uma aba/janela da interface conectada por WebSocket."""

    def __init__(self, ws, user: dict):
        self.ws = ws
        self.user = user
        self._lock = asyncio.Lock()

    async def send(self, message: dict) -> None:
        async with self._lock:
            await self.ws.send_json(message)


bus = EventBus()


async def audit(kind: str, message: str, user: dict | None = None, ip: str | None = None, **kw: Any) -> None:
    await bus.emit(kind, message, category="audit", actor=(user or {}).get("username"), ip=ip, **kw)
