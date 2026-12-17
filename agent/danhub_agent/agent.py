"""Núcleo do agente Dan Hub: pareamento, conexão segura e execução de pedidos."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import platform
import ssl
import uuid
from pathlib import Path

from . import __version__
from .config import AgentConfig
from .controls import ControlError, Volume, media, media_support, power, run_command
from .screen import Indicator, ScreenStreamer, ask_consent, screen_support
from .system import MetricsCollector, addresses, platform_info, processes

log = logging.getLogger("danhub.agent")
BIN_FILE, BIN_SCREEN = 1, 2
CHUNK = 256 * 1024


class PinningError(Exception):
    pass


def ws_url(hub_url: str) -> str:
    base = hub_url.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[8:] + "/api/agent/ws"
    if base.startswith("http://"):
        return "ws://" + base[7:] + "/api/agent/ws"
    raise ValueError("URL do Hub deve começar com https:// ou http://")


def _ssl_context(url: str):
    if not url.startswith("wss://"):
        return None
    # A verificação é feita pela impressão digital fixada (certificado autoassinado na LAN)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def peer_fingerprint(ws) -> str:
    sslobj = ws.transport.get_extra_info("ssl_object")
    if sslobj is None:
        return "http"
    der = sslobj.getpeercert(binary_form=True)
    fp = hashlib.sha256(der).hexdigest().upper()
    return ":".join(fp[i:i + 2] for i in range(0, len(fp), 2))


async def open_connection(url: str, expected_fp: str | None):
    from websockets.asyncio.client import connect
    ws = await connect(ws_url(url), ssl=_ssl_context(ws_url(url)), max_size=8 * 1024 * 1024,
                       open_timeout=15, ping_interval=20, ping_timeout=30)
    fp = peer_fingerprint(ws)
    if expected_fp and fp != expected_fp:
        await ws.close()
        raise PinningError(f"Certificado do Hub mudou! Esperado {expected_fp[:23]}…, recebido {fp[:23]}…. "
                           "Possível interceptação. Se você reinstalou o Hub, pareie novamente.")
    return ws, fp


class Agent:
    def __init__(self, cfg: AgentConfig):
        self.cfg = cfg
        self.ws = None
        self._send_lock = asyncio.Lock()
        self.volume = Volume()
        self.metrics = MetricsCollector()
        self.incoming: dict[str, dict] = {}
        self.outgoing_cancel: set[str] = set()
        self.screens: dict[str, tuple[ScreenStreamer, Indicator]] = {}
        self.stop_forever = False

    # ---------------------------------------------------------------- utilidades
    def features(self) -> dict:
        media_ok, media_reason = media_support()
        screen_ok, screen_reason = screen_support()
        return {"volume": bool(self.volume.backend), "volume_reason": self.volume.reason,
                "media": media_ok, "media_reason": media_reason,
                "screen": screen_ok, "screen_reason": screen_reason,
                "temperature": hasattr(__import__("psutil"), "sensors_temperatures")}

    def hello(self, mode: str) -> dict:
        macs, ips = addresses()
        msg = {"type": "hello", "mode": mode, "agent_id": self.cfg.state["agent_id"], "hostname": platform.node(),
               "version": __version__, "platform": platform_info(), "macs": macs, "ips": ips,
               "policy": self.cfg.policy(self.features()), "commands": self.cfg.public_commands()}
        if mode == "auth":
            msg["token"] = self.cfg.state["token"]
        return msg

    async def send(self, msg: dict) -> None:
        async with self._send_lock:
            await self.ws.send(json.dumps(msg))

    async def send_bytes(self, data: bytes) -> None:
        async with self._send_lock:
            await self.ws.send(data)

    # ---------------------------------------------------------------- pareamento
    async def pair(self, hub_url: str, confirm_fp) -> bool:
        ws, fp = await open_connection(hub_url, None)
        if not await confirm_fp(fp):
            await ws.close()
            return False
        self.ws = ws
        await self.send(self.hello("pair"))
        async for raw in ws:
            msg = json.loads(raw)
            if msg["type"] == "pair.code":
                code = msg["code"]
                print("\n" + "=" * 50)
                print("  Código de pareamento:  " + f"{code[:3]} {code[3:]}")
                print("  No Dan Hub: Configurações → Dispositivos autorizados")
                print("  e digite este código para aprovar este computador.")
                print("=" * 50 + "\n  Aguardando aprovação (até 10 min)...", flush=True)
            elif msg["type"] == "pair.approved":
                self.cfg.save_state(token=msg["token"], hub_url=hub_url.rstrip("/"), fingerprint=fp)
                print("  ✓ Pareado com sucesso! Inicie com:  python -m danhub_agent run")
                await ws.close()
                return True
            elif msg["type"] == "pair.rejected":
                print("  ✗ Pareamento recusado ou expirado.")
                await ws.close()
                return False
        return False

    async def pair_local(self, hub_url: str, local_key: str) -> bool:
        """Pareamento automático quando o agente roda no mesmo PC do Hub (app do Windows)."""
        ws, fp = await open_connection(hub_url, None)
        self.ws = ws
        hello = self.hello("pair")
        hello.update(mode="local", local_key=local_key)
        await self.send(hello)
        msg = json.loads(await asyncio.wait_for(ws.recv(), 15))
        await ws.close()
        if msg.get("type") == "pair.approved":
            self.cfg.save_state(token=msg["token"], hub_url=hub_url.rstrip("/"), fingerprint=fp)
            return True
        return False

    # ---------------------------------------------------------------- execução
    async def run_forever(self) -> None:
        backoff = 2
        while not self.stop_forever:
            try:
                await self.session()
                backoff = 2
            except PinningError as exc:
                log.error("%s", exc)
                return
            except Exception as exc:
                log.warning("Conexão com o Hub perdida/indisponível: %s", exc)
            if self.stop_forever:
                return
            log.info("Nova tentativa em %s s", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)

    async def session(self) -> None:
        st = self.cfg.state
        ws, _ = await open_connection(st["hub_url"], st["fingerprint"] if st["fingerprint"] != "http" else None)
        self.ws = ws
        await self.send(self.hello("auth"))
        first = json.loads(await asyncio.wait_for(ws.recv(), 15))
        if first.get("type") != "auth.ok":
            log.error("Hub recusou o agente: %s", first.get("error"))
            self.stop_forever = True
            return
        log.info("Conectado ao Dan Hub %s como %s", st["hub_url"], platform.node())
        metrics_task = asyncio.create_task(self._metrics_loop())
        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    await self._on_binary(raw)
                    continue
                msg = json.loads(raw)
                t = msg.get("type")
                if t == "request":
                    asyncio.create_task(self._on_request(msg))
                elif t and t.startswith("file."):
                    await self._on_file(msg)
                elif t == "screen.start":
                    asyncio.create_task(self._screen_start(msg))
                elif t == "screen.stop":
                    self._screen_stop(msg["id"], notify=False)
                elif t == "revoked":
                    log.error("A autorização deste agente foi revogada no Hub. Pareie novamente.")
                    self.cfg.clear_pairing()
                    self.stop_forever = True
        finally:
            metrics_task.cancel()
            for sid in list(self.screens):
                self._screen_stop(sid, notify=False)
            for inc in self.incoming.values():
                inc["fh"].close()
                Path(inc["part"]).unlink(missing_ok=True)
            self.incoming.clear()

    async def _metrics_loop(self) -> None:
        while True:
            try:
                data = await asyncio.to_thread(self.metrics.collect)
                await self.send({"type": "metrics", "data": data})
            except Exception as exc:
                log.debug("métricas: %s", exc)
            await asyncio.sleep(self.cfg.metrics_interval)

    # ---------------------------------------------------------------- pedidos
    async def _on_request(self, msg: dict) -> None:
        action, p = msg.get("action"), msg.get("params") or {}
        try:
            if action == "info":
                result = {"platform": platform_info(), "policy": self.cfg.policy(self.features())}
            elif action == "processes":
                result = await asyncio.to_thread(processes, int(p.get("limit", 40)))
            elif action == "volume.get":
                result = await asyncio.to_thread(self.volume.get)
            elif action == "volume.set":
                result = await asyncio.to_thread(self.volume.set, p.get("level"), p.get("delta"), p.get("mute"))
            elif action == "media":
                result = await asyncio.to_thread(media, p.get("action", ""))
            elif action == "power":
                log.warning("Pedido de energia recebido: %s", p.get("action"))
                result = await asyncio.to_thread(power, p.get("action", ""), self.cfg.allow_power)
            elif action == "command.run":
                log.warning("Executando comando autorizado: %s", p.get("name"))
                result = await asyncio.to_thread(run_command, p.get("name", ""), self.cfg.commands)
            elif action == "files.list":
                result = self._list_files(p.get("path", ""))
            else:
                raise ControlError(f"Ação desconhecida: {action}")
            await self.send({"type": "response", "req_id": msg["req_id"], "ok": True, "result": result})
        except Exception as exc:
            await self.send({"type": "response", "req_id": msg["req_id"], "ok": False, "error": str(exc)[:300]})

    # ---------------------------------------------------------------- arquivos
    def _safe(self, rel: str) -> Path:
        root = self.cfg.shared_folder
        p = (root / (rel or "").replace("\\", "/").lstrip("/")).resolve()
        if p != root and root not in p.parents:
            raise ControlError("Caminho fora da pasta compartilhada.")
        return p

    def _list_files(self, rel: str) -> dict:
        if not self.cfg.allow_file_send:
            raise ControlError("Listagem/envio de arquivos desativado na política deste computador.")
        folder = self._safe(rel)
        if not folder.is_dir():
            raise ControlError("Pasta não encontrada.")
        items = []
        for e in sorted(folder.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:1000]:
            if e.name.startswith(".danhub-part"):
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            items.append({"name": e.name, "path": e.relative_to(self.cfg.shared_folder).as_posix(),
                          "is_dir": e.is_dir(), "size": st.st_size if e.is_file() else None, "modified": st.st_mtime})
        return {"root": str(self.cfg.shared_folder), "path": "" if folder == self.cfg.shared_folder else
                folder.relative_to(self.cfg.shared_folder).as_posix(), "items": items}

    async def _on_file(self, msg: dict) -> None:
        t, fid = msg["type"], msg.get("id", "")
        if t == "file.begin":
            if not self.cfg.allow_file_receive:
                await self.send({"type": "file.error", "id": fid, "error": "Recebimento desativado neste computador."})
                return
            sub = "".join(c for c in (msg.get("subfolder") or "") if c not in '<>:"/\\|?*').strip(". ")
            folder = self.cfg.shared_folder / "Recebidos" / sub if sub else self.cfg.shared_folder / "Recebidos"
            folder.mkdir(parents=True, exist_ok=True)
            name = "".join(c for c in os.path.basename(msg.get("name", "arquivo")) if c not in '<>:"/\\|?*').strip(". ") or "arquivo"
            part = folder / f".danhub-part-{fid}"
            self.incoming[fid] = {"fh": open(part, "wb"), "part": part, "folder": folder, "name": name,
                                  "hash": hashlib.sha256(), "size": int(msg.get("size") or 0), "got": 0}
        elif t == "file.end":
            inc = self.incoming.pop(fid, None)
            if not inc:
                return
            inc["fh"].close()
            if msg.get("sha256") and msg["sha256"] != inc["hash"].hexdigest():
                inc["part"].unlink(missing_ok=True)
                await self.send({"type": "file.error", "id": fid, "error": "Hash não confere; arquivo descartado."})
                return
            final = inc["folder"] / inc["name"]
            stem, suffix = os.path.splitext(inc["name"])
            i = 1
            while final.exists():
                final = inc["folder"] / f"{stem} ({i}){suffix}"
                i += 1
            os.replace(inc["part"], final)
            log.info("Arquivo recebido: %s", final)
            await self.send({"type": "file.saved", "id": fid, "path": str(final)})
        elif t == "file.cancel":
            self.outgoing_cancel.add(fid)
            inc = self.incoming.pop(fid, None)
            if inc:
                inc["fh"].close()
                inc["part"].unlink(missing_ok=True)
        elif t == "file.fetch":
            asyncio.create_task(self._send_file(fid, msg.get("path", "")))

    async def _on_binary(self, data: bytes) -> None:
        if len(data) < 17 or data[0] != BIN_FILE:
            return
        fid = uuid.UUID(bytes=data[1:17]).hex
        inc = self.incoming.get(fid)
        if not inc:
            return
        payload = data[17:]
        inc["got"] += len(payload)
        if inc["size"] and inc["got"] > inc["size"]:
            inc["fh"].close()
            inc["part"].unlink(missing_ok=True)
            self.incoming.pop(fid, None)
            await self.send({"type": "file.error", "id": fid, "error": "Tamanho excedido."})
            return
        await asyncio.to_thread(inc["fh"].write, payload)
        inc["hash"].update(payload)

    async def _send_file(self, fid: str, rel: str) -> None:
        try:
            if not self.cfg.allow_file_send:
                raise ControlError("Envio de arquivos desativado na política deste computador.")
            path = self._safe(rel)
            if not path.is_file():
                raise ControlError("Arquivo não encontrado na pasta compartilhada.")
            size = path.stat().st_size
            await self.send({"type": "file.begin", "id": fid, "name": path.name, "size": size})
            header = bytes([BIN_FILE]) + uuid.UUID(fid).bytes
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                while True:
                    if fid in self.outgoing_cancel:
                        self.outgoing_cancel.discard(fid)
                        return
                    block = await asyncio.to_thread(fh.read, CHUNK)
                    if not block:
                        break
                    h.update(block)
                    await self.send_bytes(header + block)
            await self.send({"type": "file.end", "id": fid, "sha256": h.hexdigest()})
        except Exception as exc:
            await self.send({"type": "file.error", "id": fid, "error": str(exc)[:300]})

    # ---------------------------------------------------------------- tela
    async def _screen_start(self, msg: dict) -> None:
        sid = msg["id"]
        if not self.cfg.allow_screen:
            await self.send({"type": "screen.denied", "id": sid, "reason": "Desativado na política deste computador."})
            return
        ok, reason = screen_support()
        if not ok:
            await self.send({"type": "screen.denied", "id": sid, "reason": reason})
            return
        requester = str(msg.get("requester", "?"))[:40]
        log.warning("Pedido para ver a tela feito por %s — aguardando consentimento local", requester)
        allowed, why = await asyncio.to_thread(ask_consent, requester)
        if not allowed:
            await self.send({"type": "screen.denied", "id": sid, "reason": why})
            return
        loop = asyncio.get_running_loop()

        async def send_frame(jpeg: bytes):
            await self.send_bytes(bytes([BIN_SCREEN]) + uuid.UUID(sid).bytes + jpeg)

        streamer = ScreenStreamer(sid, int(msg.get("fps", 4)), int(msg.get("quality", 60)),
                                  int(msg.get("max_width", 1600)), send_frame, loop)
        indicator = Indicator(requester, lambda: loop.call_soon_threadsafe(self._screen_stop, sid, True))
        self.screens[sid] = (streamer, indicator)
        indicator.show()
        streamer.start()
        await self.send({"type": "screen.started", "id": sid})
        log.warning("Compartilhando a tela com %s", requester)

    def _screen_stop(self, sid: str, notify: bool) -> None:
        item = self.screens.pop(sid, None)
        if not item:
            return
        item[0].stop()
        item[1].close()
        log.warning("Compartilhamento de tela encerrado")
        if notify and self.ws is not None:
            asyncio.create_task(self.send({"type": "screen.stopped", "id": sid, "reason": "Parado no computador."}))
