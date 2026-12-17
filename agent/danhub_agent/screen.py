"""Dan Screen no agente: consentimento local, indicador visível e captura.

Regras de privacidade (não configuráveis):
  * toda sessão exige "Permitir" clicado NESTE computador; sem resposta em 30 s = recusa;
  * sem interface gráfica para perguntar → recusa;
  * enquanto compartilha, uma janelinha fixa avisa e permite parar.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import platform
import shutil
import subprocess
import threading
import time
from typing import Callable

log = logging.getLogger("danhub.agent.screen")
IS_WINDOWS = platform.system() == "Windows"
CONSENT_TIMEOUT = 30


def _has_tk() -> bool:
    try:
        import tkinter  # noqa: F401
    except Exception:
        return False
    return IS_WINDOWS or platform.system() == "Darwin" or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def screen_support() -> tuple[bool, str | None]:
    try:
        import mss
        from PIL import Image  # noqa: F401
        with mss.mss() as sct:
            if len(sct.monitors) < 2:
                return False, "Nenhum monitor detectado."
    except ImportError:
        return False, "Instale 'mss' e 'pillow' no agente."
    except Exception as exc:
        return False, f"Captura indisponível ({str(exc)[:80]}). Em Linux, use sessão X11."
    if not (_has_tk() or IS_WINDOWS or shutil.which("zenity")):
        return False, "Sem interface gráfica para pedir consentimento."
    return True, None


# ---------------------------------------------------------------- consentimento
def ask_consent(requester: str) -> tuple[bool, str]:
    msg = (f"O usuário \"{requester}\" está pedindo para VER A TELA deste computador pelo Dan Hub.\n\n"
           "Permitir? (Você poderá parar a qualquer momento.)\n"
           f"Sem resposta em {CONSENT_TIMEOUT} s o pedido será recusado.")
    if _has_tk():
        return _tk_consent(msg)
    if IS_WINDOWS:
        import ctypes
        MB_YESNO, MB_ICONQUESTION, MB_TOPMOST, MB_SYSTEMMODAL = 0x4, 0x20, 0x40000, 0x1000
        try:
            fn = ctypes.windll.user32.MessageBoxTimeoutW
            res = fn(None, msg, "Dan Hub — compartilhar tela?", MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SYSTEMMODAL,
                     0, CONSENT_TIMEOUT * 1000)
        except AttributeError:
            res = ctypes.windll.user32.MessageBoxW(None, msg, "Dan Hub — compartilhar tela?",
                                                   MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SYSTEMMODAL)
        return (res == 6, "Permitido" if res == 6 else ("Tempo esgotado" if res == 32000 else "Recusado no computador"))
    if shutil.which("zenity"):
        proc = subprocess.run(["zenity", "--question", "--title=Dan Hub", f"--text={msg}",
                               f"--timeout={CONSENT_TIMEOUT}", "--ok-label=Permitir", "--cancel-label=Recusar"])
        return proc.returncode == 0, "Permitido" if proc.returncode == 0 else "Recusado no computador"
    return False, "Sem interface gráfica para pedir consentimento."


def _tk_consent(msg: str) -> tuple[bool, str]:
    import tkinter as tk
    result = {"ok": False, "reason": "Tempo esgotado"}
    root = tk.Tk()
    root.title("Dan Hub — compartilhar tela?")
    root.attributes("-topmost", True)
    root.configure(bg="#0b1020", padx=22, pady=18)
    root.resizable(False, False)
    tk.Label(root, text="Dan Hub", fg="#22d3ee", bg="#0b1020", font=("Segoe UI", 14, "bold")).pack(anchor="w")
    tk.Label(root, text=msg, fg="#e2e8f0", bg="#0b1020", justify="left", wraplength=380,
             font=("Segoe UI", 10)).pack(anchor="w", pady=(8, 12))
    counter = tk.Label(root, fg="#94a3b8", bg="#0b1020", font=("Segoe UI", 9))
    counter.pack(anchor="w")
    row = tk.Frame(root, bg="#0b1020")
    row.pack(fill="x", pady=(12, 0))

    def decide(ok: bool):
        result.update(ok=ok, reason="Permitido" if ok else "Recusado no computador")
        root.destroy()

    tk.Button(row, text="Recusar", command=lambda: decide(False), width=12).pack(side="right", padx=(8, 0))
    tk.Button(row, text="Permitir", command=lambda: decide(True), width=12, bg="#0891b2", fg="white").pack(side="right")
    deadline = time.time() + CONSENT_TIMEOUT

    def tick():
        left = int(deadline - time.time())
        if left <= 0:
            root.destroy()
            return
        counter.config(text=f"Recusa automática em {left} s")
        root.after(500, tick)

    root.protocol("WM_DELETE_WINDOW", lambda: decide(False))
    tick()
    root.mainloop()
    return result["ok"], result["reason"]


class Indicator:
    """Janela fixa 'Sua tela está sendo compartilhada' com botão Parar."""

    def __init__(self, requester: str, on_stop: Callable[[], None]):
        self.requester, self.on_stop = requester, on_stop
        self._root = None
        self._thread: threading.Thread | None = None

    def show(self) -> bool:
        if not _has_tk():
            return False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return True

    def _run(self) -> None:
        import tkinter as tk
        root = tk.Tk()
        self._root = root
        root.title("Dan Hub")
        root.attributes("-topmost", True)
        root.overrideredirect(True)
        root.configure(bg="#7f1d1d")
        w = root.winfo_screenwidth()
        root.geometry(f"+{w // 2 - 210}+8")
        tk.Label(root, text=f"●  Sua tela está sendo compartilhada com {self.requester} (Dan Hub)",
                 fg="white", bg="#7f1d1d", font=("Segoe UI", 10, "bold"), padx=12, pady=6).pack(side="left")

        def stop():
            self.on_stop()
            self.close()

        tk.Button(root, text="Parar", command=stop, padx=10).pack(side="right", padx=6, pady=4)
        root.mainloop()

    def close(self) -> None:
        if self._root is not None:
            try:
                self._root.after(0, self._root.destroy)
            except Exception:
                pass
            self._root = None


class ScreenStreamer:
    def __init__(self, session_id: str, fps: int, quality: int, max_width: int,
                 send_frame: Callable[[bytes], "asyncio.Future"], loop: asyncio.AbstractEventLoop):
        self.session_id = session_id
        self.fps, self.quality, self.max_width = fps, quality, max_width
        self.send_frame = send_frame
        self.loop = loop
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        import mss
        from PIL import Image
        interval = 1 / self.fps
        pending = None
        with mss.mss() as sct:
            monitor = sct.monitors[1]
            while not self._stop.is_set():
                started = time.time()
                if pending is None or pending.done():  # descarta quadros se a rede estiver lenta
                    shot = sct.grab(monitor)
                    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    if img.width > self.max_width:
                        img = img.resize((self.max_width, int(img.height * self.max_width / img.width)), Image.BILINEAR)
                    buf = io.BytesIO()
                    img.save(buf, "JPEG", quality=self.quality, optimize=False)
                    pending = asyncio.run_coroutine_threadsafe(self.send_frame(buf.getvalue()), self.loop)
                self._stop.wait(max(0.0, interval - (time.time() - started)))
