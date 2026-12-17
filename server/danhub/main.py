"""Ponto de entrada do servidor Dan Hub.

    python -m danhub                 # HTTPS na porta 8443 (padrão)
    python -m danhub --http --port 8080
"""
from __future__ import annotations

import argparse
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import load_settings, settings
from .db import get_db, init_db

log = logging.getLogger("danhub")
STATIC_DIR = Path(__file__).resolve().parent / "static"


class LanGuard:
    """Middleware ASGI: recusa clientes fora da rede local (HTTP e WebSocket)
    e adiciona cabeçalhos de segurança."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and not settings.allow_external:
            from .security import is_lan_address
            client = scope.get("client")
            if client and not is_lan_address(client[0]):
                if scope["type"] == "http":
                    resp = JSONResponse({"detail": "Acesso permitido apenas pela rede local."}, status_code=403)
                    await resp(scope, receive, send)
                else:
                    await send({"type": "websocket.close", "code": 4003})
                return
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers += [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"content-security-policy",
                     b"default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                     b"connect-src 'self' wss: ws:; frame-ancestors 'none'"),
                ]
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from .automations.engine import engine
    from .discovery.netinfo import hub_hostname, local_interfaces
    from .discovery.scanner import scanner
    from .integrations import load_builtin, registry
    from .security import setup_code
    from .share import cleanup_partials
    from .sysmetrics import hub_metrics

    load_builtin()
    cleanup_partials()
    await registry.start()
    hub_metrics.start()
    engine.start()
    await scanner.start()
    from .security import local_pair_key
    from .updater import updater
    local_pair_key()
    update_task = asyncio.create_task(updater.loop())
    ifaces = local_interfaces()
    if ifaces:
        await scanner.mdns.register_hub(settings.port, ifaces[0].ip, hub_hostname())
    code = setup_code()
    if code:
        print("\n" + "=" * 62)
        print("  PRIMEIRA EXECUÇÃO — código de instalação do Dan Hub:")
        print(f"      {code}")
        print("  Digite-o na tela de configuração para criar o administrador.")
        print("=" * 62 + "\n", flush=True)
    yield
    update_task.cancel()
    await scanner.stop()
    await registry.stop()


def create_app() -> FastAPI:
    load_settings()
    init_db(str(settings.db_path))
    app = FastAPI(title="Dan Hub", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")

    from .api import auth, custom, devices, misc, share
    for r in (auth.router, auth.users_router, devices.router, share.router, misc.router, custom.router):
        app.include_router(r)

    @app.get("/api/health")
    async def health():
        from .build_info import version
        return {"ok": True, "version": version(), "name": "Dan Hub"}

    if STATIC_DIR.exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            candidate = (STATIC_DIR / path).resolve()
            if path and candidate.is_file() and STATIC_DIR in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(STATIC_DIR / "index.html", headers={"cache-control": "no-cache"})

    return LanGuard(app)


def build_server(host: str | None = None, port: int | None = None, http: bool = False, log_level: str = "info"):
    """Monta o servidor Uvicorn (usado pela linha de comando e pelo app do Windows)."""
    import uvicorn
    from .api.misc import STATE
    from .build_info import version
    from .discovery.netinfo import hub_hostname, local_interfaces
    from .security import ensure_certificate, format_fingerprint

    load_settings()
    if host:
        settings.host = host
    if port:
        settings.port = port
    if http:
        settings.tls = False
    ssl_kwargs = {}
    ips = [i.ip for i in local_interfaces()]
    if settings.tls:
        cert, key, fp = ensure_certificate(settings.data_dir, [hub_hostname()], ips)
        ssl_kwargs = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
        STATE["fingerprint"] = format_fingerprint(fp)
        STATE["scheme"] = "https"
    else:
        STATE["scheme"] = "http"
    banner = [f"Dan Hub {version()}"] + [f"→ {STATE['scheme']}://{ip}:{settings.port}" for ip in ips or ["127.0.0.1"]]
    if STATE["fingerprint"]:
        banner.append(f"Impressão digital do certificado (SHA-256): {STATE['fingerprint']}")
    config = uvicorn.Config(create_app(), host=settings.host, port=settings.port, log_level=log_level,
                            ws_max_size=8 * 1024 * 1024, **ssl_kwargs)
    return uvicorn.Server(config), banner


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor Dan Hub")
    parser.add_argument("--host", help="Endereço de escuta (padrão 0.0.0.0)")
    parser.add_argument("--port", type=int, help="Porta (padrão 8443)")
    parser.add_argument("--http", action="store_true", help="Sem TLS (não recomendado)")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args()
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    server, banner = build_server(args.host, args.port, args.http, args.log_level)
    print("\n  " + "\n  ".join(banner) + "\n", flush=True)
    server.run()


if __name__ == "__main__":
    main()
