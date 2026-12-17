"""Ações de controle reutilizadas pela API, pelo Dan Control e pelas automações."""
from __future__ import annotations

from . import devices
from .integrations.adb import KEYS, AdbError, adb, serial_for
from .integrations.agent import AgentError, agents
from .integrations.network import send_wol


class ControlError(Exception):
    pass


MEDIA_ACTIONS = {"play_pause", "next", "prev", "stop"}


def _device(device_id: str) -> dict:
    dev = devices.get(device_id)
    if not dev:
        raise ControlError("Dispositivo não encontrado.")
    return dev


def _adb_serial(dev: dict) -> str | None:
    s = serial_for(dev)
    return s if s and adb.states.get(s) == "device" else None


async def volume(device_id: str, level: int | None = None, delta: int | None = None,
                 mute: bool | None = None) -> dict:
    dev = _device(device_id)
    session = agents.by_device(device_id)
    try:
        if session:
            params = {k: v for k, v in {"level": level, "delta": delta, "mute": mute}.items() if v is not None}
            return await session.request("volume.set" if params else "volume.get", params)
        if (serial := _adb_serial(dev)):
            if mute is not None:
                await adb.key(serial, "mute")
            elif delta:
                for _ in range(min(abs(delta) // 5 or 1, 10)):
                    await adb.key(serial, "vol_up" if delta > 0 else "vol_down")
            elif level is not None:
                raise ControlError("Via ADB só é possível subir/baixar o volume em passos.")
            return {"via": "adb"}
    except (AgentError, AdbError) as exc:
        raise ControlError(str(exc))
    raise ControlError("Nenhuma integração de volume disponível para este dispositivo.")


async def media(device_id: str, action: str) -> dict:
    if action not in MEDIA_ACTIONS | {"rewind", "forward"}:
        raise ControlError("Ação de mídia inválida.")
    dev = _device(device_id)
    session = agents.by_device(device_id)
    try:
        if session:
            return await session.request("media", {"action": action})
        if (serial := _adb_serial(dev)):
            await adb.key(serial, action)
            return {"via": "adb"}
    except (AgentError, AdbError) as exc:
        raise ControlError(str(exc))
    raise ControlError("Nenhuma integração de mídia disponível para este dispositivo.")


async def key(device_id: str, key_name: str) -> dict:
    dev = _device(device_id)
    if key_name not in KEYS:
        raise ControlError("Tecla inválida.")
    serial = _adb_serial(dev)
    if not serial:
        raise ControlError("Navegação disponível apenas via ADB conectado.")
    try:
        await adb.key(serial, key_name)
    except AdbError as exc:
        raise ControlError(str(exc))
    return {"via": "adb"}


async def power(device_id: str, action: str) -> dict:
    dev = _device(device_id)
    if action == "wake":
        if not dev.get("mac"):
            raise ControlError("MAC desconhecido: impossível enviar Wake-on-LAN.")
        send_wol(dev["mac"])
        return {"via": "wol", "message": "Pacote Wake-on-LAN enviado."}
    if action not in ("shutdown", "restart", "cancel", "sleep"):
        raise ControlError("Ação de energia inválida.")
    session = agents.by_device(device_id)
    try:
        if session:
            return await session.request("power", {"action": action})
        if (serial := _adb_serial(dev)) and action in ("shutdown", "sleep"):
            await adb.key(serial, "sleep")
            return {"via": "adb"}
    except (AgentError, AdbError) as exc:
        raise ControlError(str(exc))
    raise ControlError("Nenhuma integração de energia disponível.")


async def command(device_id: str, name: str) -> dict:
    session = agents.by_device(device_id)
    if not session:
        raise ControlError("Agente não conectado.")
    try:
        return await session.request("command.run", {"name": name}, timeout=130)
    except AgentError as exc:
        raise ControlError(str(exc))
