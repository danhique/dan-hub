"""Autenticação, usuários e sessões."""
from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..db import get_db, now
from ..events import audit
from ..security import (ROLE_LABELS, ROLES, client_ip, create_session, current_user, hash_secret,
                        login_throttle, new_user, pin_throttle, require, setup_code, token_hash,
                        validate_password, validate_pin, verify_confirmation, verify_secret)

router = APIRouter(prefix="/api/auth", tags=["auth"])
users_router = APIRouter(prefix="/api/users", tags=["users"])


class SetupIn(BaseModel):
    setup_code: str
    username: str = Field(min_length=2, max_length=40)
    password: str
    pin: str | None = None


class LoginIn(BaseModel):
    username: str
    password: str | None = None
    pin: str | None = None


@router.get("/status")
async def status():
    needs_setup = setup_code() is not None
    return {"needs_setup": needs_setup}


@router.get("/setup-code")
async def local_setup_code(request: Request):
    """Só para quem está NO PRÓPRIO computador do Hub (app do Windows): preenche o
    código de instalação automaticamente. Outros aparelhos precisam digitá-lo."""
    from ..security import is_loopback
    if not is_loopback(client_ip(request)):
        raise HTTPException(403, "Disponível apenas no computador do Dan Hub.")
    return {"code": setup_code()}


@router.post("/setup")
async def setup(body: SetupIn, request: Request):
    code = setup_code()
    if code is None:
        raise HTTPException(409, "O Dan Hub já foi configurado.")
    ip = client_ip(request)
    login_throttle.check(f"setup:{ip}")
    if not secrets.compare_digest(body.setup_code.strip().upper(), code):
        login_throttle.fail(f"setup:{ip}")
        raise HTTPException(403, "Código de instalação incorreto. Veja o console do servidor.")
    validate_password(body.password)
    if body.pin:
        validate_pin(body.pin)
    uid = new_user(body.username.strip(), body.password, "admin", body.pin)
    get_db().execute("DELETE FROM kv WHERE key='setup_code'")
    token = create_session(uid, ip, request.headers.get("user-agent", ""))
    await audit("auth.setup", f"Conta administradora '{body.username}' criada", {"username": body.username}, ip)
    return {"token": token}


@router.post("/login")
async def login(body: LoginIn, request: Request):
    ip = client_ip(request)
    throttle = pin_throttle if body.pin and not body.password else login_throttle
    throttle.check(ip)
    row = get_db().one("SELECT * FROM users WHERE username=?", (body.username.strip(),))
    ok = False
    if row:
        if body.password:
            ok = verify_secret(body.password, row["password_hash"])
        elif body.pin:
            ok = verify_secret(body.pin, row["pin_hash"])
    if not ok:
        throttle.fail(ip)
        await audit("auth.failed", f"Falha de login para '{body.username}'", None, ip)
        raise HTTPException(401, "Usuário, senha ou PIN incorretos.")
    throttle.success(ip)
    token = create_session(row["id"], ip, request.headers.get("user-agent", ""))
    await audit("auth.login", f"{row['username']} entrou ({'PIN' if body.pin and not body.password else 'senha'})",
                row, ip)
    return {"token": token}


@router.post("/logout")
async def logout(request: Request, user: dict = Depends(current_user)):
    auth = request.headers.get("authorization", "")[7:]
    get_db().execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(auth),))
    return {"ok": True}


@router.get("/me")
async def me(user: dict = Depends(current_user)):
    return {"id": user["id"], "username": user["username"], "role": user["role"],
            "role_label": ROLE_LABELS[user["role"]], "has_pin": user["has_pin"]}


class PasswordIn(BaseModel):
    current: str
    new_password: str | None = None
    new_pin: str | None = None


@router.post("/credentials")
async def change_credentials(body: PasswordIn, request: Request, user: dict = Depends(current_user)):
    row = get_db().one("SELECT password_hash FROM users WHERE id=?", (user["id"],))
    if not verify_secret(body.current, row["password_hash"]):
        raise HTTPException(403, "Senha atual incorreta.")
    if body.new_password:
        validate_password(body.new_password)
        get_db().execute("UPDATE users SET password_hash=? WHERE id=?", (hash_secret(body.new_password), user["id"]))
    if body.new_pin is not None:
        if body.new_pin == "":
            get_db().execute("UPDATE users SET pin_hash=NULL WHERE id=?", (user["id"],))
        else:
            validate_pin(body.new_pin)
            get_db().execute("UPDATE users SET pin_hash=? WHERE id=?", (hash_secret(body.new_pin), user["id"]))
    await audit("auth.credentials", f"{user['username']} alterou suas credenciais", user, client_ip(request))
    return {"ok": True}


@router.get("/sessions")
async def sessions(user: dict = Depends(current_user)):
    rows = get_db().all("SELECT token_hash, created_at, expires_at, ip, user_agent FROM sessions "
                        "WHERE user_id=? AND expires_at>? ORDER BY created_at DESC", (user["id"], now()))
    for r in rows:
        r["id"] = r.pop("token_hash")[:16]
    return rows


@router.delete("/sessions")
async def logout_all(request: Request, user: dict = Depends(current_user)):
    auth = request.headers.get("authorization", "")[7:]
    get_db().execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (user["id"], token_hash(auth)))
    await audit("auth.logout_all", f"{user['username']} encerrou as outras sessões", user, client_ip(request))
    return {"ok": True}


# ------------------------------------------------------------------ usuários
class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    password: str
    role: str = "viewer"
    pin: str | None = None
    confirm: str | None = None


@users_router.get("")
async def list_users(user: dict = Depends(require("admin"))):
    rows = get_db().all("SELECT id, username, role, created_at, pin_hash IS NOT NULL AS has_pin FROM users ORDER BY created_at")
    for r in rows:
        r["role_label"] = ROLE_LABELS[r["role"]]
        r["has_pin"] = bool(r["has_pin"])
    return rows


@users_router.post("")
async def create_user(body: UserIn, request: Request, user: dict = Depends(require("admin"))):
    verify_confirmation(user, body.confirm, client_ip(request))
    if body.role not in ROLES:
        raise HTTPException(400, "Papel inválido.")
    validate_password(body.password)
    if body.pin:
        validate_pin(body.pin)
    if get_db().one("SELECT 1 FROM users WHERE username=?", (body.username,)):
        raise HTTPException(409, "Usuário já existe.")
    uid = new_user(body.username.strip(), body.password, body.role, body.pin)
    await audit("user.created", f"Usuário '{body.username}' criado ({ROLE_LABELS[body.role]})", user, client_ip(request))
    return {"id": uid}


class RoleIn(BaseModel):
    role: str
    confirm: str | None = None


@users_router.patch("/{uid}")
async def set_role(uid: str, body: RoleIn, request: Request, user: dict = Depends(require("admin"))):
    verify_confirmation(user, body.confirm, client_ip(request))
    if body.role not in ROLES:
        raise HTTPException(400, "Papel inválido.")
    if uid == user["id"] and body.role != "admin":
        raise HTTPException(400, "Você não pode remover seu próprio acesso de administrador.")
    get_db().execute("UPDATE users SET role=? WHERE id=?", (body.role, uid))
    await audit("user.role", f"Papel alterado para {ROLE_LABELS[body.role]}", user, client_ip(request))
    return {"ok": True}


class ConfirmIn(BaseModel):
    confirm: str | None = None


@users_router.delete("/{uid}")
async def delete_user(uid: str, request: Request, body: ConfirmIn | None = None, user: dict = Depends(require("admin"))):
    verify_confirmation(user, (body or ConfirmIn()).confirm, client_ip(request))
    if uid == user["id"]:
        raise HTTPException(400, "Você não pode excluir a própria conta.")
    target = get_db().one("SELECT username FROM users WHERE id=?", (uid,))
    get_db().execute("DELETE FROM users WHERE id=?", (uid,))
    await audit("user.deleted", f"Usuário '{(target or {}).get('username')}' excluído", user, client_ip(request))
    return {"ok": True}
