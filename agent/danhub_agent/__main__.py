"""Linha de comando do agente Dan Hub.

    python -m danhub_agent pair https://192.168.0.10:8443   # parear (uma vez)
    python -m danhub_agent pair auto                         # encontra o Hub via mDNS
    python -m danhub_agent run                               # executar
    python -m danhub_agent status                            # ver estado e política
    python -m danhub_agent unpair                            # esquecer o Hub
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from . import __version__
from .agent import Agent
from .config import AgentConfig


def discover_hub(timeout: float = 6.0) -> list[str]:
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError:
        print("Instale 'zeroconf' para a busca automática, ou informe a URL do Hub.")
        return []
    import socket
    import time
    found: list[str] = []

    class L:
        def add_service(self, zc, t, name):
            info = zc.get_service_info(t, name, 3000)
            if info:
                for addr in info.addresses:
                    found.append(f"https://{socket.inet_ntoa(addr)}:{info.port}")

        def update_service(self, *a):
            pass

        def remove_service(self, *a):
            pass

    zc = Zeroconf()
    ServiceBrowser(zc, "_danhub._tcp.local.", L())
    time.sleep(timeout)
    zc.close()
    return sorted(set(found))


def main() -> None:
    parser = argparse.ArgumentParser(prog="danhub_agent", description=f"Agente Dan Hub {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_pair = sub.add_parser("pair", help="Parear com um Dan Hub")
    p_pair.add_argument("hub", help="URL do Hub (ex.: https://192.168.0.10:8443) ou 'auto'")
    p_pair.add_argument("--fingerprint", help="Impressão digital esperada (pula a pergunta)")
    p_pair.add_argument("--allow-http", action="store_true", help="Aceitar Hub sem TLS (não recomendado)")
    sub.add_parser("run", help="Executar o agente")
    sub.add_parser("status", help="Mostrar estado e política")
    sub.add_parser("unpair", help="Esquecer o Hub pareado")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    cfg = AgentConfig()
    log_kwargs = {}
    if sys.stderr is None:  # pythonw (Windows, sem console): registra em arquivo
        log_kwargs["filename"] = str(cfg.dir / "agent.log")
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", **log_kwargs)

    if args.cmd == "status":
        print(f"Agente Dan Hub {__version__}\n  Config: {cfg.toml_path}\n  ID: {cfg.state['agent_id']}")
        print(f"  Pareado: {'sim — ' + cfg.state['hub_url'] if cfg.paired else 'não'}")
        print(f"  Pasta compartilhada: {cfg.shared_folder}")
        print(f"  Tela: {cfg.allow_screen} | Energia: {cfg.allow_power} | Comandos: {', '.join(cfg.commands) or 'nenhum'}")
        agent = Agent(cfg)
        for k, v in agent.features().items():
            print(f"    {k}: {v}")
        return
    if args.cmd == "unpair":
        cfg.clear_pairing()
        print("Pareamento removido.")
        return
    if args.cmd == "pair":
        hub = args.hub
        if hub == "auto":
            hubs = discover_hub()
            if not hubs:
                sys.exit("Nenhum Dan Hub encontrado na rede. Informe a URL manualmente.")
            hub = hubs[0]
            print(f"Dan Hub encontrado: {hub}")
        if hub.startswith("http://") and not args.allow_http:
            sys.exit("Hub sem TLS. Use HTTPS (padrão do servidor) ou --allow-http por sua conta e risco.")

        async def confirm(fp: str) -> bool:
            if fp == "http":
                return True
            if args.fingerprint:
                ok = args.fingerprint.replace(" ", "").upper() == fp
                if not ok:
                    print("Impressão digital NÃO confere. Pareamento abortado.")
                return ok
            print(f"\nImpressão digital do certificado do Hub:\n  {fp}")
            print("Compare com a exibida no console do servidor ou em Configurações → Segurança.")
            return input("Confere? [s/N] ").strip().lower() in ("s", "sim", "y", "yes")

        ok = asyncio.run(Agent(cfg).pair(hub, confirm))
        sys.exit(0 if ok else 1)
    if args.cmd == "run":
        if not cfg.paired:
            sys.exit("Agente não pareado. Rode:  python -m danhub_agent pair https://IP-DO-HUB:8443")
        try:
            asyncio.run(Agent(cfg).run_forever())
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
