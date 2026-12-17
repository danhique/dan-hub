"""Personalização ao vivo, distribuição dos apps (APK) e atualizações."""
from __future__ import annotations

import hashlib
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import build_info, devices
from ..db import get_db
from ..events import audit, bus
from ..integrations.adb import AdbError, adb, serial_for
from ..security import client_ip, current_user, require, verify_confirmation
from ..updater import updater

router = APIRouter(tags=["custom"])

MENU_KEYS = ["dashboard", "devices", "share", "screen", "control", "monitoring", "automations", "history"]
DEFAULT_UI = {
    "house_name": "Minha casa",
    "accent": "#22d3ee",
    "accent2": "#818cf8",
    "default_theme": "dark",
    "menu_hidden": [],
    "dashboard": {"stats": True, "map": True, "server": True, "activity": True, "devices": True, "shortcuts": True},
    "pinned_shortcuts": [],
    "welcome": "",
}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def ui_prefs() -> dict:
    saved = get_db().kv_get("ui_prefs", {}) or {}
    out = json.loads(json.dumps(DEFAULT_UI))
    for k, v in saved.items():
        if k == "dashboard" and isinstance(v, dict):
            out["dashboard"].update({kk: bool(vv) for kk, vv in v.items() if kk in out["dashboard"]})
        elif k in out:
            out[k] = v
    return out


@router.get("/api/ui/public")
async def ui_public():
    p = ui_prefs()
    return {"house_name": p["house_name"], "accent": p["accent"], "accent2": p["accent2"],
            "default_theme": p["default_theme"], "version": build_info.version()}


@router.get("/api/ui")
async def ui_get(user: dict = Depends(current_user)):
    return ui_prefs()


@router.put("/api/ui")
async def ui_put(body: dict, request: Request, user: dict = Depends(require("admin"))):
    p = ui_prefs()
    if "house_name" in body:
        p["house_name"] = str(body["house_name"]).strip()[:40] or DEFAULT_UI["house_name"]
    if "welcome" in body:
        p["welcome"] = str(body["welcome"]).strip()[:120]
    for k in ("accent", "accent2"):
        if k in body:
            if not HEX.match(str(body[k])):
                raise HTTPException(400, "Cor inválida (use #RRGGBB).")
            p[k] = body[k]
    if body.get("default_theme") in ("dark", "light"):
        p["default_theme"] = body["default_theme"]
    if isinstance(body.get("menu_hidden"), list):
        p["menu_hidden"] = [k for k in body["menu_hidden"] if k in MENU_KEYS and k != "dashboard"]
    if isinstance(body.get("dashboard"), dict):
        p["dashboard"].update({k: bool(v) for k, v in body["dashboard"].items() if k in p["dashboard"]})
    if isinstance(body.get("pinned_shortcuts"), list):
        p["pinned_shortcuts"] = [str(x) for x in body["pinned_shortcuts"]][:12]
    get_db().kv_set("ui_prefs", p)
    await bus.broadcast({"type": "ui.updated", "prefs": p})
    await audit("ui.updated", "Personalização da interface alterada", user, client_ip(request))
    return p


# ------------------------------------------------------------------ apps
def android_info() -> dict | None:
    apk = build_info.apps_dir() / "DanHub.apk"
    if not apk.exists():
        return None
    meta_path = apk.with_suffix(".json")
    meta = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except ValueError:
            meta = {}
    if not meta.get("sha256"):
        meta["sha256"] = hashlib.sha256(apk.read_bytes()).hexdigest()
    return {"version": meta.get("version") or build_info.version(), "version_code": int(meta.get("version_code") or 0),
            "size": apk.stat().st_size, "sha256": meta["sha256"], "url": "/app/DanHub.apk"}


@router.get("/api/app/info")
async def app_info():
    """Público na LAN: o app Android consulta para saber se há versão nova."""
    return {"hub_version": build_info.version(), "android": android_info()}


@router.get("/app/DanHub.apk", include_in_schema=False)
async def app_download(request: Request):
    apk = build_info.apps_dir() / "DanHub.apk"
    if not apk.exists():
        raise HTTPException(404, "APK não incluído nesta instalação do Dan Hub.")
    await bus.emit("app.download", f"App Android baixado por {client_ip(request)}", category="system",
                   ip=client_ip(request), persist=False)
    return FileResponse(apk, filename="DanHub.apk", media_type="application/vnd.android.package-archive")


class ConfirmIn(BaseModel):
    confirm: str | None = None


@router.post("/api/devices/{device_id}/adb/install-app")
async def adb_install_app(device_id: str, body: ConfirmIn, request: Request, user: dict = Depends(require("admin"))):
    """Instala/atualiza o app Dan Hub numa TV Box conectada via ADB (sem pendrive)."""
    verify_confirmation(user, body.confirm, client_ip(request))
    dev = devices.get(device_id)
    if not dev:
        raise HTTPException(404, "Dispositivo não encontrado.")
    apk = build_info.apps_dir() / "DanHub.apk"
    if not apk.exists():
        raise HTTPException(409, "APK não incluído nesta instalação.")
    serial = serial_for(dev)
    if adb.states.get(serial or "") != "device":
        raise HTTPException(409, "Conecte o aparelho via ADB primeiro.")
    try:
        out = await adb.run("-s", serial, "install", "-r", str(apk), timeout=300)
        if "success" not in out.lower():
            raise AdbError(out[-300:])
        await adb.run("-s", serial, "shell", "monkey", "-p", "app.danhub", "-c",
                      "android.intent.category.LAUNCHER", "1", timeout=20)
    except AdbError as exc:
        raise HTTPException(409, f"Falha ao instalar: {exc}")
    await audit("app.installed", f"App Dan Hub instalado em {devices.display_name(dev)} via ADB", user,
                client_ip(request), device_id=device_id)
    return {"ok": True}


# ------------------------------------------------------------------ atualizações
@router.get("/api/update")
async def update_status(user: dict = Depends(current_user)):
    return updater.status()


@router.post("/api/update/check")
async def update_check(user: dict = Depends(require("admin"))):
    return await updater.check()


@router.post("/api/update/apply")
async def update_apply(request: Request, user: dict = Depends(require("admin"))):
    try:
        await updater.apply()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    await audit("update.apply", "Atualização do Dan Hub iniciada", user, client_ip(request))
    return updater.status()


class AutoIn(BaseModel):
    auto: bool


@router.put("/api/update/auto")
async def update_auto(body: AutoIn, user: dict = Depends(require("admin"))):
    get_db().kv_set("auto_update", body.auto)
    return updater.status()
