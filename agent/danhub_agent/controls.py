"""Volume, mídia, energia e comandos autorizados — por sistema operacional."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess

from .system import IS_MAC, IS_WINDOWS, NO_WINDOW


class ControlError(Exception):
    pass


# ================================================================== volume
class Volume:
    def __init__(self) -> None:
        self.backend, self.reason = self._detect()

    def _detect(self) -> tuple[str | None, str | None]:
        if IS_WINDOWS:
            try:
                import pycaw.pycaw  # noqa: F401
                return "pycaw", None
            except Exception:
                return None, "Instale 'pycaw' no agente (pip install pycaw)."
        if IS_MAC:
            return "osascript", None
        if shutil.which("pactl"):
            return "pactl", None
        if shutil.which("amixer"):
            return "amixer", None
        return None, "Nenhum controle de áudio encontrado (pactl/amixer)."

    def _endpoint(self):
        from comtypes import CoInitialize
        from pycaw.pycaw import AudioUtilities
        CoInitialize()
        dev = AudioUtilities.GetSpeakers()
        if hasattr(dev, "EndpointVolume"):  # pycaw >= 20240210
            return dev.EndpointVolume
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume
        iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(iface, POINTER(IAudioEndpointVolume))

    def get(self) -> dict:
        if self.backend == "pycaw":
            ep = self._endpoint()
            return {"level": round(ep.GetMasterVolumeLevelScalar() * 100), "muted": bool(ep.GetMute())}
        if self.backend == "pactl":
            out = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
            mute = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
            import re
            m = re.search(r"(\d+)%", out)
            return {"level": int(m.group(1)) if m else None, "muted": "yes" in mute.lower() or "sim" in mute.lower()}
        if self.backend == "amixer":
            out = _run(["amixer", "get", "Master"])
            import re
            m = re.search(r"\[(\d+)%\]", out)
            return {"level": int(m.group(1)) if m else None, "muted": "[off]" in out}
        if self.backend == "osascript":
            out = _run(["osascript", "-e", "get volume settings"])
            import re
            lvl = re.search(r"output volume:(\d+)", out)
            return {"level": int(lvl.group(1)) if lvl else None, "muted": "output muted:true" in out}
        raise ControlError(self.reason or "Volume indisponível.")

    def set(self, level: int | None = None, delta: int | None = None, mute: bool | None = None) -> dict:
        if not self.backend:
            raise ControlError(self.reason or "Volume indisponível.")
        if delta is not None:
            current = self.get().get("level") or 0
            level = max(0, min(100, current + delta))
        if level is not None:
            level = max(0, min(100, int(level)))
            if self.backend == "pycaw":
                self._endpoint().SetMasterVolumeLevelScalar(level / 100, None)
            elif self.backend == "pactl":
                _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"])
            elif self.backend == "amixer":
                _run(["amixer", "-q", "set", "Master", f"{level}%"])
            elif self.backend == "osascript":
                _run(["osascript", "-e", f"set volume output volume {level}"])
        if mute is not None:
            if self.backend == "pycaw":
                self._endpoint().SetMute(1 if mute else 0, None)
            elif self.backend == "pactl":
                _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if mute else "0"])
            elif self.backend == "amixer":
                _run(["amixer", "-q", "set", "Master", "mute" if mute else "unmute"])
            elif self.backend == "osascript":
                _run(["osascript", "-e", f"set volume output muted {'true' if mute else 'false'}"])
        return self.get()


# ================================================================== mídia
_VK = {"play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2}
_PLAYERCTL = {"play_pause": "play-pause", "next": "next", "prev": "previous", "stop": "stop"}


def media_support() -> tuple[bool, str | None]:
    if IS_WINDOWS:
        return True, None
    if not IS_MAC and shutil.which("playerctl"):
        return True, None
    return False, "Instale 'playerctl' (Linux) para controlar players MPRIS." if not IS_MAC else "Não suportado no macOS ainda."


def media(action: str) -> dict:
    if action not in _VK:
        raise ControlError("Ação de mídia não suportada pelo agente.")
    if IS_WINDOWS:
        import ctypes
        vk = _VK[action]
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        return {"ok": True}
    if shutil.which("playerctl"):
        _run(["playerctl", _PLAYERCTL[action]], check=False)
        return {"ok": True}
    raise ControlError(media_support()[1])


# ================================================================== energia
def power(action: str, allowed: bool) -> dict:
    if not allowed:
        raise ControlError("Desligar/reiniciar está bloqueado na política deste computador (allow_power = false).")
    if IS_WINDOWS:
        cmds = {"shutdown": ["shutdown", "/s", "/t", "30", "/c", "Dan Hub: desligamento solicitado. Use 'shutdown /a' para cancelar."],
                "restart": ["shutdown", "/r", "/t", "30", "/c", "Dan Hub: reinício solicitado. Use 'shutdown /a' para cancelar."],
                "cancel": ["shutdown", "/a"],
                "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]}
    elif IS_MAC:
        cmds = {"shutdown": ["osascript", "-e", 'tell app "System Events" to shut down'],
                "restart": ["osascript", "-e", 'tell app "System Events" to restart'],
                "sleep": ["pmset", "sleepnow"]}
    else:
        cmds = {"shutdown": ["shutdown", "-h", "+1", "Dan Hub: desligamento solicitado"],
                "restart": ["shutdown", "-r", "+1", "Dan Hub: reinício solicitado"],
                "cancel": ["shutdown", "-c"],
                "sleep": ["systemctl", "suspend"]}
    if action not in cmds:
        raise ControlError("Ação de energia não suportada neste sistema.")
    out = _run(cmds[action], check=False)
    return {"ok": True, "message": out[:300] or "Solicitado.", "delay_s": 30 if IS_WINDOWS else 60}


# ================================================================== comandos autorizados
def run_command(name: str, commands: dict[str, dict]) -> dict:
    spec = commands.get(name)
    if not spec:
        raise ControlError("Comando não autorizado neste computador.")
    args = [os.path.expandvars(a) for a in spec["cmd"]]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise ControlError(f"Programa não encontrado: {args[0]}")
    except subprocess.TimeoutExpired:
        raise ControlError("Tempo limite (120 s) excedido.")
    return {"returncode": proc.returncode, "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-2000:]}


def _run(args: list[str], check: bool = True) -> str:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise ControlError(f"Programa não encontrado: {args[0]}")
    if check and proc.returncode != 0:
        raise ControlError((proc.stderr or proc.stdout or "falhou").strip()[:200])
    return (proc.stdout or "").strip()


def system_name() -> str:
    return platform.node()
