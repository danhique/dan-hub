"""Integração ADB (experimental) para TV Boxes, Android TV e celulares Android.

Requisitos:
  * ``adb`` (Android Platform Tools) instalado no servidor e no PATH;
  * "Depuração USB/ADB pela rede" ativada no aparelho;
  * aceitar, NA TELA DO APARELHO, o pedido de autorização da chave RSA do Dan Hub.

Sem essa aceitação física o aparelho recusa os comandos — é a camada de
consentimento do próprio Android. ADB concede controle amplo, por isso no Dan
Hub só administradores conectam e cada conexão exige PIN.
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time
from pathlib import Path

from .base import Cap, Integration

log = logging.getLogger("danhub.adb")

KEYS = {
    "up": 19, "down": 20, "left": 21, "right": 22, "ok": 23, "back": 4, "home": 3, "menu": 82,
    "vol_up": 24, "vol_down": 25, "mute": 164, "play_pause": 85, "next": 87, "prev": 88,
    "rewind": 89, "forward": 90, "stop": 86, "power": 26, "sleep": 223, "wakeup": 224,
    "ch_up": 166, "ch_down": 167, "settings": 176, "input": 178, "search": 84,
}
ANDROID_TYPES = {"tv", "tvbox", "phone", "tablet"}


class AdbError(Exception):
    pass


class AdbBridge:
    def __init__(self) -> None:
        self.binary = shutil.which("adb")
        self.states: dict[str, str] = {}  # serial → device | unauthorized | offline
        self._task: asyncio.Task | None = None

    @property
    def available(self) -> bool:
        return bool(self.binary)

    async def run(self, *args: str, timeout: float = 15) -> str:
        if not self.binary:
            raise AdbError("ADB não está instalado no servidor (instale o Android Platform Tools).")
        proc = await asyncio.create_subprocess_exec(self.binary, *args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise AdbError("ADB não respondeu a tempo.")
        return out.decode("utf-8", "replace").strip()

    async def refresh(self) -> None:
        if not self.binary:
            return
        out = await self.run("devices")
        states = {}
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                states[parts[0]] = parts[1]
        self.states = states

    async def _loop(self) -> None:
        while True:
            try:
                await self.refresh()
            except Exception:
                pass
            await asyncio.sleep(15)

    def start(self) -> None:
        if self.binary and not self._task:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    # ---------------------------------------------------------------- operações
    async def connect(self, serial: str) -> str:
        out = await self.run("connect", serial, timeout=20)
        await asyncio.sleep(1)
        await self.refresh()
        state = self.states.get(serial)
        if state == "device":
            return "connected"
        if state == "unauthorized" or "authenticate" in out.lower():
            return "unauthorized"
        raise AdbError(f"Não foi possível conectar: {out[:200]}")

    async def pair(self, host_port: str, code: str) -> str:
        """Android 11+: 'Depuração por Wi‑Fi' → 'Parear dispositivo com código'."""
        if not re.fullmatch(r"\d{6}", code):
            raise AdbError("O código de pareamento tem 6 dígitos.")
        return await self.run("pair", host_port, code, timeout=30)

    async def disconnect(self, serial: str) -> None:
        await self.run("disconnect", serial)
        await self.refresh()

    def _require(self, serial: str) -> None:
        if self.states.get(serial) != "device":
            raise AdbError("Aparelho não conectado/autorizado via ADB.")

    async def key(self, serial: str, key: str) -> None:
        if key not in KEYS:
            raise AdbError("Tecla desconhecida.")
        self._require(serial)
        await self.run("-s", serial, "shell", "input", "keyevent", str(KEYS[key]))

    async def text(self, serial: str, text: str) -> None:
        self._require(serial)
        safe = re.sub(r"[^\w@.,\-]", "", text.replace(" ", "%s"))[:200]  # input text não aceita metacaracteres
        await self.run("-s", serial, "shell", "input", "text", safe)

    async def info(self, serial: str) -> dict:
        self._require(serial)
        props = {}
        for key, prop in (("manufacturer", "ro.product.manufacturer"), ("model", "ro.product.model"),
                          ("android", "ro.build.version.release"), ("sdk", "ro.build.version.sdk")):
            props[key] = await self.run("-s", serial, "shell", "getprop", prop)
        battery = await self.run("-s", serial, "shell", "dumpsys", "battery")
        m = re.search(r"level:\s*(\d+)", battery)
        props["battery"] = int(m.group(1)) if m and "present: true" in battery else None
        return props

    async def push(self, serial: str, local: Path, remote_dir: str = "/sdcard/Download/DanHub") -> str:
        self._require(serial)
        await self.run("-s", serial, "shell", "mkdir", "-p", remote_dir)
        out = await self.run("-s", serial, "push", str(local), f"{remote_dir}/{local.name}", timeout=3600)
        if "error" in out.lower():
            raise AdbError(out[:200])
        return f"{remote_dir}/{local.name}"


adb = AdbBridge()


def serial_for(device: dict) -> str | None:
    ip = device.get("ip")
    if not ip:
        return None
    custom = (device.get("info") or {}).get("adb_serial")
    if custom:
        return custom
    svc = ((device.get("info") or {}).get("mdns") or {}).get("services", {}).get("_adb-tls-connect._tcp")
    if svc and svc.get("port"):
        return f"{ip}:{svc['port']}"
    return f"{ip}:5555"


def is_android_candidate(device: dict) -> bool:
    os_name = (device.get("os") or "").lower()
    services = set(device.get("services") or [])
    return (device.get("device_type") in ANDROID_TYPES and ("android" in os_name or device.get("device_type") in ("tvbox",)))\
        or 5555 in (device.get("open_ports") or []) or "_adb-tls-connect._tcp" in services \
        or "_androidtvremote2._tcp" in services or bool((device.get("info") or {}).get("adb_serial"))


class AdbIntegration(Integration):
    name = "adb"
    label = "ADB (experimental)"

    async def start(self) -> None:
        adb.start()

    async def stop(self) -> None:
        await adb.stop()

    def context(self, device: dict) -> dict:
        if not is_android_candidate(device):
            return {}
        serial = serial_for(device)
        return {"adb": {"installed": adb.available, "serial": serial,
                        "state": adb.states.get(serial or "", "disconnected")}}

    def capabilities(self, device: dict, ctx: dict) -> dict[str, Cap]:
        a = ctx.get("adb")
        if not a:
            return {}
        if not a["installed"]:
            note = "Instale o ADB (Android Platform Tools) no servidor para habilitar."
            return {k: Cap("setup", note) for k in ("navigation", "volume", "media")}
        if a["state"] != "device":
            note = ("Aceite o pedido de depuração na tela do aparelho." if a["state"] == "unauthorized"
                    else "Ative a depuração ADB no aparelho e conecte pelo Dan Hub.")
            return {k: Cap("setup", note) for k in ("navigation", "volume", "media", "files", "power")}
        return {
            "navigation": Cap("available", "Setas, OK, voltar, início, menu."),
            "volume": Cap("available", "Volume +/−, mudo."),
            "media": Cap("available", "Reproduzir/pausar, avançar, retroceder."),
            "power": Cap("limited", "Desligar/standby. Ligar depende do aparelho manter a rede ativa."),
            "files": Cap("available", "Envio para /sdcard/Download/DanHub."),
            "battery": Cap("available" if device.get("device_type") in ("phone", "tablet") else "limited",
                           "Lido via dumpsys battery."),
        }
