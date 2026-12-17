"""Informações da compilação (preenchidas pelo GitHub Actions em ``_build.json``)."""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

from . import __version__

PKG_DIR = Path(__file__).resolve().parent


def is_frozen() -> bool:
    """True quando rodando o executável instalado (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    return Path(sys.executable).resolve().parent if is_frozen() else PKG_DIR.parent


@lru_cache(maxsize=1)
def build() -> dict:
    for candidate in (PKG_DIR / "_build.json", install_dir() / "_build.json"):
        if candidate.exists():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))
            except ValueError:
                pass
    return {}


def version() -> str:
    return build().get("version") or __version__


def repo() -> str | None:
    """Repositório GitHub de onde vêm as atualizações (ex.: 'danilo/dan-hub')."""
    return build().get("repo")


def apps_dir() -> Path:
    """Pasta com os apps distribuídos pelo Hub (APK Android)."""
    import os
    if env := os.environ.get("DANHUB_APPS"):
        return Path(env)
    return install_dir() / "apps"
