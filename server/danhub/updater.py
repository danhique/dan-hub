"""Atualização automática do app Windows a partir das Releases do GitHub.

Fluxo: o GitHub Actions publica uma Release com ``DanHub-Setup.exe`` e
``latest.json`` (versão + SHA-256). O Hub instalado consulta a Release mais
recente, baixa o instalador, confere o SHA-256 e o executa em modo silencioso.
O instalador fecha o Dan Hub, atualiza e o abre de novo. O APK Android vem
dentro do instalador, então celulares e TVs se atualizam a partir do Hub.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from . import build_info
from .db import get_db
from .events import bus

log = logging.getLogger("danhub.updater")
CHECK_EVERY = 6 * 3600


def _parse(v: str) -> tuple:
    out = []
    for part in v.lstrip("v").split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


class Updater:
    def __init__(self) -> None:
        self.latest: dict | None = None
        self.last_check: float | None = None
        self.error: str | None = None
        self.state = "idle"  # idle | checking | downloading | installing

    @property
    def supported(self) -> bool:
        return build_info.is_frozen() and os.name == "nt" and bool(build_info.repo())

    def auto_enabled(self) -> bool:
        return bool(get_db().kv_get("auto_update", True))

    def status(self) -> dict:
        cur = build_info.version()
        return {
            "current": cur, "repo": build_info.repo(), "supported": self.supported, "auto": self.auto_enabled(),
            "latest": self.latest, "last_check": self.last_check, "error": self.error, "state": self.state,
            "update_available": bool(self.latest and _parse(self.latest["version"]) > _parse(cur)),
        }

    def _get_json(self, url: str) -> dict:
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "DanHub"})
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 (URL fixa do GitHub)
            return json.loads(r.read())

    async def check(self) -> dict:
        repo = build_info.repo()
        if not repo:
            self.error = "Versão sem repositório de atualização configurado."
            return self.status()
        self.state, self.error = "checking", None
        try:
            rel = await asyncio.to_thread(self._get_json, f"https://api.github.com/repos/{repo}/releases/latest")
            assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
            meta = {}
            if "latest.json" in assets:
                meta = await asyncio.to_thread(self._get_json, assets["latest.json"])
            self.latest = {
                "version": meta.get("version") or rel.get("tag_name", "").lstrip("v"),
                "notes": (rel.get("body") or "")[:2000], "published": rel.get("published_at"),
                "installer_url": assets.get("DanHub-Setup.exe"), "sha256": meta.get("installer_sha256"),
            }
        except Exception as exc:
            self.error = f"Não foi possível consultar atualizações: {exc}"
        finally:
            self.state = "idle"
            self.last_check = time.time()
        return self.status()

    async def apply(self) -> None:
        if not self.supported:
            raise RuntimeError("Atualização automática só funciona no app instalado do Windows.")
        st = self.status()
        if not st["update_available"] or not self.latest.get("installer_url"):
            raise RuntimeError("Nenhuma atualização disponível.")
        self.state = "downloading"
        await bus.broadcast({"type": "update.status", "status": self.status()})
        try:
            path = Path(tempfile.gettempdir()) / "DanHub-Setup-update.exe"
            await asyncio.to_thread(self._download, self.latest["installer_url"], path)
            if self.latest.get("sha256"):
                digest = await asyncio.to_thread(lambda: hashlib.sha256(path.read_bytes()).hexdigest())
                if digest.lower() != self.latest["sha256"].lower():
                    raise RuntimeError("Instalador baixado não confere (SHA-256). Atualização cancelada.")
            self.state = "installing"
            await bus.emit("update.installing", f"Atualizando o Dan Hub para {self.latest['version']}…",
                           category="system")
            await bus.broadcast({"type": "update.status", "status": self.status()})
            await asyncio.sleep(1)
            flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                             creationflags=flags, close_fds=True)
        except Exception as exc:
            self.state = "idle"
            self.error = str(exc)
            raise

    @staticmethod
    def _download(url: str, dest: Path) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": "DanHub"})
        with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as fh:  # noqa: S310
            while chunk := r.read(1024 * 256):
                fh.write(chunk)

    async def loop(self) -> None:
        await asyncio.sleep(60)
        while True:
            if self.supported:
                await self.check()
                st = self.status()
                if st["update_available"]:
                    await bus.broadcast({"type": "update.status", "status": st})
                    if self.auto_enabled():
                        try:
                            await self.apply()
                        except Exception as exc:
                            log.warning("Atualização automática falhou: %s", exc)
            await asyncio.sleep(CHECK_EVERY)


updater = Updater()
