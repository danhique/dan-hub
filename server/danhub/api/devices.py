"""Dispositivos, descoberta e controle."""
from __future__ import annotations

import ipaddress

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import control, devices
from ..discovery.classify import DEVICE_TYPES
from ..discovery.scanner import scanner
from ..events import audit, bus
from ..integrations.adb import AdbError, adb, serial_for
from ..integrations.agent import AgentError, agents
from ..security import client_ip, current_user, require, verify_confirmation

router = APIRouter(prefix="/api", tags=["devices"])


def _get(device_id: str) -> dict:
    dev = devices.get(device_id)
    if not dev:
        raise HTTPException(404, "Dispositivo não encontrado.")
    return dev


async def _push(dev_id: str) -> dict:
    out = devices.serialize(devices.get(dev_id))
    await bus.broadcast({"type": "device.updated", "device": out})
    return out


@router.get("/devices")
async def list_devices(user: dict = Depends(current_user)):
    return [devices.serialize(d) for d in devices.all_devices()]


@router.get("/device-types")
async def device_types(user: dict = Depends(current_user)):
    return DEVICE_TYPES


@router.get("/devices/{device_id}")
async def get_device(device_id: str, user: dict = Depends(current_user)):
    return devices.serialize(_get(device_id))


class ManualDeviceIn(BaseModel):
    ip: str
    name: str = Field(min_length=1, max_length=60)
    device_type: str = "unknown"
    mac: str | None = None


@router.post("/devices")
async def add_device(body: ManualDeviceIn, request: Request, user: dict = Depends(require("operator"))):
    try:
        ip = str(ipaddress.ip_address(body.ip.strip()))
    except ValueError:
        raise HTTPException(400, "IP inválido.")
    if body.device_type not in DEVICE_TYPES:
        raise HTTPException(400, "Tipo inválido.")
    from ..discovery.netinfo import normalize_mac
    mac = normalize_mac(body.mac) if body.mac else None
    if devices.find(mac=mac, ip=ip):
        raise HTTPException(409, "Já existe um dispositivo com esse IP/MAC.")
    dev = devices.create(ip=ip, mac=mac, custom_name=body.name, device_type=body.device_type,
                         type_locked=1, manual=1, online=0, sources=["manual"])
    await audit("device.manual", f"Dispositivo cadastrado manualmente: {body.name} ({ip})", user, client_ip(request),
                device_id=dev["id"])
    scanner.trigger()
    return await _push(dev["id"])


class DevicePatch(BaseModel):
    custom_name: str | None = Field(default=None, max_length=60)
    device_type: str | None = None
    notes: str | None = Field(default=None, max_length=500)
    adb_serial: str | None = Field(default=None, max_length=60)


@router.patch("/devices/{device_id}")
async def patch_device(device_id: str, body: DevicePatch, request: Request, user: dict = Depends(require("operator"))):
    dev = _get(device_id)
    fields: dict = {}
    if body.custom_name is not None:
        fields["custom_name"] = body.custom_name.strip() or None
    if body.device_type is not None:
        if body.device_type not in DEVICE_TYPES:
            raise HTTPException(400, "Tipo inválido.")
        fields["device_type"] = body.device_type
        fields["type_locked"] = 1
    if body.notes is not None:
        fields["notes"] = body.notes
    if body.adb_serial is not None:
        info = dict(dev.get("info") or {})
        if body.adb_serial:
            info["adb_serial"] = body.adb_serial.strip()
        else:
            info.pop("adb_serial", None)
        fields["info"] = info
    devices.update(device_id, **fields)
    await audit("device.edited", f"Dispositivo editado: {devices.display_name(devices.get(device_id))}", user,
                client_ip(request), device_id=device_id)
    return await _push(device_id)


@router.delete("/devices/{device_id}")
async def delete_device(device_id: str, request: Request, user: dict = Depends(require("operator"))):
    dev = _get(device_id)
    devices.delete(device_id)
    await audit("device.deleted", f"Dispositivo removido: {devices.display_name(dev)}", user, client_ip(request))
    await bus.broadcast({"type": "device.removed", "id": device_id})
    return {"ok": True}


# ------------------------------------------------------------------ descoberta
@router.get("/scan")
async def scan_status(user: dict = Depends(current_user)):
    return scanner.status()


@router.post("/scan")
async def scan_now(request: Request, user: dict = Depends(require("operator"))):
    scanner.trigger()
    await audit("scan.manual", "Varredura manual solicitada", user, client_ip(request))
    return scanner.status()


# ------------------------------------------------------------------ agente: dados
def _agent(device_id: str):
    s = agents.by_device(device_id)
    if not s:
        raise HTTPException(409, "Agente Dan Hub não conectado neste dispositivo.")
    return s


@router.get("/devices/{device_id}/processes")
async def processes(device_id: str, user: dict = Depends(current_user)):
    try:
        return await _agent(device_id).request("processes", {"limit": 40})
    except AgentError as exc:
        raise HTTPException(502, str(exc))


@router.get("/devices/{device_id}/history")
async def metric_history(device_id: str, user: dict = Depends(current_user)):
    s = agents.by_device(device_id)
    return list(s.history) if s else []


# ------------------------------------------------------------------ controle
async def _ctl(coro, user, request, kind, msg, device_id):
    try:
        result = await coro
    except control.ControlError as exc:
        raise HTTPException(409, str(exc))
    await audit(kind, msg, user, client_ip(request), device_id=device_id)
    return result


class VolumeIn(BaseModel):
    level: int | None = Field(default=None, ge=0, le=100)
    delta: int | None = Field(default=None, ge=-100, le=100)
    mute: bool | None = None


@router.get("/devices/{device_id}/volume")
async def get_volume(device_id: str, user: dict = Depends(current_user)):
    try:
        return await control.volume(device_id)
    except control.ControlError as exc:
        raise HTTPException(409, str(exc))


@router.post("/devices/{device_id}/volume")
async def set_volume(device_id: str, body: VolumeIn, request: Request, user: dict = Depends(require("operator"))):
    _get(device_id)
    try:
        return await control.volume(device_id, body.level, body.delta, body.mute)
    except control.ControlError as exc:
        raise HTTPException(409, str(exc))


class MediaIn(BaseModel):
    action: str


@router.post("/devices/{device_id}/media")
async def media(device_id: str, body: MediaIn, request: Request, user: dict = Depends(require("operator"))):
    _get(device_id)
    try:
        return await control.media(device_id, body.action)
    except control.ControlError as exc:
        raise HTTPException(409, str(exc))


class KeyIn(BaseModel):
    key: str


@router.post("/devices/{device_id}/key")
async def key(device_id: str, body: KeyIn, user: dict = Depends(require("operator"))):
    _get(device_id)
    try:
        return await control.key(device_id, body.key)
    except control.ControlError as exc:
        raise HTTPException(409, str(exc))


class PowerIn(BaseModel):
    action: str
    confirm: str | None = None


@router.post("/devices/{device_id}/power")
async def power(device_id: str, body: PowerIn, request: Request, user: dict = Depends(require("operator"))):
    dev = _get(device_id)
    if body.action != "wake":
        verify_confirmation(user, body.confirm, client_ip(request))
    labels = {"wake": "ligar (Wake-on-LAN)", "shutdown": "desligar", "restart": "reiniciar",
              "cancel": "cancelar desligamento", "sleep": "suspender"}
    return await _ctl(control.power(device_id, body.action), user, request, "device.power",
                      f"Energia: {labels.get(body.action, body.action)} em {devices.display_name(dev)}", device_id)


class CommandIn(BaseModel):
    name: str
    confirm: str | None = None


@router.post("/devices/{device_id}/command")
async def run_command(device_id: str, body: CommandIn, request: Request, user: dict = Depends(require("admin"))):
    dev = _get(device_id)
    verify_confirmation(user, body.confirm, client_ip(request))
    return await _ctl(control.command(device_id, body.name), user, request, "device.command",
                      f"Comando '{body.name}' executado em {devices.display_name(dev)}", device_id)


# ------------------------------------------------------------------ ADB
class AdbConnectIn(BaseModel):
    confirm: str | None = None
    pair_code: str | None = None
    pair_port: int | None = None


@router.post("/devices/{device_id}/adb/connect")
async def adb_connect(device_id: str, body: AdbConnectIn, request: Request, user: dict = Depends(require("admin"))):
    dev = _get(device_id)
    verify_confirmation(user, body.confirm, client_ip(request))
    serial = serial_for(dev)
    if not serial:
        raise HTTPException(400, "Dispositivo sem IP.")
    try:
        if body.pair_code and body.pair_port:
            out = await adb.pair(f"{dev['ip']}:{body.pair_port}", body.pair_code)
            if "success" not in out.lower():
                raise HTTPException(409, f"Pareamento ADB falhou: {out[:200]}")
        state = await adb.connect(serial)
    except AdbError as exc:
        raise HTTPException(409, str(exc))
    await audit("adb.connect", f"ADB conectado a {devices.display_name(dev)} ({serial}): {state}", user,
                client_ip(request), device_id=device_id)
    return {"state": state, "device": await _push(device_id)}


@router.post("/devices/{device_id}/adb/disconnect")
async def adb_disconnect(device_id: str, request: Request, user: dict = Depends(require("admin"))):
    dev = _get(device_id)
    try:
        await adb.disconnect(serial_for(dev))
    except AdbError as exc:
        raise HTTPException(409, str(exc))
    await audit("adb.disconnect", f"ADB desconectado de {devices.display_name(dev)}", user, client_ip(request),
                device_id=device_id)
    return await _push(device_id)


@router.get("/devices/{device_id}/adb/info")
async def adb_info(device_id: str, user: dict = Depends(current_user)):
    dev = _get(device_id)
    try:
        return await adb.info(serial_for(dev))
    except AdbError as exc:
        raise HTTPException(409, str(exc))
