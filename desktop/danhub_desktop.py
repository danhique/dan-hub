"""Dan Hub para Windows — app de bandeja.

Modos (definidos pelo instalador em ``mode.txt`` ao lado do executável):
  * hub    — este PC é a central: roda o servidor + o agente deste PC (pareado automaticamente).
  * agent  — este PC só é controlado: roda o agente e pareia com o Hub da casa.

Linha de comando (útil para suporte):
  DanHub.exe              abre (ou traz para frente) o app
  DanHub.exe --tray       inicia minimizado na bandeja (usado no login do Windows)
  DanHub.exe --selftest   sobe o servidor, confere /api/health e sai (usado no build)
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "Dan Hub"
HUB_PORT = 8443
LOCAL_PORT = 8442          # HTTP apenas em 127.0.0.1: abre sem aviso de certificado neste PC
SINGLE_PORT = 8441         # trava de instância única (loopback)
IS_WIN = os.name == "nt"


def base_dir() -> Path:
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def res_path(name: str) -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return root / "assets" / name


def app_home() -> Path:
    p = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "DanHub"
    p.mkdir(parents=True, exist_ok=True)
    return p


def mode() -> str:
    f = base_dir() / "mode.txt"
    if f.exists():
        m = f.read_text(encoding="utf-8").strip().lower()
        if m in ("hub", "agent"):
            return m
    return "hub"


def setup_logging() -> None:
    logdir = app_home() / "logs"
    logdir.mkdir(exist_ok=True)
    handler = RotatingFileHandler(logdir / "danhub.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handlers: list = [handler]
    if sys.stderr is not None and getattr(sys.stderr, "isatty", lambda: False)():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


log = logging.getLogger("danhub.desktop")


# ===================================================================== instância única
class SingleInstance:
    def __init__(self) -> None:
        self.sock: socket.socket | None = None
        self.on_activate = lambda: None

    def acquire(self) -> bool:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", SINGLE_PORT))
        except OSError:
            s.close()
            return False
        s.listen(1)
        self.sock = s
        threading.Thread(target=self._serve, daemon=True).start()
        return True

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
                conn.close()
                self.on_activate()
            except OSError:
                return

    @staticmethod
    def signal_existing() -> None:
        try:
            with socket.create_connection(("127.0.0.1", SINGLE_PORT), timeout=2):
                pass
        except OSError:
            pass


# ===================================================================== início com o Windows
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_enabled() -> bool:
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "DanHub")
            return True
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    if not IS_WIN:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, "DanHub", 0, winreg.REG_SZ, f'"{sys.executable}" --tray')
        else:
            try:
                winreg.DeleteValue(k, "DanHub")
            except OSError:
                pass


# ===================================================================== servidor (modo hub)
class HubRunner:
    def __init__(self) -> None:
        self.server = None
        self.local_server = None
        self.ready = threading.Event()
        self.error: str | None = None
        self.banner: list[str] = []

    def start(self) -> None:
        threading.Thread(target=self._run, name="danhub-server", daemon=True).start()

    def _run(self) -> None:
        try:
            import uvicorn
            from danhub.main import build_server
            self.server, self.banner = build_server(port=HUB_PORT, log_level="warning")
            # Segundo listener: HTTP só em 127.0.0.1, sem o ciclo de vida (o principal já roda a descoberta)
            local_cfg = uvicorn.Config(self.server.config.app, host="127.0.0.1", port=LOCAL_PORT,
                                       lifespan="off", log_level="warning")
            self.local_server = uvicorn.Server(local_cfg)

            async def both():
                await asyncio.gather(self.server.serve(), self._wait_then_local())

            asyncio.run(both())
        except Exception as exc:  # porta ocupada, etc.
            self.error = str(exc)
            log.exception("Servidor parou")
            self.ready.set()

    async def _wait_then_local(self) -> None:
        while not self.server.started:
            if self.server.should_exit:
                return
            await asyncio.sleep(0.1)

        async def mark_ready():
            while not self.local_server.started:
                await asyncio.sleep(0.05)
            self.ready.set()

        asyncio.ensure_future(mark_ready())
        await self.local_server.serve()

    def stop(self) -> None:
        for s in (self.local_server, self.server):
            if s:
                s.should_exit = True


# ===================================================================== agente
class AgentRunner:
    def __init__(self) -> None:
        self.agent = None
        self.thread: threading.Thread | None = None
        self.status = "parado"

    def config(self):
        from danhub_agent.config import AgentConfig
        return AgentConfig()

    def start_local(self) -> None:
        """Modo hub: pareia automaticamente com o servidor deste PC."""
        def run():
            from danhub_agent.agent import Agent
            from danhub.config import settings
            from danhub.security import local_pair_key
            cfg = self.config()
            url = f"https://127.0.0.1:{HUB_PORT}"
            try:
                if not cfg.paired or cfg.state.get("hub_url") != url:
                    ok = asyncio.run(Agent(cfg).pair_local(url, local_pair_key()))
                    if not ok:
                        self.status = "pareamento local recusado"
                        return
                self._loop(cfg)
            except Exception as exc:
                self.status = f"erro: {exc}"
                log.exception("Agente local")
        self._spawn(run)

    def start_remote(self) -> None:
        def run():
            cfg = self.config()
            if cfg.paired:
                self._loop(cfg)
            else:
                self.status = "não pareado"
        self._spawn(run)

    def _loop(self, cfg) -> None:
        from danhub_agent.agent import Agent
        self.agent = Agent(cfg)
        self.status = "conectado"
        asyncio.run(self.agent.run_forever())
        self.status = "parado"

    def _spawn(self, fn) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=fn, name="danhub-agent", daemon=True)
        self.thread.start()


# ===================================================================== janela de pareamento (modo agente)
def pairing_window(agent_runner: AgentRunner) -> None:
    """Assistente simples: encontra o Hub na rede, confere o certificado e mostra o código."""
    import tkinter as tk
    from tkinter import messagebox

    from danhub_agent.agent import Agent, open_connection

    root = tk.Tk()
    root.title("Dan Hub — conectar este computador")
    root.configure(bg="#0b1020", padx=24, pady=20)
    root.resizable(False, False)
    try:
        root.iconbitmap(str(res_path("danhub.ico")))
    except Exception:
        pass
    fg, muted = "#e2e8f0", "#94a3b8"
    tk.Label(root, text="Conectar ao Dan Hub", fg="#22d3ee", bg="#0b1020", font=("Segoe UI", 15, "bold")).pack(anchor="w")
    info = tk.Label(root, text="Procurando o Dan Hub na rede…", fg=muted, bg="#0b1020", font=("Segoe UI", 10),
                    justify="left", wraplength=420)
    info.pack(anchor="w", pady=(6, 10))
    url_var = tk.StringVar(value="")
    entry = tk.Entry(root, textvariable=url_var, width=44, font=("Segoe UI", 11))
    entry.pack(anchor="w")
    code_lbl = tk.Label(root, text="", fg="white", bg="#0b1020", font=("Consolas", 34, "bold"))
    code_lbl.pack(pady=(14, 4))
    btn = tk.Button(root, text="Conectar", width=16)
    btn.pack(anchor="e", pady=(10, 0))

    def discover():
        try:
            from danhub_agent.__main__ import discover_hub
            hubs = discover_hub(5)
        except Exception:
            hubs = []
        def done():
            if hubs:
                url_var.set(hubs[0])
                info.config(text="Dan Hub encontrado. Clique em Conectar.")
            else:
                info.config(text="Não encontrei automaticamente. Digite o endereço que aparece no Dan Hub "
                                 "(ex.: https://192.168.0.10:8443).")
                url_var.set("https://")
        root.after(0, done)

    def connect():
        url = url_var.get().strip().rstrip("/")
        if not url.startswith("https://"):
            messagebox.showerror(APP_NAME, "O endereço precisa começar com https://")
            return
        btn.config(state="disabled")
        info.config(text="Conectando…")

        def worker():
            cfg = agent_runner.config()

            async def confirm(fp: str) -> bool:
                ev = threading.Event()
                ans = {"ok": False}

                def ask():
                    ans["ok"] = messagebox.askyesno(
                        APP_NAME, "Confira a impressão digital do Dan Hub:\n\n" + fp +
                        "\n\nEla aparece no Dan Hub em Configurações → Segurança.\nConfere?")
                    ev.set()
                root.after(0, ask)
                await asyncio.to_thread(ev.wait)
                return ans["ok"]

            agent = Agent(cfg)
            orig_print = print

            def show_code(*a, **k):
                text = " ".join(str(x) for x in a)
                if "Código de pareamento" in text:
                    code = text.split(":")[-1].strip()
                    root.after(0, lambda: (code_lbl.config(text=code),
                                           info.config(text="No Dan Hub, vá em Configurações → Agentes e digite "
                                                            "este código para autorizar este computador.")))
            import builtins
            builtins.print = show_code
            try:
                ok = asyncio.run(agent.pair(url, confirm))
            except Exception as exc:
                ok = False
                root.after(0, lambda: info.config(text=f"Não foi possível conectar: {exc}"))
            finally:
                builtins.print = orig_print
            if ok:
                root.after(0, lambda: (messagebox.showinfo(APP_NAME, "Computador conectado ao Dan Hub!"), root.destroy()))
                agent_runner.start_remote()
            else:
                root.after(0, lambda: btn.config(state="normal"))

        threading.Thread(target=worker, daemon=True).start()

    btn.config(command=connect)
    threading.Thread(target=discover, daemon=True).start()
    root.mainloop()


# ===================================================================== abrir a interface
def open_ui(path: str = "/") -> None:
    url = f"http://127.0.0.1:{LOCAL_PORT}{path}"
    if IS_WIN:
        for edge in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                     r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
            if os.path.exists(edge):
                subprocess.Popen([edge, f"--app={url}", "--window-size=1300,850"], close_fds=True)
                return
    webbrowser.open(url)


def lan_url() -> str:
    try:
        from danhub.discovery.netinfo import local_interfaces
        ifaces = local_interfaces()
        if ifaces:
            return f"https://{ifaces[0].ip}:{HUB_PORT}"
    except Exception:
        pass
    return f"https://{socket.gethostname()}:{HUB_PORT}"


# ===================================================================== bandeja
def run_tray(m: str, hub: HubRunner | None, agent: AgentRunner, show: bool) -> None:
    import pystray
    from PIL import Image

    def on_open(icon=None, item=None):
        if m == "hub":
            open_ui()
        elif not agent.config().paired:
            threading.Thread(target=pairing_window, args=(agent,), daemon=True).start()

    def on_copy(icon, item):
        url = lan_url()
        if IS_WIN:
            subprocess.run("clip", input=url.encode("utf-16-le"), check=False, creationflags=0x08000000)
        icon.notify(f"Endereço copiado: {url}", APP_NAME)

    def on_autostart(icon, item):
        set_autostart(not autostart_enabled())

    def on_update(icon, item):
        open_ui("/configuracoes?tab=update")

    def on_folder(icon, item):
        if m == "hub":
            from danhub.config import settings
            target = settings.share_dir
        else:
            target = agent.config().shared_folder
        os.startfile(str(target)) if IS_WIN else webbrowser.open(target.as_uri())

    def on_pair(icon, item):
        threading.Thread(target=pairing_window, args=(agent,), daemon=True).start()

    def on_quit(icon, item):
        icon.stop()

    items = []
    if m == "hub":
        items += [
            pystray.MenuItem("Abrir Dan Hub", on_open, default=True),
            pystray.MenuItem(lambda _: f"No celular: {lan_url()}", None, enabled=False),
            pystray.MenuItem("Copiar endereço para o celular", on_copy),
            pystray.MenuItem("Abrir pasta de arquivos do Hub", on_folder),
            pystray.MenuItem("Atualizações…", on_update),
        ]
    else:
        items += [
            pystray.MenuItem(lambda _: f"Agente: {agent.status}", on_open, default=True),
            pystray.MenuItem("Conectar a um Dan Hub…", on_pair),
            pystray.MenuItem("Abrir pasta compartilhada", on_folder),
        ]
    items += [
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Iniciar com o Windows", on_autostart, checked=lambda _: autostart_enabled()),
        pystray.MenuItem("Sair", on_quit),
    ]
    icon = pystray.Icon("DanHub", Image.open(res_path("icon.png")), APP_NAME, pystray.Menu(*items))

    def setup(ic):
        ic.visible = True
        if hub:
            hub.ready.wait(60)
            if hub.error:
                ic.notify(f"O servidor não iniciou: {hub.error}", APP_NAME)
            elif show:
                open_ui()
            else:
                ic.notify(f"Dan Hub rodando. No celular: {lan_url()}", APP_NAME)
        elif show or not agent.config().paired:
            on_open()

    single.on_activate = on_open
    icon.run(setup)
    if hub:
        hub.stop()
    os._exit(0)


# ===================================================================== selftest (CI)
def selftest() -> int:
    """Nunca bloqueia: qualquer erro vira código de saída (sem janelas de erro)."""
    threading.Timer(150, lambda: os._exit(3)).start()
    try:
        return _selftest()
    except Exception as exc:
        print("ERRO:", exc, flush=True)
        return 2


def _selftest() -> int:
    hub = HubRunner()
    hub.start()
    if not hub.ready.wait(90) or hub.error:
        print("ERRO:", hub.error or "servidor não iniciou", flush=True)
        return 1
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(f"http://127.0.0.1:{LOCAL_PORT}/api/health", timeout=10) as r:
        print("local:", r.read().decode(), flush=True)
    with urllib.request.urlopen(f"https://127.0.0.1:{HUB_PORT}/api/health", timeout=10, context=ctx) as r:
        print("lan:", r.read().decode())
    with urllib.request.urlopen(f"http://127.0.0.1:{LOCAL_PORT}/", timeout=10) as r:
        assert b"Dan Hub" in r.read()
    import danhub_agent.agent  # noqa: F401  (garante que o agente foi empacotado)
    print("SELFTEST OK", flush=True)
    hub.stop()
    time.sleep(1)
    return 0


single = SingleInstance()


def _fix_std_streams() -> None:
    """Executável sem console (Windows): stdout/stderr são None e quebram bibliotecas
    como o uvicorn. Redireciona para um arquivo de log."""
    if sys.stdout is None or sys.stderr is None:
        logdir = app_home() / "logs"
        logdir.mkdir(parents=True, exist_ok=True)
        stream = open(logdir / "console.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream


def main() -> None:
    _fix_std_streams()
    os.environ.setdefault("DANHUB_DATA", str(app_home() / "data"))
    if "--selftest" in sys.argv:
        code = selftest()
        sys.stdout.flush()
        os._exit(code)
    setup_logging()
    if not single.acquire():
        SingleInstance.signal_existing()  # já está aberto: traz a interface
        return
    m = mode()
    log.info("Dan Hub iniciando no modo %s", m)
    agent = AgentRunner()
    hub = None
    if m == "hub":
        hub = HubRunner()
        hub.start()

        def start_agent_when_ready():
            hub.ready.wait(60)
            if not hub.error:
                agent.start_local()
        threading.Thread(target=start_agent_when_ready, daemon=True).start()
    else:
        agent.start_remote()
    run_tray(m, hub, agent, show="--tray" not in sys.argv)


if __name__ == "__main__":
    main()
