"""Dan Screen, Monitoramento, Automações, Histórico, Configurações e WebSockets."""
from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .. import __version__, devices
from ..automations.engine import ACTIONS_META, TRIGGERS, engine
from ..config import EDITABLE, save_settings, settings
from ..db import get_db
from ..discovery.netinfo import local_interfaces
from ..discovery.scanner import scanner
from ..events import UIClient, audit, bus
from ..integrations.adb import adb
from ..integrations.agent import AgentError, agents
from ..screen import screens
from ..security import ROLES, client_ip, current_user, is_lan_address, require, user_from_token, verify_confirmation
from ..share import transfers
from ..sysmetrics import hub_metrics

router = APIRouter(prefix="/api", tags=["misc"])
STATE: dict = {"fingerprint": None, "scheme": "https"}


# ================================================================== Dan Screen
class ScreenIn(BaseModel):
    device_id: str
    confirm: str | None = None
    fps: int = 4
    quality: int = 60


@router.post("/screen/sessions")
async def start_screen(body: ScreenIn, request: Request, user: dict = Depends(require("operator"))):
    verify_confirmation(user, body.confirm, client_ip(request))
    session = agents.by_device(body.device_id)
    if not session:
        raise HTTPException(409, "Agente não conectado.")
    if not session.policy.get("allow_screen", True):
        raise HTTPException(403, "Compartilhamento de tela desativado na política do agente.")
    s = await screens.request(session, body.device_id, user, body.fps, body.quality)
    return s.public()


@router.get("/screen/sessions")
async def list_screens(user: dict = Depends(current_user)):
    return [s.public() for s in screens.sessions.values()]


@router.delete("/screen/sessions/{session_id}")
async def stop_screen(session_id: str, user: dict = Depends(current_user)):
    await screens.stop(session_id, user["username"])
    return {"ok": True}


@router.websocket("/screen/ws/{session_id}")
async def screen_ws(ws: WebSocket, session_id: str):
    await ws.accept()
    try:
        auth = await asyncio.wait_for(ws.receive_json(), 10)
    except Exception:
        await ws.close(code=4000)
        return
    user = user_from_token(auth.get("token"))
    s = screens.sessions.get(session_id)
    if not user or not s or (user["id"] != s.user["id"] and user["role"] != "admin"):
        await ws.close(code=4003)
        return
    s.viewers.add(ws)
    await ws.send_json({"type": "status", "session": s.public()})
    if s.last_frame:
        await ws.send_bytes(s.last_frame)
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "stop":
                await screens.stop(session_id, user["username"])
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        s.viewers.discard(ws)


# ================================================================== Monitoramento
@router.get("/monitoring")
async def monitoring(user: dict = Depends(current_user)):
    agents_out = []
    for s in agents.sessions.values():
        dev = devices.get(s.device_id) if s.device_id else None
        agents_out.append({"device_id": s.device_id, "name": devices.display_name(dev) if dev else s.hostname,
                           "metrics": s.metrics, "history": list(s.history)})
    counts = get_db().one("SELECT COUNT(*) AS total, SUM(online) AS online FROM devices")
    return {"hub": {"metrics": hub_metrics.current, "history": list(hub_metrics.history)},
            "agents": agents_out, "devices": {"total": counts["total"] or 0, "online": counts["online"] or 0},
            "scan": scanner.status()}


# ================================================================== Automações
class AutomationIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    trigger: dict
    actions: list[dict] = Field(min_length=1, max_length=10)
    confirm: str | None = None


def _validate_rule(body: AutomationIn, user: dict, ip: str) -> None:
    if body.trigger.get("type") not in TRIGGERS:
        raise HTTPException(400, "Gatilho inválido.")
    for a in body.actions:
        meta = ACTIONS_META.get(a.get("type"))
        if not meta:
            raise HTTPException(400, f"Ação inválida: {a.get('type')}")
        if meta["sensitive"]:
            if user["role"] != "admin":
                raise HTTPException(403, "Ações sensíveis em automações exigem administrador.")
            verify_confirmation(user, body.confirm, ip)


@router.get("/automations/meta")
async def automations_meta(user: dict = Depends(current_user)):
    return {"triggers": TRIGGERS, "actions": ACTIONS_META}


@router.get("/automations")
async def list_automations(user: dict = Depends(current_user)):
    return engine.list()


@router.post("/automations")
async def create_automation(body: AutomationIn, request: Request, user: dict = Depends(require("operator"))):
    _validate_rule(body, user, client_ip(request))
    rule = engine.create(body.name, body.trigger, body.actions, body.enabled)
    await audit("automation.created", f"Automação criada: {body.name}", user, client_ip(request))
    return rule


@router.put("/automations/{aid}")
async def update_automation(aid: str, body: AutomationIn, request: Request, user: dict = Depends(require("operator"))):
    _validate_rule(body, user, client_ip(request))
    rule = engine.update(aid, name=body.name, enabled=body.enabled, trigger=body.trigger, actions=body.actions)
    if not rule:
        raise HTTPException(404, "Automação não encontrada.")
    await audit("automation.updated", f"Automação alterada: {body.name}", user, client_ip(request))
    return rule


class ToggleIn(BaseModel):
    enabled: bool


@router.patch("/automations/{aid}")
async def toggle_automation(aid: str, body: ToggleIn, user: dict = Depends(require("operator"))):
    return engine.update(aid, enabled=body.enabled)


@router.delete("/automations/{aid}")
async def delete_automation(aid: str, request: Request, user: dict = Depends(require("operator"))):
    engine.delete(aid)
    await audit("automation.deleted", "Automação removida", user, client_ip(request))
    return {"ok": True}


@router.post("/automations/{aid}/run")
async def run_automation(aid: str, request: Request, user: dict = Depends(require("operator"))):
    rule = get_db().one("SELECT * FROM automations WHERE id=?", (aid,))
    if not rule:
        raise HTTPException(404, "Automação não encontrada.")
    if any(ACTIONS_META.get(a.get("type"), {}).get("sensitive") for a in rule["actions"]) and user["role"] != "admin":
        raise HTTPException(403, "Esta automação contém ações sensíveis (somente administrador).")
    await audit("automation.manual", f"Automação '{rule['name']}' executada manualmente", user, client_ip(request))
    return await engine.run(rule, {"device_id": None})


# ================================================================== Histórico
@router.get("/events")
async def events(category: str | None = None, q: str | None = None, limit: int = 200,
                 before: float | None = None, device_id: str | None = None, user: dict = Depends(current_user)):
    sql, params = "SELECT * FROM events WHERE 1=1", []
    if category:
        sql += " AND category=?"
        params.append(category)
    if device_id:
        sql += " AND device_id=?"
        params.append(device_id)
    if q:
        sql += " AND message LIKE ?"
        params.append(f"%{q}%")
    if before:
        sql += " AND ts<?"
        params.append(before)
    sql += " ORDER BY ts DESC LIMIT ?"
    params.append(max(1, min(limit, 1000)))
    return get_db().all(sql, params)


# ================================================================== Configurações / sistema
@router.get("/system")
async def system(request: Request, user: dict = Depends(current_user)):
    port = settings.port
    urls = [f"{STATE['scheme']}://{i.ip}:{port}" for i in local_interfaces()]
    from ..build_info import version
    from ..api.custom import android_info
    return {"version": version(), "fingerprint": STATE["fingerprint"], "urls": urls, "android_app": android_info(),
            "scheme": STATE["scheme"], "adb_installed": adb.available, "mdns": scanner.mdns.available,
            "pending_pairings": len(agents.pending_pairings()), "time": time.time()}


@router.get("/settings")
async def get_settings(user: dict = Depends(require("admin"))):
    return {k: getattr(settings, k) for k in sorted(EDITABLE)}


@router.patch("/settings")
async def patch_settings(body: dict, request: Request, user: dict = Depends(require("admin"))):
    changed = []
    for k, v in body.items():
        if k not in EDITABLE:
            continue
        cur = getattr(settings, k)
        try:
            if isinstance(cur, bool):
                v = bool(v)
            elif isinstance(cur, int):
                v = int(v)
            elif isinstance(cur, list):
                import ipaddress
                v = [str(ipaddress.ip_network(x.strip(), strict=False)) for x in v if str(x).strip()]
        except (TypeError, ValueError):
            raise HTTPException(400, f"Valor inválido para {k}.")
        if k == "scan_interval" and v < 15:
            raise HTTPException(400, "Intervalo mínimo: 15 s.")
        if k == "offline_after" and v < 30:
            raise HTTPException(400, "Mínimo: 30 s.")
        setattr(settings, k, v)
        changed.append(k)
    save_settings()
    if changed:
        await audit("settings.changed", f"Configurações alteradas: {', '.join(changed)}", user, client_ip(request))
        scanner.trigger()
    return {k: getattr(settings, k) for k in sorted(EDITABLE)}


@router.get("/agents")
async def list_agents(user: dict = Depends(current_user)):
    rows = get_db().all("SELECT agent_id, device_id, hostname, paired_at, paired_by, last_connected, revoked "
                        "FROM agents ORDER BY paired_at DESC")
    for r in rows:
        r["connected"] = agents.is_connected(r["agent_id"])
    return {"agents": rows, "pairings": agents.pending_pairings()}


class ApproveIn(BaseModel):
    code: str


@router.post("/pairings/{pid}/approve")
async def approve_pairing(pid: str, body: ApproveIn, request: Request, user: dict = Depends(require("admin"))):
    try:
        return await agents.approve(pid, body.code, user, client_ip(request))
    except AgentError as exc:
        raise HTTPException(400, str(exc))


@router.post("/pairings/{pid}/reject")
async def reject_pairing(pid: str, request: Request, user: dict = Depends(require("admin"))):
    await agents.reject(pid, user, client_ip(request))
    return {"ok": True}


class RevokeIn(BaseModel):
    confirm: str | None = None


@router.post("/agents/{agent_id}/revoke")
async def revoke_agent(agent_id: str, body: RevokeIn, request: Request, user: dict = Depends(require("admin"))):
    verify_confirmation(user, body.confirm, client_ip(request))
    await agents.revoke(agent_id)
    await audit("agent.revoked", f"Autorização do agente {agent_id[:8]} revogada", user, client_ip(request))
    return {"ok": True}


# ================================================================== WebSockets
@router.websocket("/ws")
async def ui_ws(ws: WebSocket):
    await ws.accept()
    try:
        auth = await asyncio.wait_for(ws.receive_json(), 10)
    except Exception:
        await ws.close(code=4000)
        return
    user = user_from_token(auth.get("token"))
    if not user:
        await ws.close(code=4001)
        return
    client = UIClient(ws, user)
    bus.add_client(client)
    await client.send({"type": "hello", "scan": scanner.status(), "pairings": agents.pending_pairings()})
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "ping":
                await client.send({"type": "pong"})
            if not user_from_token(auth.get("token")):
                await ws.close(code=4001)
                break
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.remove_client(client)


@router.websocket("/agent/ws")
async def agent_ws(ws: WebSocket):
    ip = ws.client.host if ws.client else "?"
    await agents.handle(ws, ip)
