"""Motor de automações: gatilho → (filtro) → ações.

Gatilhos: device.online, device.offline, device.new, agent.connected,
file.uploaded, file.received, schedule (a cada N minutos) e manual (atalho).
Ações: log, notify, volume, media, power, command, share.send, adb.key, wol.

Novas ações = nova função em ``ACTIONS``. As regras ficam no banco (JSON),
então a interface pode criar/editar sem mudar código.
"""
from __future__ import annotations

import asyncio
import logging
import time

from .. import control, devices
from ..db import dumps, get_db, new_id, now
from ..events import bus

log = logging.getLogger("danhub.automations")

TRIGGERS = {
    "device.online": "Dispositivo entrou na rede",
    "device.offline": "Dispositivo saiu da rede",
    "device.new": "Novo dispositivo descoberto",
    "agent.connected": "Agente conectado",
    "file.uploaded": "Arquivo enviado ao Hub",
    "file.received": "Arquivo recebido de um computador",
    "schedule": "Agendado (a cada N minutos)",
    "manual": "Atalho (executar manualmente)",
}

ACTIONS_META = {
    "log": {"label": "Registrar no histórico", "fields": ["message"], "sensitive": False},
    "notify": {"label": "Notificar na interface", "fields": ["message"], "sensitive": False},
    "volume": {"label": "Ajustar volume", "fields": ["device_id", "level", "mute"], "sensitive": False},
    "media": {"label": "Controle de mídia", "fields": ["device_id", "action"], "sensitive": False},
    "adb.key": {"label": "Tecla na TV (ADB)", "fields": ["device_id", "key"], "sensitive": False},
    "share.send": {"label": "Enviar arquivo ao computador", "fields": ["device_id"], "sensitive": False},
    "wol": {"label": "Ligar (Wake-on-LAN)", "fields": ["device_id"], "sensitive": False},
    "power": {"label": "Desligar/reiniciar", "fields": ["device_id", "action"], "sensitive": True},
    "command": {"label": "Comando autorizado", "fields": ["device_id", "name"], "sensitive": True},
}


def _fmt(text: str, ctx: dict) -> str:
    try:
        return (text or "").format(**{k: v for k, v in ctx.items() if isinstance(v, (str, int, float))})
    except (KeyError, IndexError, ValueError):
        return text or ""


async def _run_action(action: dict, ctx: dict) -> str:
    kind = action.get("type")
    dev_id = action.get("device_id") or ctx.get("device_id")
    if kind == "log":
        await bus.emit("automation.log", _fmt(action.get("message", ""), ctx), category="automation", device_id=dev_id)
        return "registrado"
    if kind == "notify":
        await bus.broadcast({"type": "toast", "level": "info", "message": _fmt(action.get("message", ""), ctx)})
        return "notificado"
    if kind == "volume":
        mute = action.get("mute")
        level = action.get("level")
        await control.volume(dev_id, level=int(level) if level not in (None, "") else None,
                             mute=bool(mute) if mute not in (None, "") else None)
        return "volume ajustado"
    if kind == "media":
        await control.media(dev_id, action.get("action", "play_pause"))
        return "mídia"
    if kind == "adb.key":
        await control.key(dev_id, action.get("key", "home"))
        return "tecla enviada"
    if kind == "wol":
        await control.power(dev_id, "wake")
        return "wake-on-lan"
    if kind == "power":
        await control.power(dev_id, action.get("action", "shutdown"))
        return "energia"
    if kind == "command":
        res = await control.command(dev_id, action.get("name", ""))
        return f"comando (código {res.get('returncode')})"
    if kind == "share.send":
        from ..integrations.agent import agents
        from ..share import transfers
        path = action.get("path") or ctx.get("path")
        session = agents.by_device(action.get("device_id"))
        if not path or not session:
            raise control.ControlError("Arquivo ou agente indisponível.")
        await transfers.push_to_agent(session, path, "automação")
        return "envio iniciado"
    raise control.ControlError(f"Ação desconhecida: {kind}")


class AutomationEngine:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None

    def list(self) -> list[dict]:
        return get_db().all("SELECT * FROM automations ORDER BY created_at")

    def create(self, name: str, trigger: dict, actions: list[dict], enabled: bool = True) -> dict:
        aid = new_id()
        get_db().execute("INSERT INTO automations(id,name,enabled,trigger,actions,created_at) VALUES(?,?,?,?,?,?)",
                         (aid, name, int(enabled), dumps(trigger), dumps(actions), now()))
        return get_db().one("SELECT * FROM automations WHERE id=?", (aid,))

    def update(self, aid: str, **fields) -> dict | None:
        for k in ("trigger", "actions"):
            if k in fields:
                fields[k] = dumps(fields[k])
        if "enabled" in fields:
            fields["enabled"] = int(fields["enabled"])
        if fields:
            get_db().execute(f"UPDATE automations SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?",
                             [*fields.values(), aid])
        return get_db().one("SELECT * FROM automations WHERE id=?", (aid,))

    def delete(self, aid: str) -> None:
        get_db().execute("DELETE FROM automations WHERE id=?", (aid,))

    async def run(self, rule: dict, ctx: dict) -> list[dict]:
        results = []
        for action in rule["actions"]:
            try:
                results.append({"type": action.get("type"), "ok": True, "result": await _run_action(action, ctx)})
            except Exception as exc:
                results.append({"type": action.get("type"), "ok": False, "error": str(exc)})
        get_db().execute("UPDATE automations SET last_run=?, run_count=run_count+1 WHERE id=?", (now(), rule["id"]))
        ok = all(r["ok"] for r in results)
        await bus.emit("automation.run", f"Automação '{rule['name']}' executada" + ("" if ok else " com erros"),
                       category="automation", data={"automation_id": rule["id"], "results": results})
        return results

    async def on_event(self, kind: str, event: dict) -> None:
        if kind.startswith("automation.") or kind not in TRIGGERS:
            return
        data = event.get("data") or {}
        ctx = {"device_id": event.get("device_id"), "event": event.get("message"), **data}
        if event.get("device_id") and (dev := devices.get(event["device_id"])):
            ctx["device"] = devices.display_name(dev)
            ctx["ip"] = dev.get("ip") or ""
        if "path" in data:
            ctx["file"] = str(data["path"]).rsplit("/", 1)[-1]
        for rule in self.list():
            trig = rule["trigger"]
            if not rule["enabled"] or trig.get("type") != kind:
                continue
            if trig.get("device_id") and trig["device_id"] != event.get("device_id"):
                continue
            if trig.get("folder") and not str(data.get("path", "")).startswith(trig["folder"].strip("/") + "/"):
                continue
            asyncio.create_task(self.run(rule, ctx))

    async def _schedule_loop(self) -> None:
        while True:
            await asyncio.sleep(30)
            t = time.time()
            for rule in self.list():
                trig = rule["trigger"]
                if rule["enabled"] and trig.get("type") == "schedule":
                    every = max(1, int(trig.get("every_minutes") or 60)) * 60
                    if t - (rule["last_run"] or rule["created_at"]) >= every:
                        await self.run(rule, {})

    def start(self) -> None:
        bus.subscribe(self.on_event)
        self._task = asyncio.create_task(self._schedule_loop())


engine = AutomationEngine()
