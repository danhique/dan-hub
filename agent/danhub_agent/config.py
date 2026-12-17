"""Configuração e estado do agente.

* ``agent.toml`` — política local editável pelo dono do computador.
  Só o que estiver liberado aqui pode ser feito remotamente.
* ``state.json`` — identidade do agente, token e certificado fixado do Hub.
"""
from __future__ import annotations

import json
import os
import platform
import sys
import uuid
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore


def config_dir() -> Path:
    if env := os.environ.get("DANHUB_AGENT_HOME"):
        return Path(env)
    if platform.system() == "Windows":
        return Path(os.environ.get("APPDATA", Path.home())) / "DanHub"
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "DanHub"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "danhub"


DEFAULT_TOML = '''# Dan Hub — política local do agente
# Só o que estiver liberado aqui pode ser feito a partir do Dan Hub.
# Depois de editar, reinicie o agente.

# Pasta compartilhada: o Hub só lista/busca arquivos daqui; arquivos recebidos vão para "Recebidos".
shared_folder = "~/DanHub"

# Visualização da tela (cada sessão ainda exige confirmação NA TELA deste computador)
allow_screen = true

# Desligar / reiniciar remotamente (com contagem regressiva de 30 s e opção de cancelar)
allow_power = false

# Receber arquivos do Hub / permitir que o Hub busque arquivos da pasta compartilhada
allow_file_receive = true
allow_file_send = true

# Intervalo de envio das métricas (segundos)
metrics_interval = 5

# Comandos autorizados. O Hub só pode executar comandos listados aqui, pelo nome,
# sem argumentos extras, e sempre com confirmação por PIN de um administrador.
[commands]
# bloquear_tela = { cmd = ["rundll32.exe", "user32.dll,LockWorkStation"], description = "Bloquear a tela (Windows)" }
# abrir_downloads = { cmd = ["explorer.exe", "%USERPROFILE%\\\\Downloads"], description = "Abrir Downloads" }
# atualizar_pacotes = { cmd = ["flatpak", "update", "-y"], description = "Atualizar Flatpaks (Linux)" }
'''


class AgentConfig:
    def __init__(self) -> None:
        self.dir = config_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.toml_path = self.dir / "agent.toml"
        self.state_path = self.dir / "state.json"
        if not self.toml_path.exists():
            self.toml_path.write_text(DEFAULT_TOML, encoding="utf-8")
        self.reload()

    def reload(self) -> None:
        with open(self.toml_path, "rb") as fh:
            raw = tomllib.load(fh)
        self.shared_folder = Path(os.path.expandvars(os.path.expanduser(raw.get("shared_folder", "~/DanHub")))).resolve()
        self.shared_folder.mkdir(parents=True, exist_ok=True)
        self.allow_screen = bool(raw.get("allow_screen", True))
        self.allow_power = bool(raw.get("allow_power", False))
        self.allow_file_receive = bool(raw.get("allow_file_receive", True))
        self.allow_file_send = bool(raw.get("allow_file_send", True))
        self.metrics_interval = max(2, int(raw.get("metrics_interval", 5)))
        self.commands: dict[str, dict] = {}
        for name, spec in (raw.get("commands") or {}).items():
            if isinstance(spec, dict) and isinstance(spec.get("cmd"), list) and spec["cmd"]:
                self.commands[name] = {"cmd": [str(c) for c in spec["cmd"]],
                                       "description": str(spec.get("description", name))}
        self.state = self._load_state()

    # ---------------------------------------------------------------- estado
    def _load_state(self) -> dict:
        if self.state_path.exists():
            try:
                return json.loads(self.state_path.read_text(encoding="utf-8"))
            except ValueError:
                pass
        state = {"agent_id": str(uuid.uuid4())}
        self._write_state(state)
        return state

    def _write_state(self, state: dict) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        if platform.system() != "Windows":
            os.chmod(tmp, 0o600)
        os.replace(tmp, self.state_path)

    def save_state(self, **updates) -> None:
        self.state.update(updates)
        self._write_state(self.state)

    def clear_pairing(self) -> None:
        for k in ("token", "hub_url", "fingerprint"):
            self.state.pop(k, None)
        self._write_state(self.state)

    @property
    def paired(self) -> bool:
        return bool(self.state.get("token") and self.state.get("hub_url") and self.state.get("fingerprint"))

    def policy(self, features: dict) -> dict:
        return {
            "shared_folder": str(self.shared_folder), "allow_screen": self.allow_screen,
            "allow_power": self.allow_power, "allow_file_receive": self.allow_file_receive,
            "allow_file_send": self.allow_file_send, "features": features,
        }

    def public_commands(self) -> list[dict]:
        return [{"name": n, "description": c["description"]} for n, c in self.commands.items()]


def python_info() -> str:
    return f"{platform.python_implementation()} {sys.version.split()[0]}"
