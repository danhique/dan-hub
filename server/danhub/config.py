"""Configuração do servidor Dan Hub.

Os valores ficam em ``data/config.json`` (criado na primeira execução) e podem
ser sobrescritos por variáveis de ambiente ``DANHUB_*`` ou argumentos de linha
de comando.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

def _default_data_dir() -> Path:
    import sys
    if getattr(sys, "frozen", False):  # app instalado: dados ficam fora da pasta do programa
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
        return Path(base) / "DanHub" / "data"
    return Path(__file__).resolve().parent.parent / "data"


DATA_DIR = Path(os.environ.get("DANHUB_DATA") or _default_data_dir())


@dataclass
class Settings:
    host: str = "0.0.0.0"
    port: int = 8443
    tls: bool = True                      # HTTPS com certificado autoassinado gerado localmente
    scan_interval: int = 60               # segundos entre varreduras completas
    offline_after: int = 180              # segundos sem resposta até considerar offline
    subnets: list[str] = field(default_factory=list)  # vazio = detectar automaticamente
    max_hosts_per_subnet: int = 1024      # proteção contra varrer redes enormes
    allow_external: bool = False          # recusa clientes fora de faixas privadas/LAN
    session_hours: int = 168
    max_upload_mb: int = 8192
    probe_ports: list[int] = field(default_factory=lambda: [
        22, 80, 139, 443, 445, 554, 1400, 1925, 3000, 3001, 3389, 5000, 5555,
        5900, 6466, 6467, 7000, 8001, 8002, 8008, 8009, 8060, 8080, 9080, 62078,
    ])

    @property
    def data_dir(self) -> Path:
        return DATA_DIR

    @property
    def share_dir(self) -> Path:
        return DATA_DIR / "share"

    @property
    def db_path(self) -> Path:
        return DATA_DIR / "danhub.sqlite3"


_CONFIG_FILE = DATA_DIR / "config.json"
settings = Settings()


_loaded = False


def load_settings() -> Settings:
    """Carrega uma única vez (argumentos de linha de comando aplicados depois não são sobrescritos)."""
    global _loaded
    if _loaded:
        return settings
    _loaded = True
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if _CONFIG_FILE.exists():
        raw = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
        for key, value in raw.items():
            if hasattr(settings, key):
                setattr(settings, key, value)
    else:
        save_settings()
    for key in asdict(settings):
        env = os.environ.get(f"DANHUB_{key.upper()}")
        if env is None:
            continue
        current = getattr(settings, key)
        if isinstance(current, bool):
            setattr(settings, key, env.lower() in ("1", "true", "yes", "on"))
        elif isinstance(current, int):
            setattr(settings, key, int(env))
        elif isinstance(current, list):
            setattr(settings, key, [v.strip() for v in env.split(",") if v.strip()])
        else:
            setattr(settings, key, env)
    settings.share_dir.mkdir(parents=True, exist_ok=True)
    return settings


def save_settings() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _CONFIG_FILE.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")


# Campos que a interface pode alterar em Configurações
EDITABLE = {"scan_interval", "offline_after", "subnets", "allow_external", "session_hours", "max_upload_mb"}
