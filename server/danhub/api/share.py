"""Dan Share — API de arquivos e transferências."""
from __future__ import annotations

import asyncio
import hashlib
import os
import shutil

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.requests import ClientDisconnect

from .. import devices
from ..config import settings
from ..events import audit, bus
from ..integrations.adb import adb, serial_for
from ..integrations.agent import AgentError, agents
from ..security import client_ip, consume_download_token, current_user, issue_download_token, require
from ..share import ShareError, clean_name, list_dir, rel, root, safe_path, transfers, unique_path

router = APIRouter(prefix="/api/share", tags=["share"])


def _err(exc: Exception):
    raise HTTPException(400, str(exc))


@router.get("/list")
async def list_folder(path: str = "", user: dict = Depends(current_user)):
    try:
        return list_dir(path)
    except ShareError as exc:
        _err(exc)


class FolderIn(BaseModel):
    path: str = ""
    name: str = Field(min_length=1, max_length=120)


@router.post("/folder")
async def create_folder(body: FolderIn, request: Request, user: dict = Depends(require("operator"))):
    try:
        parent = safe_path(body.path)
        target = parent / clean_name(body.name)
        if target.exists():
            raise ShareError("Já existe um item com esse nome.")
        target.mkdir(parents=True)
    except ShareError as exc:
        _err(exc)
    await audit("share.folder", f"Pasta criada: /{rel(target)}", user, client_ip(request))
    return {"path": rel(target)}


@router.put("/upload")
async def upload(request: Request, path: str = "", name: str = Query(..., max_length=255),
                 user: dict = Depends(require("operator"))):
    """Upload por streaming (corpo bruto). O navegador envia cada arquivo
    selecionado numa requisição, o que permite progresso e cancelamento."""
    try:
        folder = safe_path(path)
        if not folder.is_dir():
            raise ShareError("Pasta de destino não existe.")
    except ShareError as exc:
        _err(exc)
    size = int(request.headers.get("content-length") or 0)
    limit = settings.max_upload_mb * 1024 * 1024
    if size > limit:
        raise HTTPException(413, f"Arquivo maior que o limite de {settings.max_upload_mb} MB.")
    if shutil.disk_usage(root()).free < size + 50 * 1024 * 1024:
        raise HTTPException(507, "Espaço em disco insuficiente no servidor.")
    filename = clean_name(name)
    t = transfers.start_upload(filename, size, rel(folder) if folder != root() else "", user["username"])
    part = folder / f".danhub-part-{t.id}"
    hasher = hashlib.sha256()
    try:
        with open(part, "wb") as fh:
            async for chunk in request.stream():
                if t.cancelled:
                    raise ClientDisconnect()
                fh.write(chunk)
                hasher.update(chunk)
                t.transferred += len(chunk)
                if t.transferred > limit:
                    raise HTTPException(413, "Limite de tamanho excedido.")
                await t.progress()
        final = unique_path(folder, filename)
        os.replace(part, final)
        t.target = f"Hub:/{rel(final)}"
        t.size = t.transferred
        await transfers.end_upload(t, "done", sha=hasher.hexdigest())
        await bus.emit("file.uploaded", f"{user['username']} enviou {final.name} ao Hub", category="share",
                       actor=user["username"], ip=client_ip(request), data={"path": rel(final)})
        return {"path": rel(final), "size": t.size, "transfer": t.public()}
    except ClientDisconnect:
        part.unlink(missing_ok=True)
        await transfers.end_upload(t, "cancelled")
        raise HTTPException(499, "Envio cancelado.")
    except HTTPException as exc:
        part.unlink(missing_ok=True)
        await transfers.end_upload(t, "failed", exc.detail)
        raise
    except Exception as exc:
        part.unlink(missing_ok=True)
        await transfers.end_upload(t, "failed", str(exc))
        raise HTTPException(500, "Falha ao gravar o arquivo.")


class PathsIn(BaseModel):
    paths: list[str]


@router.post("/delete")
async def delete_items(body: PathsIn, request: Request, user: dict = Depends(require("operator"))):
    removed = []
    for p in body.paths:
        try:
            target = safe_path(p)
        except ShareError as exc:
            _err(exc)
        if target == root() or not target.exists():
            continue
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        removed.append(p)
    if removed:
        await audit("share.delete", f"Removido(s) do Hub: {', '.join(removed)[:300]}", user, client_ip(request))
    return {"removed": removed}


class RenameIn(BaseModel):
    path: str
    name: str = Field(min_length=1, max_length=180)


@router.post("/rename")
async def rename(body: RenameIn, request: Request, user: dict = Depends(require("operator"))):
    try:
        src = safe_path(body.path)
        dst = src.parent / clean_name(body.name)
        if src == root() or not src.exists():
            raise ShareError("Item não encontrado.")
        if dst.exists():
            raise ShareError("Já existe um item com esse nome.")
        src.rename(dst)
    except ShareError as exc:
        _err(exc)
    return {"path": rel(dst)}


@router.post("/download-token")
async def download_token(body: PathsIn, user: dict = Depends(current_user)):
    try:
        target = safe_path(body.paths[0])
    except (ShareError, IndexError) as exc:
        _err(exc)
    if not target.is_file():
        raise HTTPException(404, "Arquivo não encontrado.")
    return {"url": f"/api/share/download/{issue_download_token(rel(target), user['username'])}"}


@router.get("/download/{token}")
async def download(token: str, request: Request):
    """Link de uso único e curta duração (o navegador baixa sem expor o token de sessão)."""
    item = consume_download_token(token)
    if not item:
        raise HTTPException(404, "Link expirado.")
    path, username = item
    target = safe_path(path)
    if not target.is_file():
        raise HTTPException(404, "Arquivo não encontrado.")
    await bus.emit("share.download", f"{username} baixou {target.name}", category="share", actor=username,
                   ip=client_ip(request))
    return FileResponse(target, filename=target.name)


# ------------------------------------------------------------------ envio a dispositivos
class SendIn(BaseModel):
    paths: list[str]
    device_id: str
    subfolder: str = ""
    open: bool = False


@router.post("/send")
async def send(body: SendIn, request: Request, user: dict = Depends(require("operator"))):
    dev = devices.get(body.device_id)
    if not dev:
        raise HTTPException(404, "Dispositivo não encontrado.")
    session = agents.by_device(body.device_id)
    serial = serial_for(dev)
    started = []
    for p in body.paths:
        try:
            if session:
                t = await transfers.push_to_agent(session, p, user["username"],
                                                  clean_name(body.subfolder) if body.subfolder else "", body.open)
            elif serial and adb.states.get(serial) == "device":
                t = await transfers.push_adb(serial, devices.display_name(dev), p, user["username"])
            else:
                raise HTTPException(409, "Dispositivo sem integração de arquivos ativa (agente ou ADB).")
        except ShareError as exc:
            _err(exc)
        started.append(t.public())
    await audit("share.send", f"Envio de {len(started)} arquivo(s) para {devices.display_name(dev)}", user,
                client_ip(request), device_id=body.device_id)
    return started


@router.get("/device/{device_id}/list")
async def device_list(device_id: str, path: str = "", user: dict = Depends(current_user)):
    session = agents.by_device(device_id)
    if not session:
        raise HTTPException(409, "Agente não conectado.")
    try:
        return await session.request("files.list", {"path": path})
    except AgentError as exc:
        raise HTTPException(409, str(exc))


class FetchIn(BaseModel):
    paths: list[str]


@router.post("/device/{device_id}/fetch")
async def device_fetch(device_id: str, body: FetchIn, request: Request, user: dict = Depends(require("operator"))):
    session = agents.by_device(device_id)
    if not session:
        raise HTTPException(409, "Agente não conectado.")
    started = [(await transfers.pull_from_agent(session, p, user["username"])).public() for p in body.paths[:50]]
    await audit("share.fetch", f"Buscando {len(started)} arquivo(s) de {session.hostname}", user,
                client_ip(request), device_id=device_id)
    return started


# ------------------------------------------------------------------ transferências
@router.get("/transfers")
async def list_transfers(user: dict = Depends(current_user)):
    return transfers.history()


@router.post("/transfers/{transfer_id}/cancel")
async def cancel_transfer(transfer_id: str, user: dict = Depends(require("operator"))):
    if not await transfers.cancel(transfer_id):
        raise HTTPException(404, "Transferência não está ativa.")
    await asyncio.sleep(0)
    return {"ok": True}
