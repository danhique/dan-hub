"""Dan Share — armazenamento compartilhado no servidor e transferências.

Fluxos:
  * navegador ⇄ hub      upload/download HTTP (celular, tablet, qualquer navegador)
  * hub → agente         envio em blocos pelo WebSocket do agente (TLS)
  * agente → hub         o agente envia um arquivo da sua pasta compartilhada
  * hub → Android (ADB)  adb push para /sdcard/Download/DanHub

Nada passa pela internet: o tráfego fica na LAN.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from .config import settings
from .db import get_db, now
from .events import bus

log = logging.getLogger("danhub.share")
CHUNK = 256 * 1024
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class ShareError(Exception):
    pass


# ---------------------------------------------------------------- caminhos seguros
def root() -> Path:
    return settings.share_dir.resolve()


def safe_path(rel: str) -> Path:
    rel = (rel or "").replace("\\", "/").strip("/")
    p = (root() / rel).resolve()
    if p != root() and root() not in p.parents:
        raise ShareError("Caminho fora da pasta compartilhada.")
    return p


def clean_name(name: str) -> str:
    name = _INVALID.sub("_", os.path.basename(name.replace("\\", "/"))).strip(". ")
    return name[:180] or "arquivo"


def unique_path(folder: Path, name: str) -> Path:
    candidate = folder / name
    stem, suffix = os.path.splitext(name)
    i = 1
    while candidate.exists():
        candidate = folder / f"{stem} ({i}){suffix}"
        i += 1
    return candidate


def rel(p: Path) -> str:
    return p.resolve().relative_to(root()).as_posix()


def list_dir(rel_path: str) -> dict:
    folder = safe_path(rel_path)
    if not folder.is_dir():
        raise ShareError("Pasta não encontrada.")
    items = []
    for entry in sorted(folder.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
        if entry.name.startswith(".danhub-part"):
            continue
        st = entry.stat()
        items.append({"name": entry.name, "path": rel(entry), "is_dir": entry.is_dir(),
                      "size": st.st_size if entry.is_file() else None, "modified": st.st_mtime,
                      "kind": _kind(entry.name) if entry.is_file() else "folder"})
    usage = shutil.disk_usage(root())
    return {"path": rel(folder) if folder != root() else "", "items": items,
            "disk": {"total": usage.total, "free": usage.free}}


def _kind(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    for kind, exts in {
        "image": "jpg jpeg png gif webp heic bmp svg", "video": "mp4 mkv avi mov webm m4v",
        "audio": "mp3 wav flac ogg m4a aac opus", "document": "pdf doc docx xls xlsx ppt pptx txt md odt csv",
        "archive": "zip rar 7z tar gz", "apk": "apk",
    }.items():
        if ext in exts.split():
            return kind
    return "file"


# ---------------------------------------------------------------- registro de transferências
class Transfer:
    def __init__(self, direction: str, source: str, target: str, filename: str, size: int, user: str | None):
        self.id = uuid.uuid4().hex
        self.direction, self.source, self.target = direction, source, target
        self.filename, self.size, self.user = filename, size, user
        self.transferred = 0
        self.status = "running"
        self.error: str | None = None
        self.cancelled = False
        self.created = now()
        self._last_emit = 0.0
        # estado de recepção (agente → hub)
        self.fh = None
        self.part_path: Path | None = None
        self.final_dir: Path | None = None
        self.hasher = hashlib.sha256()
        self.agent_session = None
        self.done = asyncio.Event()
        get_db().execute(
            "INSERT INTO transfers(id,direction,source,target,filename,size,status,created_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (self.id, direction, source, target, filename, size, "running", user, self.created))

    def public(self) -> dict:
        return {"id": self.id, "direction": self.direction, "source": self.source, "target": self.target,
                "filename": self.filename, "size": self.size, "transferred": self.transferred,
                "status": self.status, "error": self.error, "created_at": self.created, "created_by": self.user}

    async def progress(self, force: bool = False) -> None:
        t = time.time()
        if force or t - self._last_emit > 0.25:
            self._last_emit = t
            await bus.broadcast({"type": "transfer.updated", "transfer": self.public()})

    async def finish(self, status: str, error: str | None = None, sha: str | None = None) -> None:
        self.status, self.error = status, error
        get_db().execute("UPDATE transfers SET status=?, transferred=?, size=?, error=?, sha256=?, finished_at=?, "
                         "target=?, filename=? WHERE id=?",
                         (status, self.transferred, self.size, error, sha, now(), self.target, self.filename, self.id))
        await self.progress(force=True)
        verb = {"done": "concluída", "cancelled": "cancelada", "failed": "falhou"}[status]
        await bus.emit(f"transfer.{status}", f"Transferência {verb}: {self.filename} ({self.source} → {self.target})"
                       + (f" — {error}" if error else ""), category="share", actor=self.user,
                       data={"transfer_id": self.id, "direction": self.direction})
        self.done.set()


class TransferManager:
    def __init__(self) -> None:
        self.active: dict[str, Transfer] = {}

    def history(self, limit: int = 200) -> list[dict]:
        rows = get_db().all("SELECT * FROM transfers ORDER BY created_at DESC LIMIT ?", (limit,))
        for r in rows:
            if r["id"] in self.active:
                r.update(self.active[r["id"]].public())
        return rows

    async def cancel(self, transfer_id: str) -> bool:
        t = self.active.get(transfer_id)
        if not t:
            return False
        t.cancelled = True
        if t.agent_session is not None:
            try:
                await t.agent_session.send({"type": "file.cancel", "id": t.id})
            except Exception:
                pass
        if t.direction == "pull":
            await self._abort_receive(t, "cancelled")
        return True

    # -------------------------------------------- navegador → hub (upload)
    def start_upload(self, filename: str, size: int, folder: str, user: str) -> Transfer:
        t = Transfer("upload", f"navegador ({user})", f"Hub:/{folder}", filename, size, user)
        self.active[t.id] = t
        return t

    async def end_upload(self, t: Transfer, status: str, error: str | None = None, sha: str | None = None) -> None:
        self.active.pop(t.id, None)
        await t.finish(status, error, sha)

    # -------------------------------------------- hub → agente
    async def push_to_agent(self, session, rel_path: str, user: str, subfolder: str = "", open_after: bool = False) -> Transfer:
        src = safe_path(rel_path)
        if not src.is_file():
            raise ShareError("Arquivo não encontrado no Hub.")
        size = src.stat().st_size
        t = Transfer("push", "Hub", session.hostname, src.name, size, user)
        t.agent_session = session
        self.active[t.id] = t
        asyncio.create_task(self._push_task(t, session, src, subfolder, open_after))
        return t

    async def _push_task(self, t: Transfer, session, src: Path, subfolder: str, open_after: bool = False) -> None:
        from .integrations.agent import BIN_FILE
        header = bytes([BIN_FILE]) + uuid.UUID(t.id).bytes
        try:
            await session.send({"type": "file.begin", "id": t.id, "name": src.name, "size": t.size,
                                "subfolder": subfolder, "open": open_after})
            with open(src, "rb") as fh:
                while True:
                    if t.cancelled:
                        raise asyncio.CancelledError
                    block = await asyncio.to_thread(fh.read, CHUNK)
                    if not block:
                        break
                    t.hasher.update(block)
                    await session.send_bytes(header + block)
                    t.transferred += len(block)
                    await t.progress()
            await session.send({"type": "file.end", "id": t.id, "sha256": t.hasher.hexdigest()})
            try:
                await asyncio.wait_for(t.done.wait(), 120)  # agente confirma com file.saved
            except asyncio.TimeoutError:
                await t.finish("failed", "Agente não confirmou o recebimento.")
        except asyncio.CancelledError:
            await t.finish("cancelled")
        except Exception as exc:
            if not t.done.is_set():
                await t.finish("failed", str(exc))
        finally:
            self.active.pop(t.id, None)

    # -------------------------------------------- agente → hub
    async def pull_from_agent(self, session, remote_path: str, user: str) -> Transfer:
        name = clean_name(remote_path.replace("\\", "/").rsplit("/", 1)[-1])
        t = Transfer("pull", session.hostname, "Hub:/Recebidos", name, 0, user)
        t.agent_session = session
        t.final_dir = safe_path(f"Recebidos/{clean_name(session.hostname)}")
        self.active[t.id] = t
        await session.send({"type": "file.fetch", "id": t.id, "path": remote_path})
        return t

    async def on_agent_offer(self, session, m: dict) -> None:
        """O aparelho quer ENVIAR um arquivo ao Hub (ex.: 'Compartilhar' no celular)."""
        if not session.policy.get("allow_file_send", True):
            return
        name = clean_name(m.get("name") or "arquivo")
        size = int(m.get("size") or 0)
        if size > settings.max_upload_mb * 1024 * 1024:
            await session.send({"type": "file.rejected", "ref": m.get("ref"), "error": "Arquivo maior que o limite."})
            return
        t = Transfer("pull", session.hostname, "Hub:/Recebidos", name, size, session.hostname)
        t.agent_session = session
        t.final_dir = safe_path(f"Recebidos/{clean_name(session.hostname)}")
        self.active[t.id] = t
        await session.send({"type": "file.accepted", "ref": m.get("ref"), "id": t.id})
        await t.progress(force=True)

    async def on_agent_message(self, session, m: dict) -> None:
        if m.get("type") == "file.offer":
            await self.on_agent_offer(session, m)
            return
        t = self.active.get(m.get("id", ""))
        if not t or t.agent_session is not session:
            return
        kind = m["type"]
        if kind == "file.begin" and t.direction == "pull":
            t.size = int(m.get("size") or 0)
            t.filename = clean_name(m.get("name") or t.filename)
            t.final_dir.mkdir(parents=True, exist_ok=True)
            t.part_path = t.final_dir / f".danhub-part-{t.id}"
            t.fh = open(t.part_path, "wb")
            await t.progress(force=True)
        elif kind == "file.end" and t.direction == "pull":
            if t.fh:
                t.fh.close()
                t.fh = None
            digest = t.hasher.hexdigest()
            if m.get("sha256") and m["sha256"] != digest:
                await self._abort_receive(t, "failed", "Arquivo corrompido (hash não confere).")
                return
            final = unique_path(t.final_dir, t.filename)
            os.replace(t.part_path, final)
            t.target = f"Hub:/{rel(final)}"
            self.active.pop(t.id, None)
            await t.finish("done", sha=digest)
            await bus.emit("file.received", f"Arquivo recebido de {session.hostname}: {final.name}",
                           category="share", device_id=session.device_id, data={"path": rel(final)})
        elif kind == "file.saved" and t.direction == "push":
            t.target = f"{session.hostname}:{m.get('path', '')}"
            if not t.done.is_set():
                await t.finish("done", sha=t.hasher.hexdigest())
        elif kind == "file.error":
            if t.direction == "pull":
                await self._abort_receive(t, "failed", m.get("error"))
            elif not t.done.is_set():
                t.cancelled = True
                await t.finish("failed", m.get("error"))

    async def on_agent_chunk(self, session, transfer_id: str, data: bytes) -> None:
        t = self.active.get(transfer_id)
        if not t or t.agent_session is not session or t.direction != "pull" or not t.fh:
            return
        await asyncio.to_thread(t.fh.write, data)
        t.hasher.update(data)
        t.transferred += len(data)
        if t.size and t.transferred > t.size:
            await self._abort_receive(t, "failed", "Tamanho excedido.")
            return
        await t.progress()

    async def _abort_receive(self, t: Transfer, status: str, error: str | None = None) -> None:
        if t.fh:
            t.fh.close()
            t.fh = None
        if t.part_path and t.part_path.exists():
            t.part_path.unlink(missing_ok=True)
        self.active.pop(t.id, None)
        if not t.done.is_set():
            await t.finish(status, error)

    async def on_agent_disconnect(self, session) -> None:
        for t in list(self.active.values()):
            if t.agent_session is session:
                t.cancelled = True
                if t.direction == "pull":
                    await self._abort_receive(t, "failed", "Agente desconectado.")
                elif not t.done.is_set():
                    await t.finish("failed", "Agente desconectado.")

    # -------------------------------------------- hub → Android (ADB)
    async def push_adb(self, serial: str, device_name: str, rel_path: str, user: str) -> Transfer:
        from .integrations.adb import adb
        src = safe_path(rel_path)
        if not src.is_file():
            raise ShareError("Arquivo não encontrado no Hub.")
        t = Transfer("adb", "Hub", device_name, src.name, src.stat().st_size, user)
        self.active[t.id] = t

        async def task():
            try:
                dest = await adb.push(serial, src)
                t.transferred = t.size
                t.target = f"{device_name}:{dest}"
                await t.finish("done")
            except Exception as exc:
                await t.finish("failed", str(exc))
            finally:
                self.active.pop(t.id, None)

        asyncio.create_task(task())
        return t


transfers = TransferManager()


def cleanup_partials() -> None:
    for p in root().rglob(".danhub-part*"):
        try:
            p.unlink()
        except OSError:
            pass
    get_db().execute("UPDATE transfers SET status='failed', error='Servidor reiniciado' WHERE status='running'")
