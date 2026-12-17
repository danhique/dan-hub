"""Repositório de dispositivos: criação, fusão por MAC/IP, presença e serialização."""
from __future__ import annotations

from typing import Any

from .db import dumps, get_db, new_id, now
from .discovery.classify import DEVICE_TYPES


def get(device_id: str) -> dict | None:
    return get_db().one("SELECT * FROM devices WHERE id=?", (device_id,))


def all_devices() -> list[dict]:
    return get_db().all("SELECT * FROM devices ORDER BY online DESC, COALESCE(custom_name, hostname, ip)")


def find(mac: str | None = None, ip: str | None = None, agent_id: str | None = None) -> dict | None:
    db = get_db()
    if agent_id and (row := db.one("SELECT * FROM devices WHERE agent_id=?", (agent_id,))):
        return row
    if mac and (row := db.one("SELECT * FROM devices WHERE mac=?", (mac,))):
        return row
    if ip:
        # Um registro só com IP (sem MAC) é reaproveitado; registros com outro MAC não
        row = db.one("SELECT * FROM devices WHERE ip=? AND mac IS NULL ORDER BY last_seen DESC", (ip,))
        if row:
            return row
        if not mac:
            return db.one("SELECT * FROM devices WHERE ip=? ORDER BY last_seen DESC", (ip,))
    return None


def create(**fields: Any) -> dict:
    t = now()
    data = {
        "id": new_id(), "first_seen": t, "last_seen": t if fields.get("online") else None,
        "online_since": t if fields.get("online") else None, "sources": [], "services": [],
        "open_ports": [], "info": {},
    }
    data.update(fields)
    cols = list(data)
    vals = [dumps(v) if isinstance(v, (list, dict)) else v for v in data.values()]
    get_db().execute(f"INSERT INTO devices({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)
    return get(data["id"])


def update(device_id: str, **fields: Any) -> dict | None:
    if fields:
        cols = ", ".join(f"{k}=?" for k in fields)
        vals = [dumps(v) if isinstance(v, (list, dict)) else v for v in fields.values()]
        get_db().execute(f"UPDATE devices SET {cols} WHERE id=?", [*vals, device_id])
    return get(device_id)


def delete(device_id: str) -> None:
    get_db().execute("UPDATE agents SET device_id=NULL WHERE device_id=?", (device_id,))
    get_db().execute("DELETE FROM devices WHERE id=?", (device_id,))


def display_name(dev: dict) -> str:
    return dev.get("custom_name") or dev.get("hostname") or dev.get("ip") or "Dispositivo"


def serialize(dev: dict) -> dict:
    """Formato enviado à interface (inclui capacidades e estado do agente)."""
    from .integrations import registry  # import tardio (evita ciclo)

    ctx = registry.context_for(dev)
    caps = registry.capabilities(dev, ctx)
    agent = ctx.get("agent")
    info = dev.get("info") or {}
    out = {
        "id": dev["id"],
        "name": display_name(dev),
        "custom_name": dev.get("custom_name"),
        "hostname": dev.get("hostname"),
        "ip": dev.get("ip"),
        "mac": dev.get("mac"),
        "vendor": dev.get("vendor"),
        "model": dev.get("model"),
        "type": dev.get("device_type") or "unknown",
        "type_label": DEVICE_TYPES.get(dev.get("device_type") or "unknown", "Desconhecido"),
        "type_locked": bool(dev.get("type_locked")),
        "os": dev.get("os"),
        "manual": bool(dev.get("manual")),
        "online": bool(dev.get("online")),
        "first_seen": dev.get("first_seen"),
        "last_seen": dev.get("last_seen"),
        "online_since": dev.get("online_since"),
        "sources": dev.get("sources") or [],
        "services": dev.get("services") or [],
        "open_ports": dev.get("open_ports") or [],
        "info": info,
        "notes": dev.get("notes"),
        "is_hub": bool(info.get("is_hub")),
        "integration": registry.integration_level(caps),
        "capabilities": caps,
        "agent": None,
        "adb": ctx.get("adb"),
    }
    if agent:
        m = agent.get("metrics") or {}
        out["agent"] = {
            "connected": agent["connected"], "version": agent.get("version"),
            "platform": agent.get("platform"), "policy": agent.get("policy"),
            "commands": agent.get("commands", []), "last_connected": agent.get("last_connected"),
        }
        if m.get("boot_time"):
            out["uptime_since"] = m["boot_time"]
        if m.get("wifi"):
            out["wifi"] = m["wifi"]
        out["metrics"] = m or None
    return out


def mark_seen(dev: dict, ip: str | None, source: str) -> tuple[dict, bool]:
    """Atualiza presença. Retorna (dispositivo, voltou_online)."""
    t = now()
    sources = list(dict.fromkeys([*(dev.get("sources") or []), source]))
    was_offline = not dev.get("online")
    fields: dict[str, Any] = {"last_seen": t, "online": 1, "sources": sources}
    if ip:
        fields["ip"] = ip
    if was_offline:
        fields["online_since"] = t
    return update(dev["id"], **fields), was_offline
